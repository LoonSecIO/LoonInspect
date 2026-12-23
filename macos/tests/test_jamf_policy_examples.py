"""The two Jamf policy examples, run the way a policy runs them (#1118, #1129).

macos/mgmt/jamf-policy-prepare.sh runs before the package installs and jamf-policy-verify.sh after it. Each
is read from macos/mgmt, its /Library/LoonInspect/bin is swapped for a private volume in a scratch folder,
and it is run with /bin/sh and again with /bin/dash, as test_inventory_cli.py runs jamf-ea.sh.

The tools on that volume are the product's own, so a change in what either one prints or returns fails
here as a change in a script does: looninspect-mgmt is macos/mgmt/main.swift with test_mgmt.py's fixture
platform, and looninspectctl is macos/shell/cli/main.swift with the two substitutions test_inventory_cli.py
makes. Nothing is installed. No case can reach this Mac's own LoonInspect: a swapped script that still
names a real path is refused before it runs.

Each line an example prints, and the exit status it prints it with, is written once below. The cases see
them from the runs, and the last test finds the same lines and statuses in the two tables of
docs/macos-jamf-deployment.md.
"""

import json
import os
import plistlib
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from test_mgmt import FIXTURE

MAC = Path(__file__).resolve().parents[1]
GUIDE = MAC.parent / "docs/macos-jamf-deployment.md"
BIN = "/Library/LoonInspect/bin"
SCRIPTS = ("jamf-policy-prepare.sh", "jamf-policy-verify.sh")
# /bin/sh is the shell each script names. On macOS it is bash, so dash is what catches a bashism.
SHELLS = ("/bin/sh", "/bin/dash")
BUILD = "10701.140.1"
OTHER = "10800.1.1"
# The process name the stand-in looninspectctl looks for: at most 15 bytes, and no other test's.
NAME = f"TLIJamf{os.getpid()}"

# What looninspect-mgmt says in each state a policy meets.
SESSION_OPEN = "LoonInspect or a bundled service is running. Save work and quit in every session, then retry."
MAINTENANCE = "Maintenance already in progress. Retry after the installer finishes."
UNSUPPORTED = "Unsupported macOS release. Scope this package to Apple silicon Macs on macOS 26 or 27."
APP_DIFFERS = "App build differs from the package. Check the receipt and any pending self-update before retrying."

# The one line each example prints in each state, and its exit status. {bin} is the tools' folder: the private
# volume's in a run, /Library/LoonInspect/bin in the guide. Everything is on standard output, the tool's own
# words included, so a policy log that keeps only standard output still has the reason.
PREPARE = {
    "nothing": ("No LoonInspect management tool at {bin}/looninspect-mgmt: nothing to prepare.", 0),
    "ready": ("ready", 0),
    "open": ("looninspect-mgmt: " + SESSION_OPEN, 75),
    "maintenance": ("looninspect-mgmt: " + MAINTENANCE, 75),
    "unsupported": ("looninspect-mgmt: " + UNSUPPORTED, 69),
}
VERIFY = {
    "agree": ("verified {expected}", 0),
    "no parameter": ("Not verified: set parameter 4 to the build this policy installs.", 64),
    "no tool": ("Not verified: {bin}/{tool} is not installed.", 1),
    "app differs": ("Not verified: looninspect-mgmt verify exited 65: looninspect-mgmt: " + APP_DIFFERS, 65),
    "unreadable": ("Not verified: looninspectctl build answered 'unknown' and exited 3.", 3),
    "disagree": (
        (
            "Not verified: this policy installs build {expected}, looninspect-mgmt verify answered "
            "'installed {receipt}' and looninspectctl build answered '{app}'."
        ),
        1,
    ),
}
# The values the guide's tables show where a line has a name in it.
SHOWN = {"bin": BIN, "tool": "looninspectctl", "expected": BUILD, "receipt": BUILD, "app": BUILD}


class JamfPolicyExamples(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.root = Path(cls.scratch.name).resolve()
        cls.volume = cls.root / "volume"
        cls.bin = cls.volume / "Library/LoonInspect/bin"
        cls.mgmt = cls.bin / "looninspect-mgmt"
        cls.ctl = cls.bin / "looninspectctl"
        cls.app = cls.volume / "Applications/LoonInspect.app"
        cls.gate = cls.volume / "private/var/run/io.loonsec.looninspect.maintenance"
        # The app the stand-in looninspectctl reads: a link, so that one case can show it another bundle.
        cls.seen = cls.root / "seen/LoonInspect.app"
        cls.built = cls.root / "built"
        cls.built.mkdir()
        cache = ["-module-cache-path", str(cls.root / "cache")]

        (cls.root / "Build.swift").write_text(f'let signingTeam = "TEST"\nlet packageBuild = "{BUILD}"\n')
        (cls.root / "Fixture.swift").write_text(FIXTURE)
        subprocess.run(["swiftc", *cache, MAC / "mgmt/main.swift", cls.root / "Build.swift", cls.root / "Fixture.swift",
                        "-o", cls.built / "looninspect-mgmt"], check=True)

        cli = (MAC / "shell/cli/main.swift").read_text()
        assert cli.count('"/Applications/LoonInspect.app"') == 1 and cli.count('"LoonInspect".utf8') == 1
        (cls.root / "cli").mkdir()
        (cls.root / "cli/main.swift").write_text(
            cli.replace('"/Applications/LoonInspect.app"', json.dumps(str(cls.seen))).replace('"LoonInspect".utf8', f'"{NAME}".utf8')
        )
        subprocess.run(["swiftc", *cache, MAC / "shell/Sources/LoonInspect/InventorySocket.swift", cls.root / "cli/main.swift",
                        "-o", cls.built / "looninspectctl"], check=True)

        cls.script = {}
        (cls.root / "scripts").mkdir()
        for name in SCRIPTS:
            text = (MAC / "mgmt" / name).read_text()
            assert text.startswith("#!/bin/sh\n"), name
            # An example names the two managed tools and no application: never a tool inside a person's copy.
            assert BIN + "/" in text and "/Applications" not in text, name
            swapped = text.replace(BIN, str(cls.bin))
            assert swapped.count("/Library/LoonInspect") == swapped.count(str(cls.volume) + "/Library/LoonInspect"), (
                f"{name} names a path under the real /Library/LoonInspect that this test did not swap, so it is not run."
            )
            cls.script[name] = cls.root / "scripts" / name
            cls.script[name].write_text(swapped)

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def setUp(self):
        """The private volume as the package leaves it: build BUILD installed, and no session open."""
        for folder in (self.volume, self.seen.parent):
            shutil.rmtree(folder, ignore_errors=True)
        (self.volume / "private/var/run").mkdir(parents=True)
        self.bin.mkdir(parents=True)
        for folder in (self.volume / "Library", self.bin.parent, self.bin):
            folder.chmod(0o755)
        for tool in (self.mgmt, self.ctl):
            shutil.copy2(self.built / tool.name, tool)
            tool.chmod(0o755)
        self.bundle(self.app, BUILD)
        (self.volume / "receipt").write_bytes(plistlib.dumps({"pkg-version": BUILD}))
        (self.volume / "processes").write_text("/sbin/launchd\n")
        self.seen.parent.mkdir()
        self.seen.symlink_to(self.app)

    @staticmethod
    def bundle(app, build, identifier="io.loonsec.looninspect"):
        (app / "Contents").mkdir(parents=True, exist_ok=True)
        app.chmod(0o755)
        info = {"CFBundleExecutable": "LoonInspect", "CFBundleShortVersionString": "1.7.1", "CFBundleVersion": build}
        if identifier:
            info["CFBundleIdentifier"] = identifier
        (app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))

    def run_script(self, name, shell, *parameters):
        """One run, from the private volume, which is where the fixture platform looks for everything."""
        result = subprocess.run([shell, self.script[name], *parameters], cwd=self.volume, capture_output=True, text=True, timeout=20, check=False)
        return result.returncode, result.stdout, result.stderr

    def prepare(self, shell):
        return self.run_script("jamf-policy-prepare.sh", shell)

    def verify(self, shell, expected=BUILD):
        # Jamf's first three parameters, then the policy's own parameter 4.
        return self.run_script("jamf-policy-verify.sh", shell, "/", "a-mac", "someone", expected)

    def expect(self, run, state, note="", **names):
        """`run`, given each shell in turn, exits and prints as `state` says, and says nothing on standard error."""
        said, status = state
        expected = (status, said.format(**{"bin": self.bin, **names}) + "\n", "")
        for shell in SHELLS:
            self.assertEqual(run(shell), expected, f"{shell} {note}".strip())

    # --- jamf-policy-prepare.sh

    def test_prepare_has_nothing_to_prepare_where_no_tool_can_run(self):
        self.mgmt.unlink()
        self.expect(self.prepare, PREPARE["nothing"], "with no file at the tool's path")
        self.mgmt.mkdir()
        self.expect(self.prepare, PREPARE["nothing"], "with a folder at the tool's path")
        self.mgmt.rmdir()
        shutil.copy2(self.built / "looninspect-mgmt", self.mgmt)
        self.mgmt.chmod(0o644)
        self.expect(self.prepare, PREPARE["nothing"], "with a tool nobody may run")

    def test_prepare_says_ready_when_nothing_is_open(self):
        self.expect(self.prepare, PREPARE["ready"])

    def test_prepare_defers_with_the_tools_own_words_while_a_session_is_open(self):
        (self.volume / "processes").write_text("/Applications/LoonInspect.app/Contents/MacOS/LoonInspect\n")
        self.expect(self.prepare, PREPARE["open"])

    def test_prepare_defers_while_maintenance_is_held(self):
        self.gate.mkdir()
        self.expect(self.prepare, PREPARE["maintenance"])

    def test_prepare_releases_a_reservation_an_installation_left_and_says_so(self):
        released = (
            "looninspect-mgmt: Released the maintenance reservation of an installation that did not finish. "
            "Check /var/log/install.log for that one."
        )
        self.assertIn(f"`{released}`", GUIDE.read_text())
        for shell in SHELLS:
            self.gate.mkdir()
            os.utime(self.gate, (time.time() - 31 * 60,) * 2)
            self.assertEqual(self.prepare(shell), (0, f"{released}\nready\n", ""), shell)
            self.assertFalse(self.gate.exists())

    def test_prepare_passes_on_a_refusal_that_is_not_a_deferral(self):
        (self.volume / "unsupported").touch()
        self.expect(self.prepare, PREPARE["unsupported"])

    # --- jamf-policy-verify.sh

    def test_verify_passes_when_the_receipt_the_app_and_the_policy_agree(self):
        self.expect(self.verify, VERIFY["agree"], expected=BUILD)

    def test_verify_fails_when_the_policy_installs_another_build(self):
        # After a failed install the earlier build is intact: both tools agree with each other, and not with the policy.
        self.expect(lambda shell: self.verify(shell, OTHER), VERIFY["disagree"], expected=OTHER, receipt=BUILD, app=BUILD)

    def test_verify_refuses_without_the_build_the_policy_installs(self):
        refused = VERIFY["no parameter"]
        self.expect(lambda shell: self.verify(shell, ""), refused, "with an empty parameter 4")
        self.expect(lambda shell: self.run_script("jamf-policy-verify.sh", shell, "/", "a-mac", "someone"), refused, "with three parameters")
        self.expect(lambda shell: self.run_script("jamf-policy-verify.sh", shell), refused, "with no parameter")

    def test_verify_fails_where_either_tool_is_missing(self):
        for tool in (self.mgmt, self.ctl):
            tool.rename(self.root / "aside")
            self.expect(self.verify, VERIFY["no tool"], f"with no {tool.name}", tool=tool.name)
            tool.mkdir()
            self.expect(self.verify, VERIFY["no tool"], f"with a folder at the path of {tool.name}", tool=tool.name)
            tool.rmdir()
            (self.root / "aside").rename(tool)
            tool.chmod(0o644)
            self.expect(self.verify, VERIFY["no tool"], f"with a {tool.name} nobody may run", tool=tool.name)
            tool.chmod(0o755)

    def test_verify_passes_on_the_management_tools_refusal(self):
        # The app was replaced with another build after the package installed it, as a self-update would have.
        self.bundle(self.app, OTHER)
        self.expect(lambda shell: self.verify(shell, OTHER), VERIFY["app differs"])

    def test_verify_fails_when_looninspectctl_cannot_read_the_build(self):
        # The management tool reads the build alone. looninspectctl also wants the app's own identifier.
        self.bundle(self.app, BUILD, identifier=None)
        self.expect(self.verify, VERIFY["unreadable"])

    def test_verify_fails_when_the_two_tools_disagree(self):
        # On a Mac the management tool refuses first, since both read one bundle. Here looninspectctl is shown another.
        elsewhere = self.root / "seen/Other.app"
        self.bundle(elsewhere, OTHER)
        self.seen.unlink()
        self.seen.symlink_to(elsewhere)
        for expected in (BUILD, OTHER):
            self.expect(lambda shell, expected=expected: self.verify(shell, expected), VERIFY["disagree"],
                        f"with parameter 4 {expected}", expected=expected, receipt=BUILD, app=OTHER)

    # --- the document

    def test_the_guide_quotes_what_these_runs_see(self):
        guide = " ".join(GUIDE.read_text().split())
        for name in SCRIPTS:
            self.assertIn(f"](../macos/mgmt/{name})", guide, f"docs/macos-jamf-deployment.md no longer links {name}")
        # A table row ends with what the script prints and its exit status. The earlier build left in place
        # is the one row the guide shows with a parameter 4 of its own.
        shown = [(state, SHOWN) for state in (*PREPARE.values(), *VERIFY.values()) if state is not VERIFY["disagree"]]
        shown.append((VERIFY["disagree"], {**SHOWN, "expected": OTHER}))
        for (said, status), names in shown:
            row = f"| `{said.format(**names)}` | {status} |"
            self.assertIn(row, guide, "docs/macos-jamf-deployment.md no longer shows a line and exit status these runs see")


if __name__ == "__main__":
    unittest.main()
