"""The app refuses to open while the installer's maintenance gate exists (#1116).

The installer reserves the gate before it checks every session, so a launch either finds the gate or is
already visible to that check. This compiles the opening of the app's own main.swift, up to the end of
its gate check, with the gate moved into a scratch folder, and runs it with and without a gate. Each run
passes an argument, so the alert a plain launch shows is never opened. No service is started.
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

MAC = Path(__file__).resolve().parents[1]
SOURCE = MAC / "shell/Sources/LoonInspect/main.swift"
GATE = "/private/var/run/io.loonsec.looninspect.maintenance"
END = "    exit(75)\n}\n"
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
            main.write_text(head.replace(f'"{GATE}"', f'"{cls.gate}"') + 'print("started")\n')
            built = cls.root / "launch"
            compiled = subprocess.run(
                ["swiftc", "-module-cache-path", cls.root / "cache", main, "-o", built], capture_output=True, text=True
            )
            if compiled.returncode == 0:
                cls.launch = built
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


if __name__ == "__main__":
    unittest.main()
