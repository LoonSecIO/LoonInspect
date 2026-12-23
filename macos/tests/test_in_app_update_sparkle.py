"""In-app update with the Sparkle.framework a build embeds (#1087), headless: what an idle app sends the
feed's host, which checks are refused and in whose words, and what a person's check carries and ends with.

Run with python3 macos/tests/test_in_app_update_sparkle.py. It compiles the shell's own SparkleUpdater.swift,
with the files it needs, into a small app of its own, linked against the pinned Sparkle.framework:
LOONINSPECT_BUILT_APP=<a built LoonInspect.app> uses the copy that build embedded (the pull request check sets
it after its build), and without it the copy `swift package --package-path macos/shell resolve` leaves under
macos/shell/.build. With neither, the tests are skipped and say so; LOONINSPECT_REQUIRE_SPARKLE=1 makes that a
failure.

Nothing here touches this Mac's LoonInspect. The small app has a bundle identifier made up for each run, and a
home of its own (CFFIXED_USER_HOME) for its caches and HTTP storage. Its preferences domain is the one exception:
macOS keeps it with this account's preferences whatever the home, and it is deleted when the tests end. The feed is
a loopback server that records each request. Sparkle's standard windows are replaced inside the small app by stubs
that record their calls, and LoonInspect's own sheets go to a recorder, so no window opens.
"""

import base64
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MACOS = Path(__file__).resolve().parents[1]
SOURCES = MACOS / "shell/Sources/LoonInspect"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from shell_build import language_mode  # noqa: E402  the mode the app is built in
from test_update_feed_stamp import SEALED  # noqa: E402  what build-app.sh stamps into every build

REQUIRED = os.environ.get("LOONINSPECT_REQUIRE_SPARKLE") == "1"
BUILT_APP = os.environ.get("LOONINSPECT_BUILT_APP", "")
VERSION, BUILD = "9.8.7", "90807.1.1"
# The order the harness goes through, each phase announced to the feed and written to shell.log first.
PHASES = ["start", "idle", "sparkles-own-request", "background", "information", "reset", "person", "after", "end"]
REFUSED = "only a person's request, LoonInspect › Check for Updates…, reads the feed. Nothing was sent."
# What a request from URLSession carries on its own. Anything else would be an identifier of the app's.
URLSESSION_HEADERS = {"host", "user-agent", "accept", "accept-language", "accept-encoding", "connection", "priority"}

HARNESS = r"""
import AppKit
import ObjectiveC
import Sparkle

/// The phase the harness is in, for each thing recorded.
@MainActor var phase = "start"
/// What reached Sparkle's standard windows. In the app they are Sparkle's; here none of them opens.
@MainActor var standard: [[String]] = []

/// LoonInspect's window, as its updater reaches it: each sheet, an Install and the end of an attempt, in order.
@MainActor
final class Window: InAppUpdateUI {
    var said: [[String: String]] = []
    func showUpdateSheet(_ sheet: InAppUpdate.Sheet, answered: @escaping () -> Void) {
        said.append(["phase": phase, "sheet": sheet.title, "message": sheet.message, "failure": "\(sheet.failure)"])
        answered()
    }
    func personAnsweredInstall(_ asked: InAppUpdate.Build) { said.append(["phase": phase, "install": asked.description]) }
    func updateAttemptEnded() { said.append(["phase": phase, "ended": "yes"]) }
}

typealias Acknowledgement = @convention(block) () -> Void

func stub(_ selector: String, _ block: Any) {
    guard let method = class_getInstanceMethod(SPUStandardUserDriver.self, NSSelectorFromString(selector)) else {
        fatalError("SPUStandardUserDriver has no \(selector): the pinned Sparkle renamed it, and this harness stubs it by name")
    }
    method_setImplementation(method, imp_implementationWithBlock(block))
}

@main
struct Harness {
    @MainActor
    static func main() {
        let logURL = URL(fileURLWithPath: CommandLine.arguments[1])
        let feed = CommandLine.arguments[2]
        let log = ShellLog(url: logURL)
        let check: @convention(block) (AnyObject, Acknowledgement) -> Void = { _, _ in standard.append([phase, "checking"]) }
        stub("showUserInitiatedUpdateCheckWithCancellation:", check)
        let dismiss: @convention(block) (AnyObject) -> Void = { _ in standard.append([phase, "dismiss"]) }
        stub("dismissUpdateInstallation", dismiss)
        let error: @convention(block) (AnyObject, NSError, Acknowledgement) -> Void = { _, error, answer in
            standard.append([phase, "Sparkle's own error alert: \(error.localizedDescription)"])
            answer()
        }
        stub("showUpdaterError:acknowledgement:", error)
        let notFound: @convention(block) (AnyObject, NSError, Acknowledgement) -> Void = { _, _, answer in
            standard.append([phase, "Sparkle's own no-update alert"])
            answer()
        }
        stub("showUpdateNotFoundWithError:acknowledgement:", notFound)
        let found: @convention(block) (AnyObject, SUAppcastItem, SPUUserUpdateState, @convention(block) (SPUUserUpdateChoice) -> Void) -> Void = { _, item, _, reply in
            standard.append([phase, "Sparkle's update found window: \(item.displayVersionString)"])
            reply(.dismiss)
        }
        stub("showUpdateFoundWithAppcastItem:state:reply:", found)

        // What any process of this user could have written into the app's preferences: Sparkle's schedule on and
        // overdue, automatic downloads, the system profile, and another feed. Check for Updates Daily is off.
        let planted: [String: Any] = [
            "SUEnableAutomaticChecks": true, "SUAutomaticallyUpdate": true, "SUSendProfileInfo": true,
            "SUHasLaunchedBefore": true, "SULastCheckTime": Date(timeIntervalSince1970: 0), "SUScheduledCheckInterval": 3600,
            "SUFeedURL": feed + "/planted.xml", Supervisor.updateCheckKey: false,
        ]
        planted.forEach { UserDefaults.standard.set($0.value, forKey: $0.key) }
        UserDefaults.standard.synchronize()

        // The app's own environment, with UPDATE_CHECK=false: the backend's daily check off.
        var environment = ProcessInfo.processInfo.environment
        environment["UPDATE_CHECK"] = "false"
        environment.removeValue(forKey: "UPDATE_FEED_URL")
        let window = Window()
        let updater = SparkleUpdater(log: log, environment: environment, managed: { false })

        func pump(_ seconds: TimeInterval) { RunLoop.main.run(until: Date().addingTimeInterval(seconds)) }
        func enter(_ name: String) {
            phase = name
            log.info("harness: phase \(name)")
            _ = try? Data(contentsOf: URL(string: feed + "/__phase/" + name)!)
        }
        func requestsOver() -> Int {
            ((try? String(contentsOf: logURL, encoding: .utf8)) ?? "").components(separatedBy: "in-app update: this request is over").count - 1
        }
        /// Until the request in progress is over, as SparkleUpdater says in shell.log, and a moment more.
        func untilOver(_ before: Int) {
            let end = Date().addingTimeInterval(30)
            while requestsOver() == before && Date() < end { pump(0.1) }
            pump(0.5)
        }

        enter("start")
        updater.start(ui: window)
        // SparkleUpdater keeps its SPUUpdater to itself; the harness reads it the way a debugger would.
        guard let sparkle = Mirror(reflecting: updater).children.first(where: { $0.label == "updater" })?.value as? SPUUpdater else {
            print(#"{"started": false}"#)
            exit(0)
        }
        let settings = [
            "automaticallyChecksForUpdates": sparkle.automaticallyChecksForUpdates,
            "automaticallyDownloadsUpdates": sparkle.automaticallyDownloadsUpdates,
            "sendsSystemProfile": sparkle.sendsSystemProfile,
        ]
        enter("idle")
        pump(3)
        // Sparkle's own entry for a person's kind of check, which nothing in the app calls, as the first check since the
        // app started: Check for Updates… did not start it.
        enter("sparkles-own-request")
        var before = requestsOver()
        sparkle.checkForUpdates()
        untilOver(before)
        enter("background")
        before = requestsOver()
        sparkle.checkForUpdatesInBackground()
        untilOver(before)
        enter("information")
        before = requestsOver()
        sparkle.checkForUpdateInformation()
        untilOver(before)
        enter("reset")
        sparkle.resetUpdateCycle()
        pump(3)
        // LoonInspect › Check for Updates…, as AppDelegate calls it.
        enter("person")
        before = requestsOver()
        updater.checkForUpdates()
        untilOver(before)
        enter("after")
        before = requestsOver()
        sparkle.checkForUpdates()
        untilOver(before)
        enter("end")
        pump(1)
        let report: [String: Any] = ["started": true, "settings": settings, "window": window.said, "standard": standard]
        print(String(decoding: try! JSONSerialization.data(withJSONObject: report, options: .sortedKeys), as: UTF8.self))
        exit(0)
    }
}
"""

APPCAST = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle">
<channel><title>LoonInspect</title>
<item><title>9.9.9</title><sparkle:version>90909.1.1</sparkle:version><sparkle:shortVersionString>9.9.9</sparkle:shortVersionString>
<enclosure url="{feed}/LoonInspect-9.9.9.zip" length="1" type="application/octet-stream" sparkle:edSignature="AAAA"/></item>
</channel></rss>
"""


def pinned_sparkle():
    """The Sparkle release macos/shell/Package.resolved pins."""
    pins = json.loads((MACOS / "shell/Package.resolved").read_text())["pins"]
    return next(pin["state"]["version"] for pin in pins if pin["identity"] == "sparkle")


def sparkle_framework():
    """The pinned Sparkle.framework to build against, or why there is none."""
    if BUILT_APP:
        app = Path(BUILT_APP) if Path(BUILT_APP).is_absolute() else MACOS.parent / BUILT_APP
        framework = app / "Contents/Frameworks/Sparkle.framework"
        return (framework, None) if framework.is_dir() else (None, f"LOONINSPECT_BUILT_APP names {app}, which has no {framework.name}")
    found = sorted((MACOS / "shell/.build/artifacts").glob("*/Sparkle/Sparkle.xcframework/macos-*/Sparkle.framework"))
    if found:
        return found[0], None
    return None, ("no Sparkle.framework: set LOONINSPECT_BUILT_APP to a built LoonInspect.app, or run "
                  "`swift package --package-path macos/shell resolve` first")


def skip_or_fail(problem):
    if REQUIRED:
        raise AssertionError(problem + " (LOONINSPECT_REQUIRE_SPARKLE=1, so this is a failure and not a skip)")
    raise unittest.SkipTest(problem)


class Feed(BaseHTTPRequestHandler):
    """The feed's host: what reaches it, in which phase, and an unsigned feed for whoever reads it."""

    def do_GET(self):
        server = self.server
        if self.path.startswith("/__phase/"):
            server.phase = self.path[len("/__phase/"):]
            self.send_response(204)
            self.end_headers()
            return
        server.requests.append({"phase": server.phase, "path": self.path, "headers": [[k, v] for k, v in self.headers.items()]})
        if self.path == "/appcast.xml":
            body = APPCAST.format(feed=server.base).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/rss+xml")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def log_message(self, *_args):
        pass


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"), "requires macOS and swiftc")
class SparkleUpdaterTests(unittest.TestCase):
    """One run of the harness, read by each test below."""

    @classmethod
    def setUpClass(cls):
        cls.framework, problem = sparkle_framework()
        if problem:
            skip_or_fail(problem)
        cls.sparkle = plistlib.loads((cls.framework / "Resources/Info.plist").read_bytes())["CFBundleShortVersionString"]
        if cls.sparkle != pinned_sparkle():
            raise AssertionError(f"{cls.framework} is Sparkle {cls.sparkle}, and macos/shell/Package.resolved pins {pinned_sparkle()}")
        cls.temporary = tempfile.TemporaryDirectory(prefix="looninspect-sparkle-tests-")
        cls.addClassCleanup(cls.temporary.cleanup)
        root = Path(cls.temporary.name)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Feed)
        cls.server.phase, cls.server.requests = "before", []
        cls.server.base = cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)

        # The shell's own Info.plist, with what build-app.sh stamps into every build and the two keys a build that
        # updates itself carries: the feed (this loopback one) and an update key made up for this run.
        app = root / "InAppUpdateCheck.app"
        (app / "Contents/MacOS").mkdir(parents=True)
        info = plistlib.loads((MACOS / "shell/Info.plist").read_bytes())
        cls.bundle_id = f"io.loonsec.looninspect-tests.in-app-update.{uuid.uuid4().hex[:12]}"
        info.update(SEALED)
        info.update({
            "CFBundleIdentifier": cls.bundle_id, "CFBundleExecutable": "InAppUpdateCheck",
            "CFBundleShortVersionString": VERSION, "CFBundleVersion": BUILD,
            "SUFeedURL": cls.base + "/appcast.xml", "SUPublicEDKey": base64.b64encode(os.urandom(32)).decode(),
        })
        (app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
        harness = root / "harness.swift"
        harness.write_text(HARNESS)
        frameworks = str(cls.framework.parent)
        compiled = subprocess.run(
            ["xcrun", "swiftc", "-swift-version", language_mode(), "-parse-as-library", "-module-cache-path", str(root / "module-cache"),
             "-F", frameworks, "-framework", "Sparkle", "-Xlinker", "-rpath", "-Xlinker", frameworks,
             *[str(SOURCES / name) for name in ["Tools.swift", "Supervisor.swift", "MCPCommand.swift", "InAppUpdating.swift",
                                                "ManagedSettings.swift", "SparkleUpdater.swift"]],
             str(harness), "-o", str(app / "Contents/MacOS/InAppUpdateCheck")],
            capture_output=True, text=True, timeout=300, check=False)
        if compiled.returncode:
            raise RuntimeError(f"the Sparkle harness did not compile:\n{compiled.stderr}")

        home = root / "home"
        (home / "Library/Preferences").mkdir(parents=True)
        (root / "tmp").mkdir()
        cls.log = root / "shell.log"
        env = {key: value for key, value in os.environ.items() if not key.startswith(("UPDATE_", "LOONINSPECT_"))}
        env.update({"HOME": str(home), "CFFIXED_USER_HOME": str(home), "TMPDIR": str(root / "tmp")})
        cls.addClassCleanup(cls.forget_preferences)
        ran = subprocess.run([str(app / "Contents/MacOS/InAppUpdateCheck"), str(cls.log), cls.base],
                             env=env, capture_output=True, text=True, timeout=240, check=False)
        cls.stderr = ran.stderr
        if ran.returncode or not ran.stdout.strip():
            raise RuntimeError(f"the Sparkle harness exited {ran.returncode}:\n{ran.stdout}\n{ran.stderr}")
        cls.report = json.loads(ran.stdout.strip().splitlines()[-1])
        cls.requests = list(cls.server.requests)
        cls.lines = cls.log.read_text().splitlines()
        exported = subprocess.run(["defaults", "export", cls.bundle_id, "-"], capture_output=True, check=False)
        cls.preferences = plistlib.loads(exported.stdout) if exported.returncode == 0 else {}

    @classmethod
    def forget_preferences(cls):
        """The small app's preferences domain, made up for this run, goes with it."""
        subprocess.run(["defaults", "delete", cls.bundle_id], capture_output=True, check=False)
        (Path.home() / f"Library/Preferences/{cls.bundle_id}.plist").unlink(missing_ok=True)
        domains = subprocess.run(["defaults", "domains"], capture_output=True, text=True, check=False).stdout
        if cls.bundle_id in domains.replace(" ", "").split(","):
            raise AssertionError(f"the preferences domain {cls.bundle_id} is still there; remove it with defaults delete {cls.bundle_id}")

    def said(self, phase):
        """shell.log's in-app update lines of one phase."""
        start = self.lines.index(next(line for line in self.lines if line.endswith(f"harness: phase {phase}")))
        lines = []
        for line in self.lines[start + 1:]:
            if " harness: phase " in line:
                break
            if "in-app update: " in line:
                lines.append(line.split("in-app update: ", 1)[1])
        return lines

    def requests_in(self, phase):
        return [request for request in self.requests if request["phase"] == phase]

    def test_the_harness_ran_the_real_updater_in_its_own_preferences(self):
        self.assertTrue(self.report["started"], "SparkleUpdater.start did not start Sparkle")
        self.assertEqual([line.rsplit("harness: phase ", 1)[1] for line in self.lines if " harness: phase " in line], PHASES)
        self.assertTrue(self.preferences, f"the small app's preferences ({self.bundle_id}) could not be read")
        ready = [line for line in self.said("start") if line.startswith("ready, Sparkle ")]
        self.assertEqual(len(ready), 1, self.said("start"))
        self.assertIn(f"ready, Sparkle {self.sparkle}. The feed is {self.base}/appcast.xml, from this build's Info.plist", ready[0])

    def test_an_idle_app_sends_the_feeds_host_nothing_with_sparkles_schedule_planted_on(self):
        # SUEnableAutomaticChecks with an overdue last check, automatic downloads and the system profile are planted
        # in the app's preferences, and a feed of their own. Nothing reaches the feed's host but the one request a
        # person makes.
        self.assertEqual([(r["phase"], r["path"]) for r in self.requests if r["phase"] != "person"], [])
        self.assertNotIn("/planted.xml", [r["path"] for r in self.requests])
        # What the preferences say once the app has run: the schedule and the profile off, the planted feed gone.
        self.assertIs(self.preferences.get("SUEnableAutomaticChecks"), False)
        self.assertIs(self.preferences.get("SUSendProfileInfo"), False)
        self.assertNotIn("SUFeedURL", self.preferences)
        for phase in ["start", "idle", "reset"]:
            with self.subTest(phase=phase):
                # Sparkle asked for nothing on its own: no check of its schedule's to refuse, and no schedule set.
                self.assertEqual([line for line in self.said(phase) if line.startswith("refused ")], [])
                self.assertEqual([line for line in self.said(phase) if "scheduled a check of its own" in line], [])

    def test_sparkles_schedule_downloads_and_profile_read_off_once_it_has_started(self):
        # The preferences said yes to all three, and Sparkle reads no for each once SparkleUpdater.start returns: the
        # schedule and the profile because start wrote no, and downloads because the stamped SUAllowsAutomaticUpdates
        # NO outranks the preferences (start writes no for it too, but Sparkle then writes nothing). That the three are
        # written before Sparkle starts is the wiring test's: Sparkle begins its cycle only on the main queue's next
        # turn, so this run cannot see the order.
        self.assertEqual(self.report["settings"], {"automaticallyChecksForUpdates": False,
                                                   "automaticallyDownloadsUpdates": False, "sendsSystemProfile": False})

    def test_each_check_no_person_asked_for_is_refused_in_the_words_of_its_kind(self):
        # Sparkle's SPUUpdateCheck kinds, as updater(_:mayPerform:) maps them, each refused before anything is sent.
        # Sparkle's own entry for a person's check is the first check after the start, and comes again after the person's.
        for phase, kind in [
            ("background", "refused a check Sparkle's own schedule wanted, which is off in this build; "),
            ("information", "refused a check for update information nobody asked for; "),
            ("sparkles-own-request", "refused a check that no Check for Updates… started; "),
            ("after", "refused a check that no Check for Updates… started; "),
        ]:
            with self.subTest(phase=phase):
                said = self.said(phase)
                self.assertEqual([line for line in said if line.startswith("refused ")], [kind + REFUSED])
                self.assertEqual(len([line for line in said if line.startswith("this request is over")]), 1, said)
                self.assertEqual(self.requests_in(phase), [])

    def test_check_for_updates_reads_the_feed_once_and_only_for_its_own_request(self):
        # personAsked is set by Check for Updates… and ends with that request: Sparkle's own entry, before
        # and after, is refused. Check for Updates Daily off and UPDATE_CHECK=false do not stop it.
        said = self.said("person")
        self.assertIn(f"a person asked (LoonInspect › Check for Updates…); reading {self.base}/appcast.xml", said)
        self.assertEqual([line for line in said if line.startswith("refused ")], [])
        self.assertEqual([(r["path"]) for r in self.requests_in("person")], ["/appcast.xml"])
        self.assertEqual(len([line for line in said if line.startswith("this request is over")]), 1, said)

    def test_a_persons_request_carries_no_identifier_of_the_apps_own(self):
        # No system profile in the query, though the preferences asked for one; Sparkle's User-Agent as the
        # README and the Help guide state it; and only the headers URLSession sends for any request.
        [request] = self.requests_in("person")
        self.assertEqual(request["path"], "/appcast.xml")
        headers = {name.lower(): value for name, value in request["headers"]}
        self.assertEqual(headers["user-agent"], f"LoonInspect/{VERSION} Sparkle/{self.sparkle}")
        self.assertLessEqual(set(headers), URLSESSION_HEADERS, request["headers"])

    def test_an_unsigned_feed_gets_the_apps_own_signature_sheet_and_no_sparkle_alert(self):
        # Sparkle 2.10.1 refuses an unsigned feed with code 1000, the code of a feed it cannot parse, and its
        # own sentence; SparkleUpdater tells the two apart by that sentence. The person reads it on
        # LoonInspect's own sheet, and none of Sparkle's alerts is shown.
        sheets = [entry for entry in self.report["window"] if entry["phase"] == "person" and "sheet" in entry]
        self.assertEqual([(s["sheet"], s["failure"]) for s in sheets], [("The update feed was refused", "true")])
        self.assertTrue(sheets[0]["message"].startswith("The update feed did not carry LoonSec's signature, so LoonInspect "
                                                        "did not read it. Nothing was downloaded."), sheets[0]["message"])
        stopped = [line for line in self.said("person") if line.startswith("Sparkle stopped while reading the feed: ")]
        self.assertEqual(len(stopped), 1, self.said("person"))
        self.assertIn("The update feed is improperly signed and could not be validated.", stopped[0])
        self.assertIn("[SUSparkleErrorDomain 1000]", stopped[0])
        self.assertEqual([call for phase, call in self.report["standard"] if "Sparkle's" in call], [])
        # Sparkle's checking window, then its dismissal: by SparkleUpdater as its sheet replaces it, and by Sparkle at the end.
        calls = [call for phase, call in self.report["standard"] if phase == "person"]
        self.assertEqual((calls[:1], set(calls[1:])), (["checking"], {"dismiss"}), calls)

    def test_the_pinned_sparkle_holds_both_sentences_this_app_tells_apart(self):
        # SparkleUpdater finds the two signature failures by Sparkle's own sentences, looked up by their
        # English text in Sparkle's table. A pin move that rewords either one would quietly show a tampered update
        # as a failure to start the installer. In another language both sides read the same table entry, or, where
        # the pinned release has none (2.10.1's German and Japanese lack the feed's sentence), the English key.
        source = (SOURCES / "SparkleUpdater.swift").read_text()
        sentences = re.findall(r'sparkleSentence\(\s*"([^"]+)"\)', source)
        self.assertEqual(len(sentences), 2, "SparkleUpdater looks up two of Sparkle's sentences")
        table = json.loads(subprocess.run(
            ["plutil", "-convert", "json", "-o", "-", str(self.framework / "Resources/Base.lproj/Sparkle.strings")],
            capture_output=True, text=True, check=True).stdout)
        for sentence in sentences:
            with self.subTest(sentence=sentence):
                self.assertEqual(table.get(sentence), sentence)


if __name__ == "__main__":
    unittest.main()
