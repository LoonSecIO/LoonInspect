"""What build-mgmt-pkg.sh builds, and what it refuses to build (#1114, #1117, #1127).

The script itself runs, from a scratch copy of macos/ so that nothing is read from or written to this
checkout's macos/build. The signing tools, the compiler, git and xcrun are stand-ins that keep what they
were asked; pkgbuild, pkgutil and lsbom are the real ones, which need no privileges. No identity, keychain
or notary service is used, nothing is installed, and no receipt is written.

The signatures themselves are not checked here: a stand-in cannot make one. verify_mgmt_pkg.py checks them
on a package a Developer ID built, and test_mgmt_guards.py holds the requirement the installed tool asks for.
"""

import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

MAC = Path(__file__).resolve().parents[1]
TEAM = "ABCDE12345"
BUILD = "10601.10.1"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
APPLICATION = f"Developer ID Application: Test Org ({TEAM})"
INSTALLER = f"Developer ID Installer: Test Org ({TEAM})"
PKGBUILD_REACHED = 42

# Each stand-in appends its arguments to a file named for it. codesign prints the team the way the real
# one does for `-dv`; git answers the two questions the script asks; pkgbuild stops the build where it is.
STAND_IN = r'''#!%s
import json, os, sys
name, args = os.path.basename(sys.argv[0]), sys.argv[1:]
with open(os.path.join(os.environ["STAND_IN_LOG"], name), "a") as log:
    log.write(json.dumps(args) + "\n")
if name == "codesign" and args[:1] == ["-dv"]:
    print("TeamIdentifier=" + os.environ["STAND_IN_TEAM"], file=sys.stderr)
elif name == "swiftc":
    with open(args[args.index("-o") + 1], "w") as output:
        output.write("not a real executable\n")
elif name == "git" and "rev-parse" in args:
    print(os.environ["STAND_IN_COMMIT"])
elif name == "git" and "status" in args:
    sys.stdout.write(os.environ.get("STAND_IN_STATUS", ""))
elif name == "xcrun" and os.environ.get("STAND_IN_STAPLER") == "fails":
    sys.exit(1)
elif name == "pkgbuild":
    # The script removes its work folder as it exits, so the component list is kept here.
    with open(args[args.index("--component-plist") + 1], "rb") as component:
        with open(os.path.join(os.environ["STAND_IN_LOG"], "component.plist"), "wb") as kept:
            kept.write(component.read())
    sys.exit(%d)
''' % (sys.executable, PKGBUILD_REACHED)


class Workbench:
    """A scratch copy of what the script reads, a small app where it expects the built one, and the stand-ins."""

    def __init__(self, cleanup, *, pkgbuild_stands_in):
        folder = tempfile.TemporaryDirectory()
        cleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.mac = self.root / "macos"
        shutil.copytree(MAC / "scripts", self.mac / "scripts")
        shutil.copytree(MAC / "mgmt", self.mac / "mgmt")
        (self.mac / "tests").mkdir()
        shutil.copy(MAC / "tests/verify_mgmt_pkg.py", self.mac / "tests")
        (self.mac / "shell/cli").mkdir(parents=True)
        shutil.copy(MAC / "shell/cli/main.swift", self.mac / "shell/cli")
        (self.mac / "shell/Sources/LoonInspect").mkdir(parents=True)
        shutil.copy(MAC / "shell/Sources/LoonInspect/InventorySocket.swift", self.mac / "shell/Sources/LoonInspect")
        self.build = self.mac / "build"
        self.app = self.build / "LoonInspect.app"
        (self.app / "Contents/MacOS").mkdir(parents=True)
        (self.app / "Contents/Resources").mkdir()
        info = {"CFBundleIdentifier": "io.loonsec.looninspect", "CFBundleExecutable": "LoonInspect", "CFBundlePackageType": "APPL",
                "CFBundleShortVersionString": "1.6.1", "CFBundleVersion": BUILD}
        (self.app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
        (self.app / "Contents/MacOS/LoonInspect").write_text("not a real executable\n")
        self.manifest(tree="clean", commit=COMMIT)
        # Modes set here and not left to this process's umask: the package carries them as they are.
        for path in (self.app, *self.app.rglob("*")):
            path.chmod(0o755 if path.is_dir() or path.name == "LoonInspect" else 0o644)
        self.log = self.root / "asked"
        self.log.mkdir()
        self.stand_ins = self.root / "stand-ins"
        self.stand_ins.mkdir()
        names = ["codesign", "swiftc", "git", "xcrun", "spctl"] + (["pkgbuild"] if pkgbuild_stands_in else [])
        for name in names:
            (self.stand_ins / name).write_text(STAND_IN)
            (self.stand_ins / name).chmod(0o755)
        # The script's own python3, for verify_mgmt_pkg.py, is the one running this test.
        (self.stand_ins / "python3").symlink_to(sys.executable)

    def manifest(self, **facts):
        (self.app / "Contents/Resources/build-manifest.json").write_text(json.dumps(facts))

    def run(self, *arguments, **changes):
        env = {
            "PATH": f"{self.stand_ins}:/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": str(self.root),
            "TMPDIR": str(self.root),
            "STAND_IN_LOG": str(self.log),
            "STAND_IN_TEAM": TEAM,
            "STAND_IN_COMMIT": COMMIT,
            "SIGN_IDENTITY": APPLICATION,
        }
        for name, value in changes.items():
            if value is None:
                env.pop(name, None)
            else:
                env[name] = value
        return subprocess.run(["/bin/bash", self.mac / "scripts/build-mgmt-pkg.sh", *arguments], env=env, cwd=self.root,
                              capture_output=True, text=True, timeout=120)

    def asked(self, name):
        log = self.log / name
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def packages(self):
        return sorted(path.name for path in self.build.glob("*.pkg*"))


class TestPackage(unittest.TestCase):
    """`--test` end to end: the package pkgbuild makes from this script's payload, scripts and component list."""

    @classmethod
    def setUpClass(cls):
        cls.bench = Workbench(cls.addClassCleanup, pkgbuild_stands_in=False)
        cls.result = cls.bench.run("--test")
        cls.made = sorted(cls.bench.build.glob("*.pkg"))
        cls.expanded = cls.bench.root / "expanded"
        if cls.result.returncode == 0 and len(cls.made) == 1:
            cls.pkg = cls.made[0]
            subprocess.run(["/usr/sbin/pkgutil", "--expand-full", cls.pkg, cls.expanded], check=True)

    def setUp(self):
        # The script ends with verify_mgmt_pkg.py's own checks of the package it made. A payload that breaks
        # them leaves no package, and every test here then says so in that script's words.
        self.assertTrue(
            self.result.returncode == 0 and len(self.made) == 1,
            f"build-mgmt-pkg.sh --test made no package (exit {self.result.returncode}):\n{self.result.stdout}{self.result.stderr}",
        )

    def test_a_test_build_is_named_unsigned_and_is_given_no_installer_identity(self):
        self.assertEqual(self.pkg.name, f"LoonInspect-{BUILD}-arm64-TEST-UNSIGNED.pkg")
        self.assertEqual(self.bench.packages(), [self.pkg.name, self.pkg.name + ".sha256"])
        self.assertIn("PASS: managed package paths, ownership, receipt, scripts, app and helper signatures", self.result.stdout)
        digest = subprocess.check_output(["/usr/bin/shasum", "-a", "256", self.pkg], text=True).split()[0]
        self.assertEqual((self.bench.build / (self.pkg.name + ".sha256")).read_text(), f"{digest}  {self.pkg.name}\n")
        signature = subprocess.run(["/usr/sbin/pkgutil", "--check-signature", self.pkg], capture_output=True, text=True)
        self.assertIn("Status: no signature", signature.stdout)
        # Neither Apple's notary service nor Gatekeeper is asked about a test package.
        self.assertEqual(self.bench.asked("xcrun"), [])
        self.assertEqual(self.bench.asked("spctl"), [])

    def test_the_package_installs_to_the_startup_disk_and_cannot_be_relocated(self):
        info = ET.parse(self.expanded / "PackageInfo").getroot()
        self.assertEqual(
            {name: info.get(name) for name in ("identifier", "version", "install-location", "relocatable")},
            {"identifier": "io.loonsec.looninspect.managed", "version": BUILD, "install-location": "/", "relocatable": "false"},
        )
        self.assertEqual([bundle.get("id") for bundle in info.findall("relocate/bundle")], [], "the package offers to follow a moved app")
        bundles = [(bundle.get("path"), bundle.get("id"), bundle.get("CFBundleVersion")) for bundle in info.findall("bundle")]
        self.assertEqual(bundles, [("./Applications/LoonInspect.app", "io.loonsec.looninspect", BUILD)])
        # Only a newer build replaces the app, and only an app with this identifier is the one upgraded.
        self.assertEqual([bundle.get("id") for bundle in info.findall("bundle-version/bundle")], ["io.loonsec.looninspect"])
        self.assertEqual([bundle.get("id") for bundle in info.findall("upgrade-bundle/bundle")], ["io.loonsec.looninspect"])
        self.assertEqual([bundle.get("id") for bundle in info.findall("strict-identifier/bundle")], ["io.loonsec.looninspect"])
        self.assertEqual({script.tag: script.get("file") for script in info.find("scripts")},
                         {"preinstall": "./preinstall", "postinstall": "./postinstall"})

    def test_everything_in_the_payload_is_roots_and_nobody_else_may_write_it(self):
        listing = subprocess.check_output(["/usr/bin/lsbom", self.expanded / "Bom"], text=True)
        entries = {row[0]: row[1:3] for row in (line.split("\t") for line in listing.splitlines())}
        self.assertEqual(
            {name: entries.get(name) for name in ("./Applications/LoonInspect.app", "./Library/LoonInspect", "./Library/LoonInspect/bin")},
            {"./Applications/LoonInspect.app": ["40755", "0/0"], "./Library/LoonInspect": ["40755", "0/0"],
             "./Library/LoonInspect/bin": ["40755", "0/0"]},
        )
        for tool in ("looninspectctl", "looninspect-mgmt"):
            self.assertEqual(entries.get(f"./Library/LoonInspect/bin/{tool}"), ["100755", "0/0"], tool)
        # Everything LoonInspect installs is root's, whoever built the package. The folders above it
        # (/Applications, /Library) are the system's, and how pkgbuild lists those is Apple's to decide.
        installed = {name: entry for name, entry in entries.items()
                     if name.startswith(("./Applications/LoonInspect.app", "./Library/LoonInspect"))}
        self.assertGreater(len(installed), 5, sorted(entries))
        for name, (_, owner) in installed.items():
            self.assertEqual(owner, "0/0", name)
        # The app is carried as it was built: the script changes no mode inside it. The stand-in's are set
        # above (755 and 644), so nobody but root may write any of it. A real app's are build-app.sh's to hold.
        for path in (self.bench.app, *self.bench.app.rglob("*")):
            name = "./Applications/" + str(path.relative_to(self.bench.build))
            self.assertEqual(entries[name][0], format(path.lstat().st_mode, "o"), name)

    def test_the_payload_is_the_app_and_the_two_tools_and_starts_nothing_at_login_or_boot(self):
        payload = self.expanded / "Payload"
        outside_the_app = sorted(str(path.relative_to(payload)) for path in payload.rglob("*")
                                 if "LoonInspect.app" not in path.relative_to(payload).parts[1:2] or path.name == "LoonInspect.app")
        self.assertEqual(outside_the_app, [
            "Applications", "Applications/LoonInspect.app", "Library", "Library/LoonInspect", "Library/LoonInspect/bin",
            "Library/LoonInspect/bin/looninspect-mgmt", "Library/LoonInspect/bin/looninspectctl",
        ])
        # So nothing is put where launchd looks (/Library/LaunchAgents, /Library/LaunchDaemons), and the
        # only scripts are the two steps and the tool they run.
        self.assertEqual(sorted(path.name for path in (self.expanded / "Scripts").iterdir()), ["check", "postinstall", "preinstall"])

    def test_each_installer_script_is_the_destination_check_and_the_tools_own_step(self):
        for script, step in (("preinstall", "begin"), ("postinstall", "finish")):
            self.assertEqual(
                (self.expanded / "Scripts" / script).read_text(),
                "#!/bin/sh\nset -eu\n"
                '[ "$3" = / ] || { echo "Select the running Mac\'s startup disk for LoonInspect." >&2; exit 1; }\n'
                f'exec "$(/usr/bin/dirname "$0")/check" {step}\n',
                script,
            )

    def test_the_installer_scripts_refuse_any_destination_but_the_startup_disk(self):
        scripts = self.bench.root / "scripts-under-test"
        scripts.mkdir()
        called = scripts / "called"
        (scripts / "check").write_text(f'#!/bin/sh\necho "$@" >> "{called}"\nexit 75\n')
        (scripts / "check").chmod(0o755)
        for script, step in (("preinstall", "begin"), ("postinstall", "finish")):
            shutil.copy(self.expanded / "Scripts" / script, scripts / script)
            for destination in ("/Volumes/Other", "/Volumes/Other/", "", "//", "/."):
                refused = subprocess.run([scripts / script, self.pkg, "/", destination, "/"], capture_output=True, text=True)
                self.assertEqual((refused.returncode, refused.stdout, refused.stderr),
                                 (1, "", "Select the running Mac's startup disk for LoonInspect.\n"), (script, destination))
            self.assertFalse(called.exists(), f"{script} ran the tool for another destination")
            # On the startup disk the tool's step runs, and its status is the script's: a deferral reaches the installer.
            taken = subprocess.run([scripts / script, self.pkg, "/", "/", "/"], capture_output=True, text=True)
            self.assertEqual((taken.returncode, called.read_text()), (75, step + "\n"), script)
            called.unlink()
            # The installer always passes a destination. Without one the script stops, and the tool is not run.
            missing = subprocess.run([scripts / script], capture_output=True, text=True)
            self.assertNotEqual(missing.returncode, 0)
            self.assertFalse(called.exists())

    def test_the_tools_are_built_for_apple_silicon_and_signed_under_their_own_names(self):
        compiles = self.bench.asked("swiftc")
        self.assertEqual([Path(args[args.index("-o") + 1]).name for args in compiles], ["looninspectctl", "looninspect-mgmt", "check"])
        for args in compiles:
            self.assertEqual(args[args.index("-target") + 1], "arm64-apple-macosx26.0")
        # begin and finish exist only in the installer's copy.
        self.assertEqual(["PACKAGE_SCRIPT" in args for args in compiles], [False, False, True])
        signed = [args for args in self.bench.asked("codesign") if "--sign" in args]
        self.assertEqual(
            [(Path(args[-1]).name, args[args.index("--identifier") + 1]) for args in signed],
            [("looninspectctl", "io.loonsec.looninspect.ctl"), ("looninspect-mgmt", "io.loonsec.looninspect.mgmt"),
             ("check", "io.loonsec.looninspect.pkgcheck")],
        )
        for args in signed:
            self.assertEqual(args[:7], ["--force", "--sign", APPLICATION, "--timestamp", "--options", "runtime", "--identifier"])
        held = f'=anchor apple generic and certificate leaf[subject.OU] = "{TEAM}" and certificate leaf[field.1.2.840.113635.100.6.1.13] exists'
        checked = [Path(args[-1]).name for args in self.bench.asked("codesign") if args[:4] == ["--verify", "--strict", "-R", held]]
        self.assertEqual(checked, ["looninspectctl", "looninspect-mgmt", "check"])


class ReleaseGates(unittest.TestCase):
    """`--release` (#1114, #1117): every input is checked before pkgbuild is run, and each refusal says which."""

    GOOD = {"EXPECTED_TEAM_ID": TEAM, "INSTALLER_IDENTITY": INSTALLER, "NOTARY_PROFILE": "profile"}

    def bench(self):
        return Workbench(self.addCleanup, pkgbuild_stands_in=True)

    def assert_refused(self, bench, result, sentence):
        self.assertEqual((result.returncode, result.stderr), (1, f"build-mgmt-pkg: {sentence}\n"))
        self.assertEqual(bench.asked("pkgbuild"), [], "pkgbuild ran for a release that should have been refused")
        self.assertEqual(bench.packages(), [])

    def test_a_release_with_every_input_right_reaches_pkgbuild_with_the_installer_identity(self):
        bench = self.bench()
        result = bench.run("--release", **self.GOOD)
        self.assertEqual(result.returncode, PKGBUILD_REACHED, result.stderr)
        (asked,) = bench.asked("pkgbuild")
        for option, value in (("--install-location", "/"), ("--ownership", "recommended"), ("--version", BUILD),
                              ("--identifier", "io.loonsec.looninspect.managed"), ("--sign", INSTALLER)):
            self.assertEqual(asked[asked.index(option) + 1], value, option)
        self.assertIn("--timestamp", asked)
        self.assertEqual([args[:2] for args in bench.asked("xcrun")], [["stapler", "validate"]])
        # Only the top-level app is a bundle the installer replaces, and it is never followed to a moved copy.
        self.assertEqual(plistlib.loads((bench.log / "component.plist").read_bytes()), [{
            "RootRelativeBundlePath": "Applications/LoonInspect.app", "BundleIsRelocatable": False, "BundleIsVersionChecked": True,
            "BundleHasStrictIdentifier": True, "BundleOverwriteAction": "upgrade",
        }])

    def test_the_same_inputs_make_no_signed_package_in_test_mode(self):
        bench = self.bench()
        result = bench.run("--test", **self.GOOD)
        self.assertEqual(result.returncode, PKGBUILD_REACHED, result.stderr)
        (asked,) = bench.asked("pkgbuild")
        self.assertNotIn("--sign", asked)
        self.assertEqual(asked[asked.index("--ownership") + 1], "recommended")

    def test_each_wrong_or_missing_release_input_is_refused_before_pkgbuild(self):
        team = "Confirm the release team and EXPECTED_TEAM_ID."
        installer = "Select the matching organization Developer ID Installer identity."
        cases = (
            ("no expected team", {"EXPECTED_TEAM_ID": None}, team),
            ("another expected team", {"EXPECTED_TEAM_ID": "ZZZZZ99999"}, team),
            ("no installer identity", {"INSTALLER_IDENTITY": None}, installer),
            ("another team's installer identity", {"INSTALLER_IDENTITY": "Developer ID Installer: Other Org (ZZZZZ99999)"}, installer),
            ("the application identity", {"INSTALLER_IDENTITY": APPLICATION}, installer),
            ("an installer identity of another kind", {"INSTALLER_IDENTITY": f"3rd Party Mac Developer Installer: Test Org ({TEAM})"}, installer),
            ("no notary profile", {"NOTARY_PROFILE": None}, "Set NOTARY_PROFILE before making the release package."),
            ("an empty notary profile", {"NOTARY_PROFILE": ""}, "Set NOTARY_PROFILE before making the release package."),
            ("a tree with changes", {"STAND_IN_STATUS": " M macos/mgmt/main.swift\n"}, "Rebuild the app from this clean commit before packaging."),
            ("another commit checked out", {"STAND_IN_COMMIT": "f" * 40}, "Rebuild the app from this clean commit before packaging."),
        )
        for name, changes, sentence in cases:
            with self.subTest(name):
                bench = self.bench()
                self.assert_refused(bench, bench.run("--release", **{**self.GOOD, **changes}), sentence)

    def test_an_app_built_from_a_changed_tree_is_refused(self):
        bench = self.bench()
        bench.manifest(tree="dirty", commit=COMMIT)
        self.assert_refused(bench, bench.run("--release", **self.GOOD), "Rebuild the app from this clean commit before packaging.")

    def test_an_app_apple_has_not_stapled_is_refused(self):
        bench = self.bench()
        result = bench.run("--release", **self.GOOD, STAND_IN_STAPLER="fails")
        self.assertNotIn(result.returncode, (0, PKGBUILD_REACHED))
        self.assertEqual(bench.asked("pkgbuild"), [])
        self.assertEqual(bench.packages(), [])

    def test_neither_mode_packages_an_app_no_developer_id_signed(self):
        for mode in ("--test", "--release"):
            with self.subTest(mode):
                bench = self.bench()
                self.assert_refused(bench, bench.run(mode, **self.GOOD, SIGN_IDENTITY="-"),
                                    "Build the app with Developer ID Application before packaging.")
                bench = self.bench()
                self.assert_refused(bench, bench.run(mode, **self.GOOD, STAND_IN_TEAM="not set"),
                                    "No signing team on the application. Rebuild with Developer ID Application.")

    def test_a_mode_must_be_named_and_only_one(self):
        bench = self.bench()
        self.assert_refused(bench, bench.run(**self.GOOD),
                            "Specify --test for an unsigned installer or --release for a signed, notarized installer.")
        self.assert_refused(bench, bench.run("--release", "--test", **self.GOOD), "Supply one build mode.")


if __name__ == "__main__":
    unittest.main()
