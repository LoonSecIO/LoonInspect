"""The management tool's guards that test_mgmt.py leaves open (#1116, #1117, #1127, #1128).

Each case runs macos/mgmt/main.swift itself against a private volume: a build that left its receipt
behind, a finish that finds the wrong payload, the signing requirement, a removal that stops part way,
what a removal leaves alone, a removal that goes only through the folder it checked, and sessions as
the real ps lists them. Nothing here invokes the system installer or the receipt database, and nothing
reads or stops this Mac's own LoonInspect.
"""

import hashlib
import json
import os
import plistlib
import select
import shutil
import signal
import stat
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

MAC = Path(__file__).resolve().parents[1]
MAIN = MAC / "mgmt/main.swift"
PLATFORM = MAC / "mgmt/Platform.swift"
BUILD = "10601.10.1"
TEAM = "TEST"
# The sessions rule in stopped(), as it is written. The real-ps case below swaps its name for one no
# other process on this Mac has, so a LoonInspect that is open here is neither matched nor disturbed.
SESSIONS_RULE = (
    'for path in paths where path == "LoonInspect" || path.hasSuffix("/LoonInspect") '
    '|| path.contains("/LoonInspect.app/Contents/") {'
)
NAME = f"TestLIMgmt{os.getpid()}"

# test_mgmt.py's fixture Platform, with five additions: codesign's arguments are kept, ps can fail,
# ps can be the real one, ps can give the app's name to another entry after the app was checked, and the
# time the Mac last woke is a file.
FIXTURE = r'''
import Darwin
import Foundation
let volume = FileManager.default.currentDirectoryPath
let owner = getuid()
let systemMajor = 26
// "never slept", or what this file holds: a time, or nothing when it cannot be read.
func lastWake() -> TimeInterval? {
    guard let woke = FileManager.default.contents(atPath: volume + "/last-wake") else { return 0 }
    return TimeInterval(String(decoding: woke, as: UTF8.self))
}
func real(_ path: String, _ args: [String]) throws -> Data {
    let task = Process(), pipe = Pipe()
    task.executableURL = URL(fileURLWithPath: path)
    task.arguments = args
    task.standardOutput = pipe
    try task.run()
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    task.waitUntilExit()
    guard task.terminationStatus == 0 else { throw Failure("real tool") }
    return data
}
func run(_ path: String, _ args: [String]) throws -> Data {
    let fm = FileManager.default
    let receipt = URL(fileURLWithPath: volume + "/receipt")
    switch (path, args.first) {
    case ("/usr/sbin/pkgutil", "--pkgs"):
        return Data((fm.fileExists(atPath: receipt.path) ? package : "another.package").utf8)
    case ("/usr/sbin/pkgutil", "--pkg-info-plist"):
        return try Data(contentsOf: receipt)
    case ("/usr/sbin/pkgutil", "--forget"):
        guard args == ["--forget", package] else { throw Failure("receipt") }
        try fm.removeItem(at: receipt)
        return Data()
    case ("/usr/bin/codesign", "--verify"):
        let log = volume + "/codesign.log"
        if !fm.fileExists(atPath: log) { fm.createFile(atPath: log, contents: nil) }
        let handle = try FileHandle(forWritingTo: URL(fileURLWithPath: log))
        handle.seekToEndOfFile()
        handle.write(try JSONSerialization.data(withJSONObject: args) + Data("\n".utf8))
        try handle.close()
        guard !fm.fileExists(atPath: volume + "/wrong-signature") else { throw Failure("signature") }
        return Data()
    case ("/bin/ps", "-axww"):
        if fm.fileExists(atPath: volume + "/ps-fails") { throw Failure("ps") }
        // The app moves to Moved.app, and its name goes to a link to the path this file holds or, when the
        // file is empty, to a copy of the app.
        if let replacement = fm.contents(atPath: volume + "/replace-app") {
            try fm.removeItem(atPath: volume + "/replace-app")
            let app = volume + "/Applications/LoonInspect.app", moved = volume + "/Applications/Moved.app"
            try fm.moveItem(atPath: app, toPath: moved)
            if replacement.isEmpty { try fm.copyItem(atPath: moved, toPath: app) }
            else { try fm.createSymbolicLink(atPath: app, withDestinationPath: String(decoding: replacement, as: UTF8.self)) }
        }
        if fm.fileExists(atPath: volume + "/real-ps") { return try real(path, args) }
        return try Data(contentsOf: URL(fileURLWithPath: volume + "/processes"))
    default: fatalError("Unexpected tool")
    }
}
'''

_scratch = None
TOOL = None
RENAMED_TOOL = None


def setUpModule():
    global _scratch, TOOL, RENAMED_TOOL
    _scratch = tempfile.TemporaryDirectory()
    build = Path(_scratch.name).resolve() / "build"
    build.mkdir()
    (build / "Build.swift").write_text(f'let signingTeam = "{TEAM}"\nlet packageBuild = "{BUILD}"\n')
    (build / "Fixture.swift").write_text(FIXTURE)
    source = MAIN.read_text()
    assert source.count(SESSIONS_RULE) == 1, (
        "stopped() in macos/mgmt/main.swift no longer matches sessions by the rule this file rewrites. "
        "Read the new rule, then update SESSIONS_RULE and the real-ps case with it."
    )
    renamed = build / "renamed"
    renamed.mkdir()
    (renamed / "main.swift").write_text(source.replace(SESSIONS_RULE, SESSIONS_RULE.replace("LoonInspect", NAME)))

    def compile_tool(main, output):
        subprocess.run(
            ["swiftc", "-module-cache-path", build / "cache", "-D", "PACKAGE_SCRIPT", main, build / "Build.swift",
             build / "Fixture.swift", "-o", output],
            check=True,
        )
        return output

    TOOL = compile_tool(MAIN, build / "tool")
    RENAMED_TOOL = compile_tool(renamed / "main.swift", build / "renamed-tool")


def tearDownModule():
    _scratch.cleanup()


class Volume:
    """One private volume: the paths the tool manages, a user's files beside them, and the fakes' state."""

    def __init__(self, test, tool=None):
        self.tool = tool or TOOL
        folder = tempfile.TemporaryDirectory()
        test.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.app = self.root / "Applications/LoonInspect.app"
        self.library = self.root / "Library/LoonInspect"
        self.bin = self.library / "bin"
        self.ctl = self.bin / "looninspectctl"
        self.mgmt = self.bin / "looninspect-mgmt"
        self.receipt = self.root / "receipt"
        self.gate = self.root / "private/var/run/io.loonsec.looninspect.maintenance"
        self.home = self.root / "Users/test"
        self.gate.parent.mkdir(parents=True)
        (self.root / "Library").mkdir(mode=0o755)
        self.home.mkdir(parents=True)
        (self.root / "processes").write_text("/sbin/launchd\n")

    def install(self, version, *, receipt=True):
        (self.app / "Contents").mkdir(parents=True, exist_ok=True)
        self.app_build(version)
        self.bin.mkdir(parents=True, exist_ok=True)
        for tool in (self.mgmt, self.ctl):
            tool.write_text("fixture")
        if receipt:
            self.receipt.write_bytes(plistlib.dumps({"pkg-version": version}))

    def app_build(self, version):
        (self.app / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleVersion": version}))

    def run(self, action):
        # A removal that reached for the user's home would reach this volume's, and the snapshot would show it.
        env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "CFFIXED_USER_HOME": str(self.home)}
        return subprocess.run([self.tool, *action.split()], cwd=self.root, env=env, text=True, capture_output=True, timeout=20)

    def check(self, action, code=0, says=""):
        result = self.run(action)
        assert result.returncode == code, (action, result)
        assert says in (result.stdout if code in (0, 3) else result.stderr), (action, says, result)
        if code not in (0, 3):
            assert result.stderr.startswith("looninspect-mgmt: "), (action, result)
        return result

    def snapshot(self):
        """Every path under the volume with its kind, mode and content, apart from the fakes' own state."""
        found = {}
        for path in sorted(self.root.rglob("*")):
            name = str(path.relative_to(self.root))
            if name in ("processes", "codesign.log", "real-ps", "ps-fails", "wrong-signature", "last-wake"):
                continue
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                found[name] = ("link", os.readlink(path))
            elif stat.S_ISDIR(info.st_mode):
                found[name] = ("folder", stat.S_IMODE(info.st_mode))
            else:
                found[name] = ("file", stat.S_IMODE(info.st_mode), hashlib.sha256(path.read_bytes()).hexdigest())
        return found


class AnotherBuildThanTheReceipt(unittest.TestCase):
    """#1128, and the #1130 comment in inspect(): a receipt alone never authorizes removing a replacement app."""

    def test_an_app_whose_build_left_the_receipt_behind_is_refused_and_never_removed(self):
        volume = Volume(self)
        volume.install(BUILD)
        # What an in-app update leaves (#1115): the app moves on, the receipt and the tools do not.
        volume.app_build("10601.11.1")
        before = volume.snapshot()
        for action in ("status", "verify", "prepare-update", "uninstall --dry-run", "uninstall", "begin"):
            result = volume.check(action, 65, "App build differs from the package.")
            self.assertEqual(result.stdout, "", action)
            self.assertEqual(volume.snapshot(), before, f"{action} changed the volume, or left the gate")
        # The same app at the receipt's build is the managed one again.
        volume.app_build(BUILD)
        volume.check("verify", 0, f"installed {BUILD}")

    def test_a_tool_that_is_not_the_receipts_build_says_which_differ(self):
        volume = Volume(self)
        volume.install("10601.9.1")
        for action in ("status", "verify"):
            volume.check(action, 65, "Management tool and receipt differ.")
        # It is still the older build an upgrade may replace.
        volume.check("prepare-update", 0, "ready")


class FinishThatFails(unittest.TestCase):
    """#1117: postinstall verifies the payload against the package build, and the gate goes either way."""

    def test_a_finish_that_finds_the_wrong_payload_fails_and_still_releases_the_gate(self):
        volume = Volume(self)
        cases = (
            ("an app of another build", lambda: volume.app_build("10601.9.1"), "App build differs from the package."),
            ("a payload codesign refuses", lambda: (volume.root / "wrong-signature").touch(), "signature"),
            ("a missing inventory tool", volume.ctl.unlink, "Missing "),
        )
        for name, spoil, sentence in cases:
            with self.subTest(name):
                volume.check("begin")
                self.assertTrue(volume.gate.is_dir())
                volume.install(BUILD)
                spoil()
                volume.check("finish", 65, sentence)
                self.assertFalse(volume.gate.exists(), "a failed finish left the maintenance gate")
                (volume.root / "wrong-signature").unlink(missing_ok=True)
                volume.install(BUILD)
                volume.check("verify", 0, f"installed {BUILD}")

    def test_a_finish_nobody_began_is_refused_and_reserves_nothing(self):
        volume = Volume(self)
        volume.install(BUILD)
        volume.check("finish", 65, "This installation's maintenance reservation is gone:")
        self.assertFalse(volume.gate.exists())
        # A file where the gate folder belongs is not the installer's reservation either.
        volume.gate.write_text("planted")
        volume.check("finish", 65, "Missing or unmanaged path")
        self.assertEqual(volume.gate.read_text(), "planted")


class InterruptedInstallation(unittest.TestCase):
    """#1116: an installation that ended between the package's scripts blocks neither the app nor the next one."""

    OPEN = "/Applications/LoonInspect.app/Contents/MacOS/LoonInspect\n"
    RELEASED = "looninspect-mgmt: Released the maintenance reservation of an installation that did not finish."

    def left(self, volume, minutes):
        volume.gate.mkdir(mode=0o755, exist_ok=True)
        then = time.time() - minutes * 60
        os.utime(volume.gate, (then, then))

    def test_a_stranded_reservation_is_released_by_the_next_attempt(self):
        volume = Volume(self)
        volume.install(BUILD)
        self.left(volume, 31)
        result = volume.check("prepare-update", 0, "ready")
        self.assertEqual(result.stdout, "ready\n")
        self.assertTrue(result.stderr.startswith(self.RELEASED), result.stderr)
        self.assertFalse(volume.gate.exists())
        # The package's own check takes it over: released, then reserved again as this installation's.
        self.left(volume, 31)
        self.assertTrue(volume.check("begin").stderr.startswith(self.RELEASED))
        self.assertLess(time.time() - volume.gate.stat().st_mtime, 60)
        volume.check("finish")
        self.left(volume, 31)
        volume.check("uninstall", 0, "removed")
        self.assertFalse(volume.gate.exists())

    def test_a_reservation_that_may_still_be_in_use_is_kept(self):
        volume = Volume(self)
        volume.install(BUILD)
        for minutes in (0, 29, -60):
            for action, code in (("prepare-update", 75), ("begin", 75), ("uninstall", 75)):
                with self.subTest(action=action, minutes=minutes):
                    self.left(volume, minutes)
                    before = volume.gate.stat().st_ino
                    self.assertNotIn("Released", volume.check(action, code).stderr)
                    self.assertEqual(volume.gate.stat().st_ino, before)
        # Old, and LoonInspect is open: the app is what defers, and the reservation is left to a later attempt.
        self.left(volume, 31)
        (volume.root / "processes").write_text(self.OPEN)
        for action in ("prepare-update", "begin", "uninstall"):
            volume.check(action, 75, "LoonInspect or a bundled service is running.")
            self.assertTrue(volume.gate.is_dir())
        # Two that only look release nothing, and one anybody could have made is not the installer's.
        (volume.root / "processes").write_text("/sbin/launchd\n")
        for action in ("preflight", "uninstall --dry-run"):
            volume.check(action, 75, "Maintenance already in progress.")
        volume.gate.chmod(0o777)
        volume.check("prepare-update", 75, "Maintenance already in progress.")
        self.assertTrue(volume.gate.is_dir())
        volume.gate.rmdir()
        volume.gate.write_text("")
        os.utime(volume.gate, (0, 0))
        volume.check("prepare-update", 75, "Maintenance already in progress.")
        self.assertTrue(volume.gate.is_file())

    def test_the_half_hour_is_counted_while_the_mac_is_awake(self):
        # A laptop closed in the middle of an installation wakes with it still under way.
        volume = Volume(self)
        volume.install(BUILD)
        woke = volume.root / "last-wake"
        for awake, code in (("", 75), (str(time.time() - 60), 75), (str(time.time() - 31 * 60), 0)):
            with self.subTest(last_wake=awake):
                self.left(volume, 10 * 60)
                woke.write_text(awake)
                volume.check("prepare-update", code)
                self.assertIs(volume.gate.exists(), code == 75)

    def test_the_same_package_repairs_what_it_left_before_its_receipt(self):
        for name, receipt in (("over an earlier build", "10601.9.1"), ("on a Mac with none", None)):
            with self.subTest(name):
                volume = Volume(self)
                volume.install(BUILD, receipt=False)
                if receipt:
                    volume.receipt.write_bytes(plistlib.dumps({"pkg-version": receipt}))
                # Not an installation anyone may rely on, or remove by its receipt, until it is repaired.
                volume.check("verify", 65)
                volume.check("uninstall", 65)
                volume.check("prepare-update", 0, "ready")
                volume.check("begin")
                volume.check("finish")
                self.assertFalse(volume.gate.exists())
        # It can stop before every file is there. With none there, there is nothing to vouch for.
        volume = Volume(self)
        volume.install(BUILD, receipt=False)
        volume.receipt.write_bytes(plistlib.dumps({"pkg-version": "10601.9.1"}))
        volume.ctl.unlink()
        volume.check("begin")
        volume.gate.rmdir()
        shutil.rmtree(volume.app)
        volume.mgmt.unlink()
        volume.check("begin", 65, "Missing ")

    def test_what_is_not_wholly_this_package_is_still_refused(self):
        volume = Volume(self)
        volume.install(BUILD, receipt=False)
        for name, spoil, mend in (
            ("another build", lambda: volume.app_build("10601.11.1"), lambda: volume.app_build(BUILD)),
            ("a signature that fails", (volume.root / "wrong-signature").touch, (volume.root / "wrong-signature").unlink),
            ("a helper others can write to", lambda: volume.ctl.chmod(0o666), lambda: volume.ctl.chmod(0o755)),
        ):
            with self.subTest(name):
                spoil()
                volume.check("begin", 65)
                volume.check("prepare-update", 65)
                self.assertFalse(volume.gate.exists())
                mend()
        volume.check("begin")

    def test_a_launch_refused_during_an_installation_does_not_fail_it(self):
        # The refusal stays on the screen until somebody closes it, and the process with it.
        volume = Volume(self)
        volume.check("begin")
        volume.install(BUILD, receipt=False)
        (volume.root / "processes").write_text(self.OPEN)
        volume.check("finish")
        self.assertFalse(volume.gate.exists())

    def test_an_app_opened_past_the_reservation_fails_the_installation_it_ran_under(self):
        volume = Volume(self)
        volume.check("begin")
        volume.install(BUILD, receipt=False)
        self.left(volume, 31)
        (volume.root / "processes").write_text(self.OPEN)
        volume.check("finish", 75, "LoonInspect was opened while they were being replaced.")
        self.assertFalse(volume.gate.exists())
        # A session check that fails says so, and not that the app was opened.
        self.left(volume, 31)
        (volume.root / "ps-fails").touch()
        volume.check("finish", 75, "Cannot check all sessions.")
        (volume.root / "ps-fails").unlink()
        (volume.root / "processes").write_text("/sbin/launchd\n")
        volume.check("begin")
        volume.check("finish")


class SigningRequirement(unittest.TestCase):
    """signature() in main.swift: every payload is held to the team's Developer ID, not to its name alone."""

    @staticmethod
    def requirement(identifier):
        return (
            f'=anchor apple generic and identifier "{identifier}" and certificate leaf[subject.OU] = "{TEAM}" '
            "and certificate leaf[field.1.2.840.113635.100.6.1.13] exists"
        )

    def test_each_payload_is_checked_against_its_identifier_the_team_and_the_developer_id_leaf(self):
        volume = Volume(self)
        volume.install(BUILD)
        volume.check("verify", 0, f"installed {BUILD}")
        asked = [json.loads(line) for line in (volume.root / "codesign.log").read_text().splitlines()]
        expected = [
            ["--verify", "--strict", "--deep", "-R", self.requirement(identifier), str(path)]
            for path, identifier in (
                (volume.app, "io.loonsec.looninspect"),
                (volume.ctl, "io.loonsec.looninspect.ctl"),
                (volume.mgmt, "io.loonsec.looninspect.mgmt"),
            )
        ]
        self.assertEqual(asked, expected)

    def test_the_real_codesign_refuses_an_ad_hoc_binary_that_only_carries_the_name(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        impostor = Path(folder.name) / "looninspectctl"
        shutil.copy(TOOL, impostor)
        identifier = "io.loonsec.looninspect.ctl"
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", "--identifier", identifier, impostor],
                       check=True, capture_output=True)
        verify = ["/usr/bin/codesign", "--verify", "--strict", "--deep", "-R"]
        # The name alone holds, so the refusal below is the anchor, the team and the leaf.
        named = subprocess.run([*verify, f'=identifier "{identifier}"', impostor], capture_output=True)
        self.assertEqual(named.returncode, 0, named.stderr)
        held = subprocess.run([*verify, self.requirement(identifier), impostor], capture_output=True, text=True)
        self.assertNotEqual(held.returncode, 0)
        self.assertIn("failed to satisfy specified code requirement", held.stderr)


@unittest.skipIf(os.geteuid() == 0, "root removes what these cases make undeletable")
class RemovalThatStopsPartWay(unittest.TestCase):
    """#1128: a partial failure is reported (74), the tool stays until last, and the removal can be retried."""

    def test_a_payload_that_cannot_be_removed_stops_the_removal_and_a_retry_finishes_it(self):
        volume = Volume(self)
        volume.install(BUILD)
        unrelated = volume.library / "other"
        unrelated.touch()
        volume.bin.chmod(0o555)
        self.addCleanup(lambda: volume.bin.exists() and volume.bin.chmod(0o755))
        volume.check("uninstall", 74, f"Removal stopped at {volume.ctl}.")
        self.assertFalse(volume.app.exists())
        self.assertTrue(volume.ctl.exists() and volume.mgmt.exists() and volume.receipt.exists())
        self.assertFalse(volume.gate.exists(), "a stopped removal left the maintenance gate")
        # What is left is not an installation, and says so.
        volume.check("status", 65, "Missing ")
        volume.bin.chmod(0o755)
        volume.check("uninstall", 0, "removed")
        self.assertFalse(any(path.exists() for path in (volume.ctl, volume.mgmt, volume.bin, volume.receipt, volume.gate)))
        self.assertTrue(unrelated.exists())
        volume.check("uninstall", 0, "absent")

    def test_a_tool_that_cannot_remove_itself_says_the_receipt_is_already_gone(self):
        volume = Volume(self)
        volume.install(BUILD)
        subprocess.run(["/usr/bin/chflags", "uchg", volume.mgmt], check=True)
        self.addCleanup(lambda: volume.mgmt.exists() and subprocess.run(["/usr/bin/chflags", "nouchg", volume.mgmt]))
        volume.check("uninstall", 74, "Receipt removed but the management tool remains.")
        self.assertTrue(volume.mgmt.exists())
        self.assertFalse(any(path.exists() for path in (volume.app, volume.ctl, volume.receipt, volume.gate)))


class WhatARemovalLeaves(unittest.TestCase):
    """#1128: only the managed payload and the receipt go. Each user's files stay, through a reinstall too."""

    def test_removal_takes_the_managed_payload_and_the_receipt_and_nothing_else(self):
        volume = Volume(self)
        volume.install(BUILD)
        (volume.app / "Contents/MacOS").mkdir()
        (volume.app / "Contents/MacOS/LoonInspect").write_text("fixture")
        kept = {
            "Users/test/Library/Application Support/LoonInspect/pgdata/PG_VERSION": "17\n",
            "Users/test/Library/Application Support/LoonInspect/update-attempt.json": "{}",
            "Users/test/Library/Preferences/io.loonsec.looninspect.plist": "preferences",
            "Users/test/Library/Keychains/login.keychain-db": "keychain",
            "Users/test/Documents/LoonInspect Exports/devices.csv": "serial\n",
            "Users/test/Applications/LoonInspect.app/Contents/Info.plist": "a personal copy",
            "Users/other/Library/Application Support/LoonInspect/pgdata/PG_VERSION": "17\n",
            "Library/Preferences/io.loonsec.looninspect.plist": "a profile's preferences",
            "Library/LoonInspect/other": "not this package's",
            "Applications/Another.app/Contents/Info.plist": "another app",
        }
        for name, text in kept.items():
            path = volume.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        (volume.library / "data").symlink_to(volume.home / "Library/Application Support/LoonInspect/pgdata")
        installed = volume.snapshot()
        managed = {name for name in installed if name == "receipt" or name.startswith(("Applications/LoonInspect.app", "Library/LoonInspect/bin"))}
        self.assertEqual(len(managed), 9, sorted(managed))

        preview = volume.check("uninstall --dry-run", 0, "All user data stays in place.")
        self.assertEqual(preview.stdout.count("Would remove "), 3)
        self.assertEqual(volume.snapshot(), installed, "a dry run changed the volume")

        volume.check("uninstall", 0, "removed")
        removed = volume.snapshot()
        self.assertEqual(set(installed) - set(removed), managed)
        self.assertEqual(removed, {name: entry for name, entry in installed.items() if name not in managed})

        # The same data is there for the next installation (#1128's reinstall).
        volume.check("begin")
        volume.install(BUILD)
        volume.check("finish")
        volume.check("verify", 0, f"installed {BUILD}")
        again = volume.snapshot()
        self.assertEqual({name: entry for name, entry in again.items() if name not in managed}, removed)

    def test_the_sources_reach_no_user_store_and_delete_only_what_inspect_returned(self):
        main, platform = MAIN.read_text(), PLATFORM.read_text()
        for reach in ("import Security", "SecItem", "SecKeychain", "UserDefaults", "CFPreferences", "NSHomeDirectory",
                      "homeDirectory", "NSSearchPath", "urls(for:", "getpwuid", "getpwnam", "/Users", "Application Support",
                      "expandingTildeInPath", '"~', "getenv(", "processInfo.environment", "/bin/sh", "/bin/rm", "trashItem"):
            self.assertNotIn(reach, main + platform, f"the management tool now names {reach}")
        # Every deletion, and what each is given.
        self.assertEqual(main.count("removeItem("), 0)
        self.assertIn("let paths = try inspect(version, partial: true)", main)
        # The app goes through the folder inspect() checked, each entry relative to its own folder.
        self.assertIn("if payload.path == app { try removeApp(payload, build: build); continue }", main)
        self.assertEqual(main.count("unlinkat("), 3)
        self.assertEqual(main.count("unlinkat(folder, name, "), 2)
        self.assertIn("guard unlinkat(parent, name, AT_REMOVEDIR) == 0", main)
        # Every open refuses to follow a link.
        self.assertEqual(main.count("O_NOFOLLOW"), main.count("open(") + main.count("openat("))
        self.assertEqual(main.count("unlink("), 2)
        self.assertIn("guard unlink(payload.path) == 0 else {", main)
        self.assertIn("paths.contains(where: { $0.path == mgmt }) && unlink(mgmt) != 0", main)
        self.assertEqual(main.count("rmdir("), 2)
        self.assertIn("guard rmdir(gate) == 0", main)
        self.assertIn("for dir in [bin, library] { _ = rmdir(dir) }", main)
        for deletion in ("removeItem(", "unlink(", "unlinkat(", "rmdir(", "Process("):
            self.assertEqual(platform.count(deletion), 1 if deletion == "Process(" else 0, deletion)
        # A privileged run reads its arguments once and hands its own tools a fixed environment.
        self.assertEqual(main.count("CommandLine.arguments"), 1)
        self.assertIn('task.environment = ["PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "C"]', platform)


def files_under(root):
    """Each path below root with its kind, mode and content. A link is recorded, never followed."""
    found = {}
    for folder, folders, files in os.walk(root, followlinks=False):
        for name in folders + files:
            path = Path(folder) / name
            info = path.lstat()
            key = str(path.relative_to(root))
            if stat.S_ISLNK(info.st_mode):
                found[key] = ("link", os.readlink(path))
            elif stat.S_ISDIR(info.st_mode):
                found[key] = ("folder", stat.S_IMODE(info.st_mode))
            else:
                found[key] = ("file", stat.S_IMODE(info.st_mode), hashlib.sha256(path.read_bytes()).hexdigest())
    return found


def outside_applications(snapshot):
    return {name: entry for name, entry in snapshot.items() if not name.startswith("Applications/")}


class RemovalThroughTheCheckedFolder(unittest.TestCase):
    """uninstall removes the app through the folder it checked, and leaves whatever takes the app's name later."""

    FILES = 2000

    def test_a_link_that_takes_the_apps_name_after_the_check_is_left_and_nothing_is_removed(self):
        volume = Volume(self)
        volume.install(BUILD)
        other = volume.root / "Users/other/Library/Application Support/LoonInspect/pgdata"
        other.mkdir(parents=True)
        (other / "PG_VERSION").write_text("17\n")
        app, before = files_under(volume.app), volume.snapshot()
        (volume.root / "replace-app").write_text(str(other))
        volume.check("uninstall", 65, "changed after it was checked, so nothing was removed")
        self.assertEqual(os.readlink(volume.app), str(other))
        self.assertEqual(files_under(volume.root / "Applications/Moved.app"), app)
        # The helpers, the receipt and the other account's files are as they were, and the gate is released.
        self.assertEqual(outside_applications(volume.snapshot()), outside_applications(before))

    def test_a_copy_that_takes_the_apps_name_after_the_check_is_left_and_nothing_is_removed(self):
        volume = Volume(self)
        volume.install(BUILD)
        app, before = files_under(volume.app), volume.snapshot()
        (volume.root / "replace-app").write_text("")
        # Same build, owner and mode: only being another folder than the one checked sets it apart.
        volume.check("uninstall", 65, "changed after it was checked, so nothing was removed")
        self.assertEqual(files_under(volume.app), app)
        self.assertEqual(files_under(volume.root / "Applications/Moved.app"), app)
        self.assertEqual(outside_applications(volume.snapshot()), outside_applications(before))

    def test_an_app_moved_while_its_files_are_removed_loses_only_its_own_files(self):
        volume = Volume(self)
        volume.install(BUILD)
        many = volume.app / "Contents/Resources/many"
        many.mkdir(parents=True)
        for index in range(self.FILES):
            (many / f"part{index:04}").write_text("app")
        # Another account's files, laid out under the app's own names.
        elsewhere = volume.root / "Users/other/LoonInspect.app"
        shutil.copytree(volume.app, elsewhere, symlinks=True)
        kept = files_under(elsewhere)
        # Stop the tool as soon as it removes its first file in many/, move the app and give its name to a link.
        watch = os.open(many, os.O_RDONLY)
        self.addCleanup(os.close, watch)
        queue = select.kqueue()
        self.addCleanup(queue.close)
        queue.control([select.kevent(watch, filter=select.KQ_FILTER_VNODE,
                                     flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR, fflags=select.KQ_NOTE_WRITE)], 0)
        env = {"PATH": os.environ["PATH"], "HOME": str(volume.home), "CFFIXED_USER_HOME": str(volume.home)}
        tool = subprocess.Popen([volume.tool, "uninstall"], cwd=volume.root, env=env, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            woke = queue.control(None, 1, 20)
            tool.send_signal(signal.SIGSTOP)
            self.assertTrue(woke, "the removal never reached the app's files")
            left = len(os.listdir(many))
            self.assertTrue(0 < left < self.FILES, f"the move has to land part way: {left} of {self.FILES} files were left")
            os.rename(volume.app, volume.root / "Applications/Moved.app")
            os.symlink(elsewhere, volume.app)
        finally:
            tool.send_signal(signal.SIGCONT)
            _, err = tool.communicate(timeout=60)
        self.assertEqual(files_under(elsewhere), kept, "the removal reached files outside the app")
        self.assertEqual(tool.returncode, 74, err)
        self.assertIn("was moved while it was being removed", err)
        self.assertEqual(os.listdir(volume.root / "Applications/Moved.app"), [])
        self.assertEqual(os.readlink(volume.app), str(elsewhere))
        self.assertTrue(volume.ctl.exists() and volume.mgmt.exists() and volume.receipt.exists())
        self.assertFalse(volume.gate.exists(), "a stopped removal left the maintenance gate")

    @unittest.skipIf(os.geteuid() == 0, "a folder's mode does not stop uid 0")
    def test_a_removal_that_stops_inside_the_app_names_the_entry_and_keeps_the_rest(self):
        volume = Volume(self)
        volume.install(BUILD)
        locked = volume.app / "Contents/Resources/locked"
        locked.mkdir(parents=True)
        (locked / "part").write_text("app")
        locked.chmod(0o555)
        self.addCleanup(lambda: locked.exists() and locked.chmod(0o755))
        before = outside_applications(volume.snapshot())
        volume.check("uninstall", 74, f"Removal stopped at {locked}/part. Nothing outside {volume.app} was removed. "
                                      "Check permissions and retry uninstall.")
        self.assertTrue((locked / "part").exists())
        self.assertEqual(outside_applications(volume.snapshot()), before)

    def test_a_link_inside_the_app_is_removed_and_what_it_names_is_kept(self):
        volume = Volume(self)
        volume.install(BUILD)
        data = volume.home / "Library/Application Support/LoonInspect/pgdata"
        data.mkdir(parents=True)
        (data / "PG_VERSION").write_text("17\n")
        resources = volume.app / "Contents/Resources"
        resources.mkdir()
        (resources / "data").symlink_to(data)
        (resources / "version").symlink_to(data / "PG_VERSION")
        kept = files_under(data)
        volume.check("uninstall", 0, "removed")
        self.assertFalse(os.path.lexists(volume.app))
        self.assertEqual(files_under(data), kept)


class SessionsAsTheRealPsListsThem(unittest.TestCase):
    """#1116, #1127, #1128: replacement and removal defer while any session runs, or while that cannot be told."""

    def listed(self, argv0):
        output = subprocess.check_output(["/bin/ps", "-axww", "-o", "comm="], text=True)
        return argv0 in output.splitlines()

    def wait_until(self, condition):
        deadline = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), deadline, "ps never showed the change")
            time.sleep(0.05)

    def test_a_running_session_defers_replacement_and_removal_until_it_is_gone(self):
        volume = Volume(self, RENAMED_TOOL)
        volume.install(BUILD)
        (volume.root / "real-ps").touch()
        (volume.root / "processes").unlink()
        volume.check("prepare-update", 0, "ready")
        before = volume.snapshot()
        sessions = (
            NAME,  # the app, as a session started by name lists it
            f"{volume.root}/Users/other/Applications/{NAME}",  # the app's executable under any path
            f"/Users/other/Applications/{NAME}.app/Contents/Resources/postgres/bin/postgres",  # a bundled service
        )
        for argv0 in sessions:
            with self.subTest(argv0):
                session = subprocess.Popen([argv0, "60"], executable="/bin/sleep")
                try:
                    self.wait_until(lambda: self.listed(argv0))
                    for action in ("begin", "prepare-update", "uninstall"):
                        volume.check(action, 75, "LoonInspect or a bundled service is running.")
                        self.assertEqual(volume.snapshot(), before, f"{action} changed the volume, or left the gate")
                finally:
                    session.kill()
                    session.wait()
                self.wait_until(lambda: not self.listed(argv0))
                volume.check("prepare-update", 0, "ready")

    def test_a_session_check_that_cannot_be_made_defers(self):
        volume = Volume(self)
        volume.install(BUILD)
        (volume.root / "ps-fails").touch()
        before = volume.snapshot()
        for action in ("begin", "prepare-update", "uninstall"):
            volume.check(action, 75, "Cannot check all sessions.")
            self.assertEqual(volume.snapshot(), before, f"{action} changed the volume, or left the gate")


if __name__ == "__main__":
    unittest.main()
