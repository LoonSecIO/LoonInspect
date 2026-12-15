"""The management tool's guards that test_mgmt.py leaves open (#1116, #1117, #1127, #1128).

Each case runs macos/mgmt/main.swift itself against a private volume: a build that left its receipt
behind, a finish that finds the wrong payload, the signing requirement, a removal that stops part way,
what a removal leaves alone, and sessions as the real ps lists them. Nothing here invokes the system
installer or the receipt database, and nothing reads or stops this Mac's own LoonInspect.
"""

import hashlib
import json
import os
import plistlib
import shutil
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

# test_mgmt.py's fixture Platform, with three additions: codesign's arguments are kept, ps can fail,
# and ps can be the real one.
FIXTURE = r'''
import Darwin
import Foundation
let volume = FileManager.default.currentDirectoryPath
let owner = getuid()
let systemMajor = 26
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
            if name in ("processes", "codesign.log", "real-ps", "ps-fails", "wrong-signature"):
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
        volume.check("finish", 65, "Missing or unmanaged path")
        self.assertFalse(volume.gate.exists())
        # A file where the gate folder belongs is not the installer's reservation either.
        volume.gate.write_text("planted")
        volume.check("finish", 65, "Missing or unmanaged path")
        self.assertEqual(volume.gate.read_text(), "planted")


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
        self.assertEqual(main.count("removeItem("), 1)
        self.assertIn("for path in paths where path != mgmt {\n        do { try fm.removeItem(atPath: path) }", main)
        self.assertIn("let paths = try inspect(version, partial: true)", main)
        self.assertEqual(main.count("unlink("), 1)
        self.assertIn("paths.contains(mgmt) && unlink(mgmt) != 0", main)
        self.assertEqual(main.count("rmdir("), 2)
        self.assertIn("guard rmdir(gate) == 0", main)
        self.assertIn("for dir in [bin, library] { _ = rmdir(dir) }", main)
        for deletion in ("removeItem(", "unlink(", "rmdir(", "Process("):
            self.assertEqual(platform.count(deletion), 1 if deletion == "Process(" else 0, deletion)
        # A privileged run reads its arguments once and hands its own tools a fixed environment.
        self.assertEqual(main.count("CommandLine.arguments"), 1)
        self.assertIn('task.environment = ["PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "C"]', platform)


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
