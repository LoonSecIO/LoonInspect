"""Where the shell wires in-app update (#1087), read from its sources. The window harness
(macos/tests/window/run.py) shows these on a Mac with a window session, and no workflow runs it, so this file
holds them in CI: the updater starts before the menu, the window and the services; Check for Updates… depends on
nothing the server or the daily check does; every sheet of in-app update is a sheet on the window, which a quit
answers; who asked is set and reset in one place each; and the line a launch after an update writes.
test_in_app_update_sparkle.py shows the same with the real Sparkle, where that can be shown without a window.

Run with python3 macos/tests/test_in_app_update_wiring.py. It reads files, and compiles InAppUpdating.swift with
swiftc for the line a launch after an update writes; without swiftc that part is skipped.
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from shell_build import environment, language_mode

MACOS = Path(__file__).resolve().parents[1]
SOURCES = MACOS / "shell/Sources/LoonInspect"
# What the local server and the backend's daily check are, in AppDelegate's and SparkleUpdater's words.
SERVER_AND_DAILY_CHECK = ["port", "serviceFailed", "restarting", "webView", "supervisor", "checksForUpdatesDaily",
                          "updateCheckSetByEnvironment", "UPDATE_CHECK", "CheckForUpdatesDaily", "updateCheckKey"]


def code(name):
    """A shell source without its comment lines."""
    return "\n".join(line for line in (SOURCES / name).read_text().splitlines() if not line.strip().startswith("//"))


def body(source, head):
    """The body of the one function that `head` opens, to its closing brace at four spaces."""
    if source.count(head) != 1:
        raise AssertionError(f"expected one {head!r} in the source, found {source.count(head)}; update this test with the code it reads")
    return source.split(head)[1].split("\n    }\n")[0]


def mentions(text, names):
    return [name for name in names if re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", text)]


class InAppUpdateWiringTests(unittest.TestCase):
    def setUp(self):
        self.app = code("AppDelegate.swift")
        self.sparkle = code("SparkleUpdater.swift")

    def test_the_updater_starts_before_the_menu_the_window_and_the_services(self):
        # A release whose server will not start can still be replaced, because the updater and its menu
        # item exist before the services are asked to start, and nothing about them waits on that start.
        launch = body(self.app, "func applicationDidFinishLaunching(")
        self.assertIn("updater.start(ui: self)", launch)
        start = launch.index("updater.start(ui: self)")
        for later in ["buildMenu()", "buildWindow()", "supervisor.start()"]:
            with self.subTest(later=later):
                self.assertLess(start, launch.index(later))
        self.assertEqual(self.app.count("updater.start(ui:"), 1, "the updater is started once, at launch")
        # The services start on another queue, after the menu and the window, and report back with started(port:).
        self.assertLess(launch.index("buildWindow()"), launch.index("DispatchQueue.global(qos: .userInitiated).async {"))

    def test_check_for_updates_asks_nothing_of_the_server_or_the_daily_check(self):
        # The item is there, enabled and working with Check for Updates Daily off, with UPDATE_CHECK=false,
        # while the server starts and after the local service failed. None of them is named by its rule, by its
        # action's own body, by the menu line that holds it or by the updater it asks. The action stops only for a
        # quit, a configuration profile that manages updates, an updater that never started and a busy updater, and
        # what it learns of the profile comes from the profile alone. The item is dimmed only while the updater is
        # busy or the app is quitting.
        rule = re.search(r"case #selector\(checkForUpdates\): return (.+)", self.app)
        self.assertIsNotNone(rule, "validateMenuItem has a rule for Check for Updates…")
        self.assertEqual(rule.group(1).strip(), "!quitting && (updatesManaged || !updaterStarted || updater.canCheck)",
                         "the item's rule changed: check that it still reads nothing of the server or the daily check, "
                         "then update this test")
        menu = next(line for line in body(self.app, "private func buildMenu() {").splitlines() if "Check for Updates…" in line)
        action = body(self.app, "@objc private func checkForUpdates() {")
        for name, text in [("the item's rule", rule.group(1)), ("the item's action", action), ("the menu", menu),
                           ("SparkleUpdater", self.sparkle)]:
            with self.subTest(read_by=name):
                self.assertEqual(mentions(text, SERVER_AND_DAILY_CHECK), [])
        statements = [line.strip() for line in action.splitlines() if line.strip()]
        self.assertEqual([line for line in statements if line.startswith(("guard ", "if ", "return"))], [
            "guard !quitting else { return }",
            "if manageUpdates() { return showUpdateSheet(whoUpdatesSheet, answered: {}) }",
            "if !updaterStarted { return showUpdateSheet(noLongerSheet, answered: {}) }",
            "guard updater.canCheck else { return }",
        ])
        self.assertEqual(statements[-1], "updater.checkForUpdates()")
        # manageUpdates() answers with updatesManaged, which only a configuration profile sets; updaterStarted is set
        # once, at launch.
        manage = body(self.app, "private func manageUpdates(atQuit: Bool = false) -> Bool {")
        self.assertIn("let managed = supervisor.managedSettings()", manage)
        self.assertEqual(re.findall(r"return [^}\n]+", manage), ["return updatesManaged", "return updatesManaged"])
        self.assertEqual(re.findall(r"(?<!var )(?<![A-Za-z0-9_.])updatesManaged = (.+)", self.app), ["managed.updatesManaged"] * 2)
        self.assertEqual(re.findall(r"(?<!var )(?<![A-Za-z0-9_.])updaterStarted = (.+)", self.app), ["true"])
        self.assertIn("var canCheck: Bool { updater?.canCheckForUpdates == true }", self.sparkle)
        self.assertIn("guard let updater, let feed, updater.canCheckForUpdates else { return }",
                      body(self.sparkle, "func checkForUpdates() {"))

    def test_every_sheet_of_in_app_update_is_on_the_window_and_none_is_app_modal(self):
        # Failures, nothing to install and the rest are LoonInspect's own sheets on its window. An app-modal
        # alert would hold a quit until it was answered.
        show = body(self.app, "func showUpdateSheet(_ sheet: InAppUpdate.Sheet, answered: @escaping () -> Void) {")
        self.assertIn("alert.beginSheetModal(for: window)", show)
        self.assertLess(show.index("updateSheets.append(alert)"), show.index("alert.beginSheetModal(for: window)"))
        for name in ["AppDelegate.swift", "SparkleUpdater.swift", "InAppUpdating.swift"]:
            with self.subTest(source=name):
                self.assertNotIn("runModal(", code(name))
        # Each of SparkleUpdater's sheets reaches the window through this one method.
        self.assertIn("ui.showUpdateSheet(sheet, answered: answered)", body(self.sparkle, "fileprivate func show("))

    def test_a_quit_answers_an_update_sheet_instead_of_waiting_for_it(self):
        # A quit with one of the sheets up ends it, which answers Sparkle, and goes on to stop the services;
        # a sheet that comes during the quit is answered at once and never shown.
        quit = body(self.app, "func applicationShouldTerminate(")
        self.assertIn("updateSheets.forEach { window.endSheet($0.window) }", quit)
        ends = quit.index("updateSheets.forEach { window.endSheet($0.window) }")
        self.assertLess(quit.index("quitting = true"), ends)
        self.assertLess(ends, quit.index("stopServices {"))
        show = body(self.app, "func showUpdateSheet(_ sheet: InAppUpdate.Sheet, answered: @escaping () -> Void) {")
        self.assertIn("guard !quitting else { return answered() }", show)
        self.assertLess(show.index("guard !quitting else { return answered() }"), show.index("let alert = NSAlert()"))
        self.assertIn("alert.beginSheetModal(for: window) {", show)
        ended = show.split("alert.beginSheetModal(for: window) {")[1]
        self.assertLess(ended.index("self?.updateSheets.removeAll { $0 === alert }"), ended.index("answered()"))

    def test_who_asked_is_set_by_check_for_updates_and_reset_when_its_request_ends(self):
        # The one place that says a person asked, and the one that ends it; test_in_app_update_sparkle.py
        # shows Sparkle's own requests refused before and after.
        assignments = [(number, line.strip()) for number, line in enumerate(self.sparkle.splitlines())
                       if re.match(r"\s*personAsked = ", line)]
        self.assertEqual([line for _, line in assignments], ["personAsked = true", "personAsked = false"])
        self.assertIn("private var personAsked = false", self.sparkle)
        self.assertIn("personAsked = true", body(self.sparkle, "func checkForUpdates() {"))
        self.assertIn("personAsked = false", body(
            self.sparkle, "func updater(_ updater: SPUUpdater, didFinishUpdateCycleFor updateCheck: SPUUpdateCheck, error: Error?) {"))

    def test_sparkles_three_preferences_are_written_before_it_starts(self):
        # The schedule, automatic downloads and the system profile, each written no before Sparkle starts.
        # The stamped SUAllowsAutomaticUpdates NO also keeps downloads off, so the Sparkle test cannot tell this one.
        start = body(self.sparkle, "func start(ui: InAppUpdateUI) {")
        for reset in ["updater.automaticallyChecksForUpdates = false", "updater.automaticallyDownloadsUpdates = false",
                      "updater.sendsSystemProfile = false"]:
            with self.subTest(reset=reset):
                self.assertIn(reset, start)
                self.assertLess(start.index(reset), start.index("try updater.start()"))

    def test_the_launch_after_an_update_says_which_version_it_is_before_the_services_start(self):
        # The line is written by the launch, before the services start, at info for the version asked for
        # and at error for any other; an attempt that ended with nothing installed leaves the next launch no record.
        launch = body(self.app, "func applicationDidFinishLaunching(")
        self.assertEqual(len(re.findall(r"(?<!func )reportLastUpdate\(\)", self.app)), 1, "the record is read once, at launch")
        self.assertIn("reportLastUpdate()", launch)
        self.assertLess(launch.index("reportLastUpdate()"), launch.index("supervisor.start()"))
        self.assertIn("if now.build == attempt.asked.build { supervisor.log.info(line) } else { supervisor.log.error(line) }",
                      body(self.app, "private func reportLastUpdate() {"))
        self.assertIn("func updateAttemptEnded() { InAppUpdate.removeAttempt(in: supervisor.support) }", self.app)


# The record of an attempt, as Install writes it and the launch after it reads it, for each way that launch can find it.
AFTER_AN_UPDATE = r"""
import Foundation

let support = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
let record = support.appendingPathComponent(InAppUpdate.attemptFileName)
let this = InAppUpdate.Build(version: "9.8.7", build: "90807.1.1")
let next = InAppUpdate.Build(version: "9.8.8", build: "90808.1.1")
let earlier = InAppUpdate.Build(version: "9.8.6", build: "90806.1.1")
let at = Date(timeIntervalSince1970: 1_800_000_000)
var said: [String: String] = [:]

/// What the launch after it finds, as AppDelegate.reportLastUpdate reads it, and the line it writes.
func launchAfter() -> String {
    switch InAppUpdate.takeAttempt(in: support) {
    case nil: return "no record"
    case .unreadable?: return "unreadable"
    case .attempt(let attempt)?: return InAppUpdate.afterwardsLine(attempt, now: this)
    }
}

try InAppUpdate.recordAttempt(asked: next, from: this, environment: [:], in: support, now: at)
let mode = (try FileManager.default.attributesOfItem(atPath: record.path)[.posixPermissions] as? NSNumber)?.intValue ?? 0
said["mode"] = String(mode, radix: 8)
said["not the version asked for"] = launchAfter()
said["the launch after that"] = launchAfter()
try InAppUpdate.recordAttempt(asked: this, from: earlier, environment: [:], in: support, now: at)
said["the version asked for"] = launchAfter()
try Data(#"{"at": "never", "from": {"version": "1", "build": "1"}, "asked": {"version": "2", "build": "2"}, "carried": {}}"#.utf8)
    .write(to: record)
said["a record that does not read as one"] = launchAfter()
said["left behind"] = FileManager.default.fileExists(atPath: record.path) ? "yes" : "no"
try InAppUpdate.recordAttempt(asked: next, from: this, environment: [:], in: support, now: at)
InAppUpdate.removeAttempt(in: support)
said["after an attempt that ended with nothing installed"] = launchAfter()
print(String(decoding: try JSONSerialization.data(withJSONObject: said, options: .sortedKeys), as: UTF8.self))
"""


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"), "requires macOS and swiftc")
class LaunchAfterAnUpdateTests(unittest.TestCase):
    """InAppUpdating.swift's record of an attempt and the line the launch after it writes, compiled and run."""

    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="looninspect-after-an-update-")
        cls.addClassCleanup(cls.temporary.cleanup)
        root = Path(cls.temporary.name)
        (root / "main.swift").write_text(AFTER_AN_UPDATE)
        (root / "support").mkdir()
        compiled = subprocess.run(
            ["xcrun", "swiftc", "-swift-version", language_mode(), "-module-cache-path", str(root / "module-cache"),
             *[str(SOURCES / name) for name in ["Tools.swift", "Supervisor.swift", "MCPCommand.swift", "InAppUpdating.swift",
                                                "ManagedSettings.swift"]],
             str(root / "main.swift"), "-o", str(root / "after-an-update")],
            env=environment(), capture_output=True, text=True, timeout=300, check=False)
        if compiled.returncode:
            raise RuntimeError(f"the launch-after-an-update check did not compile:\n{compiled.stderr}")
        ran = subprocess.run([str(root / "after-an-update"), str(root / "support")],
                             capture_output=True, text=True, timeout=60, check=False)
        if ran.returncode:
            raise RuntimeError(f"the launch-after-an-update check exited {ran.returncode}:\n{ran.stdout}\n{ran.stderr}")
        cls.said = json.loads(ran.stdout)

    def test_the_line_says_whether_this_is_the_version_the_update_asked_for(self):
        # As the window harness's launch after an update checks it (macos/tests/window/UpdateHarness.swift).
        at = datetime.fromtimestamp(1_800_000_000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(self.said["the version asked for"],
                         f"in-app update: this is 9.8.7 (90807.1.1), the version the update of {at} asked for, in place of "
                         "9.8.6 (90806.1.1).")
        self.assertEqual(self.said["not the version asked for"],
                         f"in-app update: the update of {at} set out to replace 9.8.7 (90807.1.1) with 9.8.8 (90808.1.1), and "
                         "this is 9.8.7 (90807.1.1). Nothing outside the app was changed. Choose LoonInspect › Check for "
                         "Updates… to ask again, or take the release's disk image by hand (docs/troubleshooting.md §51).")

    def test_the_record_is_the_users_alone_and_read_once(self):
        self.assertEqual(self.said["mode"], "600")
        self.assertEqual(self.said["the launch after that"], "no record")
        self.assertEqual((self.said["a record that does not read as one"], self.said["left behind"]), ("unreadable", "no"))
        self.assertEqual(self.said["after an attempt that ended with nothing installed"], "no record")


if __name__ == "__main__":
    unittest.main()
