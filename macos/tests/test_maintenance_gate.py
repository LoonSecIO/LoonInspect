"""The app refuses to open while the installer's maintenance gate exists, and opens past one that an
installation left behind (#1116).

The installer reserves the gate before it checks every session, so a launch either finds the gate or is
already visible to that check. This compiles the opening of the app's own main.swift, up to the end of
its gate check, with the gate moved into a scratch folder, and runs it with and without a gate. Each run
passes an argument, so the alert a plain launch shows is never opened. No service is started.
"""

import os
import plistlib
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

MAC = Path(__file__).resolve().parents[1]
SOURCE = MAC / "shell/Sources/LoonInspect/main.swift"
GATE = "/private/var/run/io.loonsec.looninspect.maintenance"
END = "    exit(75)\n}\n"
# Who has to own a gate before the app opens past it. The installer is root, and this test is not.
OWNER = "gate.st_uid == 0"
# When this Mac last woke. The test's Mac may have slept a minute ago, so it reads the time from its environment.
WOKE = 'sysctlbyname("kern.waketime", &woke, &size, nil, 0) == 0'
SENTENCE = (
    "LoonInspect is waiting for Mac maintenance to finish. Retry after installation or removal. "
    "If this persists, ask IT to check the installer log.\n"
)
# What a launch starts. None of it may come before the gate check.
STARTERS = ("MCPCommand", "Supervisor(", "InventorySocket", "NSApplication", "AppDelegate", "SparkleUpdater", "dispatchMain")


def opening():
    source = SOURCE.read_text()
    assert source.count(f'"{GATE}"') == 1 and source.count(END) == 1, (
        "The gate check at the top of the app's main.swift is no longer written the way this test cuts it out. "
        "Read the new check, then update GATE and END."
    )
    head, rest = source.split(END)
    return head + END, rest


class MaintenanceGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.root = Path(cls.scratch.name).resolve()
        cls.run_folder = cls.root / "run"
        cls.run_folder.mkdir()
        cls.gate = cls.run_folder / "io.loonsec.looninspect.maintenance"
        cls.launch = cls.refusal = None

    @classmethod
    def launcher(cls):
        """The opening, cut and compiled at first use, so the test that reads the source reports first."""
        if cls.launch is None and cls.refusal is None:
            head, _ = opening()
            main = cls.root / "main.swift"
            head = head.replace(f'"{GATE}"', f'"{cls.gate}"') + 'print("started")\n'
            assert head.count(OWNER) == 1, "the app no longer asks who owns the gate the way this test replaces it"
            assert head.count(WOKE) == 1, "the app no longer asks when the Mac woke the way this test replaces it"
            head = head.replace(WOKE, "lastWake(&woke)") + (
                'func lastWake(_ woke: inout timeval) -> Bool {\n'
                '    woke.tv_sec = Int(getenv("LAST_WAKE").map { String(cString: $0) } ?? "0")!\n    return true\n}\n'
            )
            main.write_text(head)
            built = cls.root / "launch"

            def compile_to(output):
                return subprocess.run(
                    ["swiftc", "-module-cache-path", cls.root / "cache", main, "-o", output], capture_output=True, text=True
                )

            compiled = compile_to(built)
            if compiled.returncode == 0:
                cls.launch = built
                main.write_text(head.replace(OWNER, f"gate.st_uid == {os.geteuid()}"))
                compiled = compile_to(cls.root / "launch-as-installer")
                assert compiled.returncode == 0, compiled.stderr
            else:
                cls.refusal = (
                    "The opening of the app's main.swift, up to the end of its gate check, no longer compiles alone. "
                    "Something a launch starts has moved above the check, or the check now leans on another file.\n"
                    + compiled.stderr
                )
        assert cls.refusal is None, cls.refusal
        return cls.launch

    @classmethod
    def tearDownClass(cls):
        cls.run_folder.chmod(0o755)
        cls.scratch.cleanup()

    def tearDown(self):
        self.run_folder.chmod(0o755)
        if self.gate.is_symlink() or self.gate.is_file():
            self.gate.unlink()
        elif self.gate.is_dir():
            self.gate.rmdir()

    def opened(self):
        # One argument: a launch with none shows its alert and waits for a person.
        return subprocess.run([self.launcher(), "--headless"], capture_output=True, text=True, timeout=20)

    def assert_refused(self):
        result = self.opened()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (75, "", SENTENCE))

    def test_nothing_a_launch_starts_comes_before_the_gate_check(self):
        head, rest = opening()
        for starter in STARTERS:
            self.assertNotIn(starter, head, f"{starter} now comes before the maintenance gate check")
        for starter in ("MCPCommand.handleIfRequested()", "Supervisor()", "InventorySocket.serve", "NSApplication.shared"):
            self.assertIn(starter, rest)

    def test_the_app_looks_for_the_gate_where_the_installer_reserves_it(self):
        # The app names the path once, above the end of its check. The other tests move that one path and
        # watch the check follow it.
        head, _ = opening()
        self.assertIn(f'"{GATE}"', head)
        mgmt = (MAC / "mgmt/main.swift").read_text()
        self.assertIn(f'let gate = volume + "{GATE}"', mgmt)
        self.assertIn('let volume = ""', (MAC / "mgmt/Platform.swift").read_text())
        self.assertIn("guard mkdir(gate, 0o755) == 0", mgmt)

    def test_a_launch_with_no_gate_goes_on(self):
        result = self.opened()
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "started\n", ""))

    def test_a_launch_under_the_installers_gate_exits_75_before_anything_starts(self):
        # mkdir, as begin() in the management tool reserves it.
        self.gate.mkdir(mode=0o755)
        self.assert_refused()
        self.gate.rmdir()
        self.assertEqual(self.opened().stdout, "started\n")

    def test_anything_at_the_gate_path_holds_a_launch(self):
        for name, plant in (
            ("a file", lambda: self.gate.write_text("")),
            ("a link to nothing", lambda: self.gate.symlink_to(self.run_folder / "nothing")),
        ):
            with self.subTest(name):
                plant()
                self.assert_refused()
                self.gate.unlink()

    @unittest.skipIf(os.geteuid() == 0, "root reads the folder this case closes")
    def test_a_gate_that_cannot_be_looked_for_holds_a_launch(self):
        # Only "no such file" lets a launch through. Any other answer is treated as a gate.
        self.run_folder.chmod(0o000)
        self.assert_refused()

    # --- a gate an installation left behind ------------------------------------------------------

    def opened_by(self, program):
        return subprocess.run([program, "--headless"], capture_output=True, text=True, timeout=20)

    def assert_answer(self, program, opens):
        result = self.opened_by(program)
        expected = (0, "started\n", "") if opens else (75, "", SENTENCE)
        self.assertEqual((result.returncode, result.stdout, result.stderr), expected)

    def age(self, minutes):
        then = time.time() - minutes * 60
        os.utime(self.gate, (then, then))

    def test_a_gate_older_than_any_installation_no_longer_holds_a_launch(self):
        self.launcher()
        owned = self.root / "launch-as-installer"
        self.gate.mkdir(mode=0o755)
        # A gate dated in the future says nothing about its age, so it holds.
        for minutes, opens in ((0, False), (29, False), (31, True), (24 * 60, True), (-60, False)):
            with self.subTest(minutes=minutes):
                self.age(minutes)
                self.assert_answer(owned, opens)

    def test_the_half_hour_is_counted_while_the_mac_is_awake(self):
        self.launcher()
        self.gate.mkdir(mode=0o755)
        self.age(10 * 60)
        for minutes, code in ((1, 75), (31, 0)):
            env = {**os.environ, "LAST_WAKE": str(int(time.time()) - minutes * 60)}
            result = subprocess.run([self.root / "launch-as-installer", "--headless"], env=env, capture_output=True, timeout=20)
            self.assertEqual(result.returncode, code, f"awake for {minutes} minutes")

    def test_shell_log_says_so_in_the_words_the_guide_quotes(self):
        _, rest = opening()
        said = "opened past a maintenance reservation"
        self.assertIn(f'supervisor.log.info("{said} ', rest)
        self.assertIn(f"*{said}*", (MAC.parent / "docs/troubleshooting.md").read_text())

    def test_only_the_installers_own_folder_is_ever_opened_past(self):
        self.launcher()
        owned = self.root / "launch-as-installer"
        self.gate.mkdir(mode=0o755)
        self.age(31)
        if os.geteuid() != 0:
            self.assert_answer(self.launcher(), False)  # not root's
        self.gate.chmod(0o777)
        self.assert_answer(owned, False)
        self.gate.rmdir()
        self.gate.write_text("")
        self.age(31)
        self.assert_answer(owned, False)

    def test_an_app_that_is_not_as_it_was_signed_does_not_open_past_it(self):
        self.launcher()
        app = self.root / "Signed.app"
        (app / "Contents/MacOS").mkdir(parents=True)
        (app / "Contents/Resources").mkdir()
        program, resource = app / "Contents/MacOS/Signed", app / "Contents/Resources/server"
        shutil.copy2(self.root / "launch-as-installer", program)
        resource.write_text("as signed")
        (app / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": "test.gate", "CFBundleExecutable": "Signed"}))
        subprocess.run(["codesign", "--force", "--sign", "-", app], check=True, capture_output=True)
        self.gate.mkdir(mode=0o755)
        self.age(31)
        self.assert_answer(program, True)
        # What an installation that stopped half way leaves: this program, and a file of another build.
        resource.write_text("of another build")
        self.assert_answer(program, False)

    def test_the_app_and_the_management_tool_agree_on_how_old_that_is(self):
        head, _ = opening()
        self.assertIn("age >= 30 * 60", head)
        self.assertIn("let strandedAfter: TimeInterval = 30 * 60\n", (MAC / "mgmt/main.swift").read_text())


if __name__ == "__main__":
    unittest.main()
