"""What the shell's language mode could break without a compile error (#1165).

In the Swift 6 language mode a delegate method that only nearly matches its protocol builds with a warning and is
never called, and a closure the compiler takes for the main actor's ends the process when another thread runs it.
This compiles the app's own main.swift, window and listener in the mode macos/shell/Package.swift names, with the
window harness's fakes in place of the services, and asks the built program. No window opens, no service starts and
nothing of an installed LoonInspect is read. That the confirmation sheet itself shows and answers is the window
harness's check (macos/tests/window/run.py), which compiles in the same mode. The app that ships is held to the same
list of methods by its own build (macos/scripts/check-delegate-methods.sh).
"""

import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path

from shell_build import MACOS, environment, language_mode

SOURCES = MACOS / "shell/Sources/LoonInspect"
GATE = '"/private/var/run/io.loonsec.looninspect.maintenance"'
REAL = ["InventorySocket", "AppDelegate", "CrashRestarts", "WorkspacePrivacy", "InAppUpdating", "ManagedSettings", "StatusView", "MacGuideWindow",
        "ExportDestination", "ExternalLink", "PageFindController", "PageFindBridge", "WindowNavigationController"]
CHECK = MACOS / "scripts/check-delegate-methods.sh"
# What WebKit, AppKit and Sparkle ask each class for by name: the list the app's build is held to.
METHODS = [line.split() for line in (MACOS / "shell/delegate-methods.txt").read_text().splitlines() if line and line[0] != "#"]
CALLBACKS = [method for owner, method in METHODS if owner == "AppDelegate"]
STAND_INS = """
import AppKit

extension Supervisor {
    convenience init() {
        self.init(port: 1, directory: FileManager.default.temporaryDirectory)
        onStop = { print("services stopped"); fflush(stdout) }
        guard CommandLine.arguments.contains("--lose-a-service") else { return }
        DispatchQueue.global().asyncAfter(deadline: .now() + 0.5) { self.onUnexpectedExit?("postgres exited unexpectedly") }
    }
}
@MainActor func SparkleUpdater(log: ShellLog) -> FakeInAppUpdater { FakeInAppUpdater() }
enum MCPCommand {
    static func handleIfRequested() {
        guard CommandLine.arguments.dropFirst().first == "answers" else { return }
        for name in CommandLine.arguments.dropFirst(2) where !AppDelegate.instancesRespond(to: NSSelectorFromString(name)) { print(name) }
        exit(0)
    }
}
"""


def listener(process):
    return f"/private/tmp/io.loonsec.looninspect.inventory-v1.{process.pid}"


@unittest.skipUnless(sys.platform == "darwin", "requires macOS")
class ShellLanguageMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="looninspect-language-mode-")
        cls.addClassCleanup(scratch.cleanup)
        root = Path(scratch.name)
        main = (SOURCES / "main.swift").read_text()
        assert main.count(GATE) == 1, "main.swift no longer names the maintenance gate the way this test replaces it"
        (root / "main.swift").write_text(main.replace(GATE, f'"{root}/no-maintenance"'))
        (root / "StandIns.swift").write_text(STAND_INS)
        # Not the app's process name, which looninspectctl and the management tool look for.
        cls.shell = root / f"TLIMode{os.getpid()}"
        built = subprocess.run(
            # For this Mac, as the other tests are: built for macOS 26, the oldest the app runs on, it would not start
            # on the macos-15 runner.
            ["xcrun", "swiftc", "-swift-version", language_mode(),
             "-module-cache-path", root / "cache", root / "main.swift", root / "StandIns.swift",
             MACOS / "tests/window/Fakes.swift", *[SOURCES / f"{name}.swift" for name in REAL], "-o", cls.shell],
            env=environment(), capture_output=True, text=True, timeout=300)
        if built.returncode:
            raise RuntimeError(f"the shell did not compile in the Swift {language_mode()} language mode:\n{built.stderr}")
        cls.said = built.stderr
        # Which SDK decides whether a method matches its protocol, so a log says which one was asked.
        for asked in (["swiftc", "--version"], ["--show-sdk-path"]):
            answer = subprocess.run(["xcrun", *asked], env=environment(), capture_output=True, text=True, timeout=60)
            print("compiled with", answer.stdout.splitlines()[0], file=sys.stderr)

    @contextmanager
    def headless(self, *arguments):
        with subprocess.Popen([self.shell, "--headless", *arguments], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
            # A program that never comes up is ended, so that the read below returns and says so.
            too_long = threading.Timer(30, process.kill)
            too_long.start()
            try:
                line = process.stdout.readline()
                if "LoonInspect is up at" not in line:
                    process.kill()
                    self.fail(f"the shell did not come up: it said {line!r}, ended with {process.wait()} and\n{process.stderr.read()}")
                yield process
            finally:
                too_long.cancel()
                process.kill()
                # What a run that crashed leaves behind; one that quit has removed it.
                Path(listener(process)).unlink(missing_ok=True)

    def assert_stopped(self, process, status):
        output, errors = process.communicate(timeout=15)
        self.assertEqual((process.returncode, output), (status, "services stopped\n"), errors)

    def not_answered(self, *methods):
        asked = subprocess.run([self.shell, "answers", *methods], capture_output=True, text=True, timeout=30)
        self.assertEqual(asked.returncode, 0, asked.stderr)
        return asked.stdout.split()

    def test_webkit_and_appkit_find_every_method_they_ask_the_delegate_for(self):
        self.assertIn("webView:runJavaScriptConfirmPanelWithMessage:initiatedByFrame:completionHandler:", CALLBACKS)
        self.assertEqual(self.not_answered(*CALLBACKS), [], "WebKit or AppKit would never call these")
        # The program does name a method the delegate has not got, so an empty answer above means something.
        self.assertEqual(self.not_answered("webView:noSuchMethod:"), ["webView:noSuchMethod:"])

    def test_the_builds_own_check_reads_the_same_from_the_program(self):
        # This program has every class but the two that need Sparkle and the supervisor's own, for which a fake stands
        # in, so the check names their methods and no other.
        checked = subprocess.run([CHECK, self.shell], env=environment(), capture_output=True, text=True, timeout=60)
        self.assertEqual(checked.returncode, 1, checked.stderr)
        for owner, method in METHODS:
            self.assertIs(f" {owner}.{method}" in checked.stderr, owner in ("NoRedirects", "SparkleUpdater", "UserDriver"), f"{owner} {method}")

    def test_no_method_only_nearly_matches_its_protocol(self):
        # In any of the files, and for a method not listed above: the compiler says so and builds it anyway.
        self.assertNotIn("nearly matches", self.said)

    def test_headless_stops_its_services_on_each_signal(self):
        for name in ("SIGTERM", "SIGINT", "SIGHUP"):
            with self.subTest(name), self.headless() as process:
                process.send_signal(getattr(signal, name))
                self.assert_stopped(process, 0)

    def test_headless_stops_its_services_when_one_is_lost(self):
        with self.headless("--lose-a-service") as process:
            self.assert_stopped(process, 1)

    def test_the_listener_answers_from_its_own_queue(self):
        with self.headless() as process:
            path = listener(process)
            for _ in range(2):
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                    client.settimeout(5)
                    client.connect(path)
                    self.assertEqual(client.recv(8), b"\x00")
            process.send_signal(signal.SIGTERM)
            self.assert_stopped(process, 0)
            self.assertFalse(os.path.lexists(path), "the listener's socket outlived the app")


if __name__ == "__main__":
    unittest.main()
