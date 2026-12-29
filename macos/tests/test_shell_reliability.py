"""Check shell recovery helpers, and the environment the shell gives the backend, without
launching the app, accessing the Keychain or writing the app's preferences.

Run with python3 macos/tests/test_shell_reliability.py. Swift checks require macOS and
Xcode's compiler. They compile the real shell sources into an isolated test executable;
all files live in a temporary directory, and that executable never instantiates Supervisor.
test_supervisor_stop.py, which this file runs in a process of its own, does, in a temporary home.
"""

import contextlib
import importlib.util
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from shell_build import environment, language_mode

MACOS = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "loon_backend", MACOS / "launcher/loon_backend.py"
)
LAUNCHER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LAUNCHER)

SWIFT_HARNESS = r"""
import Foundation

signal(SIGPIPE, SIG_IGN)
switch CommandLine.arguments[1] {
case "port":
    for value in CommandLine.arguments.dropFirst(2) {
        var requests: [Int] = []
        let chosen = Supervisor.selectPort(remembered: value) { requested in
            // This has the real binder's narrowing conversion, without opening any sockets.
            _ = UInt16(requested)
            requests.append(requested)
            return requested == 0 ? 60000 : requested
        }
        print("\(chosen):\(requests.map(String.init).joined(separator: ","))")
    }
case "port-busy":
    var requests: [Int] = []
    let chosen = try Supervisor.selectPort(remembered: "49152") { requested in
        requests.append(requested)
        if requested != 0 { throw ShellFailure("The saved port is occupied") }
        return 60000
    }
    print("\(chosen):\(requests.map(String.init).joined(separator: ","))")
case "socket-directory":
    // Arguments: the run folder, and the account's temporary folder ("-" for none).
    let temporary = CommandLine.arguments[3]
    do { print(try Supervisor.socketDirectory(run: URL(fileURLWithPath: CommandLine.arguments[2]), temporary: temporary == "-" ? nil : temporary).path) }
    catch { print(error) }
case "account-temporary-folder":
    print(Supervisor.accountTemporaryFolder() ?? "none")
case "log":
    let log = ShellLog(url: URL(fileURLWithPath: CommandLine.arguments[2]))
    log.info("survived a failed log sink")
    print("survived")
case "closed-input":
    do {
        _ = try runTool("/usr/bin/true", [], stdin: String(repeating: "x", count: 1_048_576))
        fatalError("Expected the tool to close its input")
    } catch {
        print("reported closed input")
    }
case "backend-env":
    // The menu item's stored choice goes in the registration domain, which lives in this process only.
    let defaults = UserDefaults(suiteName: "io.loonsec.looninspect.shell-tests")!
    if let stored = ["on": true, "off": false][CommandLine.arguments[2]] {
        defaults.register(defaults: [Supervisor.updateCheckKey: stored])
    }
    let inherited = Dictionary(uniqueKeysWithValues: CommandLine.arguments.dropFirst(3).map {
        let parts = $0.split(separator: "=", maxSplits: 1).map(String.init); return (parts[0], parts[1])
    })
    let env = Supervisor.backendEnvironment(
        inherited: inherited, resources: URL(fileURLWithPath: "/Resources"), port: 49152,
        socketDir: URL(fileURLWithPath: "/socket"),
        secrets: Supervisor.Secrets(encryptionKey: "key", appPassword: "password", superuserPassword: ""),
        checksDaily: Supervisor.checksForUpdatesDaily(in: defaults), instanceID: "shell-generated-instance",
        shellToken: "shell-generated-token")
    print(String(decoding: try JSONSerialization.data(withJSONObject: env, options: .sortedKeys), as: UTF8.self))
case "in-app-update-off":
    // Each argument is KEY=value, an entry of a bundle's Info.plist; the last names the embedded Sparkle.
    let entries = CommandLine.arguments.dropFirst(3).map { $0.split(separator: "=", maxSplits: 1, omittingEmptySubsequences: false).map(String.init) }
    print(InAppUpdate.offLine(Dictionary(uniqueKeysWithValues: entries.map { ($0[0], $0[1]) }), sparkle: CommandLine.arguments[2]) ?? "on")
case "feed-answer":
    // Arguments: the bundle's SUFeedURL, UPDATE_FEED_URL in the app's environment, and a SUFeedURL planted in this
    // process's preferences, each "-" for none. The plant goes in the registration domain, in this process only.
    let given = CommandLine.arguments.dropFirst(2).map { $0 == "-" ? nil : $0 }
    if let planted = given[2] { UserDefaults.standard.register(defaults: [InAppUpdate.feedKey: planted]) }
    let feed = InAppUpdate.feed(info: given[0].map { [InAppUpdate.feedKey: $0] } ?? [:],
                                environment: given[1].map { [InAppUpdate.feedVariable: $0] } ?? [:])
    print(UserDefaults.standard.string(forKey: InAppUpdate.feedKey) ?? "no preference")
    print(feed?.address ?? "no feed")
    print(feed?.channels.sorted().joined(separator: ",") ?? "")
    print(feed?.from ?? "")
case "may-check":
    for (check, name) in [(InAppUpdate.Check.updates, "updates"), (.inBackground, "inBackground"), (.information, "information")] {
        for personAsked in [true, false] {
            print("\(name) \(personAsked): \(InAppUpdate.refusal(check, personAsked: personAsked) ?? "allowed")")
        }
    }
case "failure":
    // Arguments: Sparkle's code, the stage, what was said under Sparkle's sentence, stable|candidate|walk, folder|another.
    let args = Array(CommandLine.arguments.dropFirst(2))
    let asked = InAppUpdate.Build(version: "1.6.1", build: "10601.80.1")
    let stage: InAppUpdate.Stage = ["downloading": .downloading(asked), "unpacking": .unpacking(asked), "installing": .installing(asked)][args[1]] ?? .checking
    let named = ["candidate": "https://github.com/LoonSecIO/LoonInspect/releases/download/v1.6.1-rc.2/appcast.xml",
                 "walk": "http://127.0.0.1:8765/appcast.xml"][args[3]]
    let feed = InAppUpdate.feed(info: [InAppUpdate.feedKey: "https://github.com/LoonSecIO/LoonInspect/releases/latest/download/appcast.xml"],
                                environment: named.map { [InAppUpdate.feedVariable: $0] } ?? [:])
    let sheet = InAppUpdate.failure(code: Int(args[0])!, stage: stage, said: args[2], sparkleSaid: "Sparkle's own sentence.", feed: feed,
                                    this: InAppUpdate.Build(version: "1.6.0", build: "10600.72.1"),
                                    approval: args[4] == "another" ? .anotherAccount : .folder("/Applications"))
    print(sheet.title)
    print(sheet.message)
case "nothing":
    let this = InAppUpdate.Build(version: "1.6.0", build: "10600.72.1"), latest = InAppUpdate.Build(version: "1.5.9", build: "10509.70.1")
    print(InAppUpdate.nothingToInstall(reason: Int(CommandLine.arguments[2])!, latest: latest, this: this, feed: nil).message)
case "carry":
    // Arguments: a directory, the app's environment when Install was answered (KEY=value), "--", and the environment
    // of the launch after it. Prints what was carried, what the backend is then told, whether it is carried twice, and
    // what shell.log is told was left out.
    let dir = URL(fileURLWithPath: CommandLine.arguments[2])
    let rest = Array(CommandLine.arguments.dropFirst(3)), split = rest.firstIndex(of: "--")!
    func pairs(_ items: ArraySlice<String>) -> [String: String] {
        Dictionary(uniqueKeysWithValues: items.map { let p = $0.split(separator: "=", maxSplits: 1).map(String.init); return (p[0], p[1]) })
    }
    try InAppUpdate.recordAttempt(asked: InAppUpdate.Build(version: "1.6.1", build: "10601.80.1"),
                                  from: InAppUpdate.Build(version: "1.6.0", build: "10600.72.1"), environment: pairs(rest[..<split]), in: dir)
    guard case .attempt(let attempt)? = InAppUpdate.takeAttempt(in: dir) else { fatalError("the attempt was not taken") }
    let told = Supervisor.backendEnvironment(
        inherited: Supervisor.appEnvironment(pairs(rest[(split + 1)...]), carried: attempt.carried),
        resources: URL(fileURLWithPath: "/Resources"), port: 49152, socketDir: URL(fileURLWithPath: "/socket"),
        secrets: Supervisor.Secrets(encryptionKey: "key", appPassword: "password", superuserPassword: ""), checksDaily: true)
    let answer: [String: Any] = ["carried": attempt.carried, "told": told.filter { $0.key.hasPrefix("UPDATE_CHECK") },
                                 "again": InAppUpdate.takeAttempt(in: dir) == nil ? "none" : "taken twice",
                                 "said": InAppUpdate.notCarriedLines(pairs(rest[..<split]))]
    print(String(decoding: try JSONSerialization.data(withJSONObject: answer, options: .sortedKeys), as: UTF8.self))
case "managed":
    // Each argument is KEY=how:value, `how` being forced (a configuration profile's), set (written there without one) or
    // forced-number; a key not named reads as nothing. Prints what the reader makes of it (#1115).
    var given: [String: ManagedSettings.Read] = [:]
    for argument in CommandLine.arguments.dropFirst(2) {
        let pair = argument.split(separator: "=", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
        let how = pair[1].split(separator: ":", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
        let value: Any = how[0] == "forced-number" ? NSNumber(value: Int(how[1])!) : how[1]
        given[pair[0]] = ManagedSettings.Read(value: value, forced: how[0] != "set")
    }
    let settings = ManagedSettings.read { given[$0] ?? ManagedSettings.Read(value: nil, forced: false) }
    let answer: [String: Any] = ["values": settings.values, "lines": settings.lines, "managed": settings.updatesManaged,
                                 "backend": settings.backendEnvironment]
    print(String(decoding: try JSONSerialization.data(withJSONObject: answer, options: .sortedKeys), as: UTF8.self))
case "backend-env-managed":
    // Arguments: UpdateAuthority as a profile forces it ("-" for no profile), the menu item's choice (on or off), then
    // the app's own environment as KEY=value. Prints the update check's entries of what the backend is told.
    let authority = CommandLine.arguments[2]
    let managed = ManagedSettings.read { _ in
        ManagedSettings.Read(value: authority == "-" ? nil : authority, forced: authority != "-")
    }
    let inherited = Dictionary(uniqueKeysWithValues: CommandLine.arguments.dropFirst(4).map {
        let parts = $0.split(separator: "=", maxSplits: 1).map(String.init); return (parts[0], parts[1])
    })
    let told = Supervisor.backendEnvironment(
        inherited: inherited, resources: URL(fileURLWithPath: "/Resources"), port: 49152,
        socketDir: URL(fileURLWithPath: "/socket"),
        secrets: Supervisor.Secrets(encryptionKey: "key", appPassword: "password", superuserPassword: ""),
        checksDaily: CommandLine.arguments[3] == "on", managed: managed.backendEnvironment)
    let named = told.filter { $0.key.hasPrefix("UPDATE_") || $0.key == "INSTANCE_KIND" }
    print(String(decoding: try JSONSerialization.data(withJSONObject: named, options: .sortedKeys), as: UTF8.self))
case "managed-answers":
    // What Sparkle is answered while a profile manages updates, what becomes of an update waiting for the quit, and
    // the words a person and shell.log get (#1115).
    let this = InAppUpdate.Build(version: "1.7.0", build: "10700.90.1"), waiting = InAppUpdate.Build(version: "1.7.1", build: "10701.91.1")
    func name(_ choice: InAppUpdate.Choice) -> String { ["install", "skip", "dismiss"][[InAppUpdate.Choice.install, .skip, .dismiss].firstIndex(of: choice)!] }
    var answers: [String: String] = [:]
    for choice in [InAppUpdate.Choice.install, .skip, .dismiss] {
        for managed in [false, true] {
            answers["found \(name(choice)) \(managed)"] = name(InAppUpdate.foundAnswer(choice, managed: managed))
            answers["ready \(name(choice)) \(managed)"] = name(InAppUpdate.readyAnswer(choice, managed: managed))
        }
    }
    func shown(_ dropped: InAppUpdate.Dropped?) -> String {
        switch dropped {
        case nil: return "nothing waits"
        case .cancelled(let build)?: return "cancelled \(build)"
        case .underway(let build)?: return "under way \(build)"
        }
    }
    let unanswered = InAppUpdate.Waiting(build: waiting, relaunches: false), answered = InAppUpdate.Waiting(build: waiting, relaunches: true)
    answers["dropped none"] = shown(InAppUpdate.dropped(nil, answerOpen: false))
    answers["dropped open"] = shown(InAppUpdate.dropped(unanswered, answerOpen: true))
    answers["dropped answered"] = shown(InAppUpdate.dropped(answered, answerOpen: false))
    answers["line cancelled"] = InAppUpdate.droppedLine(.cancelled(waiting), this: this)
    answers["line underway"] = InAppUpdate.droppedLine(.underway(waiting), this: this)
    for (key, sheet) in [("managed", InAppUpdate.managedSheet(this: this)), ("no longer", InAppUpdate.noLongerManagedSheet(this: this))] {
        answers["\(key) title"] = sheet.title
        answers["\(key) message"] = sheet.message
        answers["\(key) failure"] = "\(sheet.failure)"
    }
    answers["off line"] = InAppUpdate.managedOffLine
    answers["capability line"] = InAppUpdate.managedCapabilityLine
    print(String(decoding: try JSONSerialization.data(withJSONObject: answers, options: .sortedKeys), as: UTF8.self))
case "mcp-validate":
    print(MCPCommand.validProfile(CommandLine.arguments[2]))
    print(MCPCommand.validToken(CommandLine.arguments[3]))
case "tail":
    print(Supervisor.tail(URL(fileURLWithPath: CommandLine.arguments[2]), from: UInt64(CommandLine.arguments[3])!))
case "crash-restarts":
    // Each argument is a crash, in seconds after the first.
    var restarts = CrashRestarts()
    let first = ContinuousClock.now
    print(CommandLine.arguments.dropFirst(2).map { restarts.allow(at: first + .seconds(Int($0)!)) ? "restart" : "stop" }.joined(separator: " "))
case "instance-ids":
    for _ in 0..<3 { print(Supervisor.newInstanceID()) }
case "shell-tokens":
    for _ in 0..<3 { print(Supervisor.newShellToken()) }
case "runs-answer":
    // Arguments: the status ("-" for no answer at all), the body, and what the system said.
    let status = Int(CommandLine.arguments[2]), body = Data(CommandLine.arguments[3].utf8)
    switch InAppUpdate.runsAnswer(status: status, body: body, failure: CommandLine.arguments[4]) {
    case .runs(let runs): runs.forEach { print("run: \($0.described)") }; if runs.isEmpty { print("none") }
    case .noAnswer(let why): print("no answer: \(why)")
    }
case "run-question":
    // Arguments: relaunches (true|false), then each run as connection=lockClass.
    let runs = CommandLine.arguments.dropFirst(3).enumerated().map { index, run in
        let parts = run.split(separator: "=", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
        return InAppUpdate.RunInProgress(jobId: "job-\(index)", connection: parts[0], lockClass: parts[1], startedAt: "t\(index)")
    }
    let sheet = InAppUpdate.runQuestion(runs, waiting: .init(build: InAppUpdate.Build(version: "1.6.1", build: "10601.80.1"),
                                                              relaunches: CommandLine.arguments[2] == "true"))
    print(sheet.title)
    print(sheet.message)
case "health-wait":
    // Arguments: port, the start's identity, live|exited, seconds, a backend.log path. A child of this
    // harness stands where the backend stands: /bin/sleep while it runs, /usr/bin/true once it has exited.
    let live = CommandLine.arguments[4] == "live"
    let child = Process()
    child.executableURL = URL(fileURLWithPath: live ? "/bin/sleep" : "/usr/bin/true")
    child.arguments = live ? ["30"] : []
    try child.run()
    if !live { child.waitUntilExit() }
    do {
        try Supervisor.waitForOwnHealth(
            port: Int(CommandLine.arguments[2])!,
            backend: Supervisor.BackendStart(process: child, instanceID: CommandLine.arguments[3], shellToken: "fake-token"),
            seconds: Double(CommandLine.arguments[5])!, logURL: URL(fileURLWithPath: CommandLine.arguments[6]))
        print("accepted")
    } catch let refused as Supervisor.HealthRefusal {
        print("refused \(refused.status) \(refused.answer)")
        print(refused.failure)
    } catch {
        print("failed")
        print(error)
    }
    if child.isRunning { child.terminate(); child.waitUntilExit() }
case "ask":
    // Arguments: port, token, timeout. The question about runs, as collectionRunsInProgress asks it, and how long it took.
    let began = Date()
    let answer = Supervisor.ask(port: Int(CommandLine.arguments[2])!, path: InAppUpdate.runsPath,
                                token: CommandLine.arguments[3], timeout: Double(CommandLine.arguments[4])!)
    print(answer.status.map(String.init) ?? answer.failure ?? "nothing")
    print(Date().timeIntervalSince(began))
    // One given up on is over for its listener too, which sees the connection close while this program still runs.
    if answer.status == nil { Thread.sleep(forTimeInterval: 2) }
case "probe-proxies":
    print(Supervisor.probeConfiguration().connectionProxyDictionary.map { "\($0.count) settings" } ?? "this Mac's settings")
default:
    fatalError("Unknown harness operation")
}
"""


@unittest.skipUnless(
    sys.platform == "darwin" and shutil.which("swiftc"), "requires macOS and swiftc"
)
class ShellReliabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="looninspect-shell-tests-")
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.root = Path(cls.temporary.name)
        harness = cls.root / "main.swift"
        harness.write_text(SWIFT_HARNESS)
        cls.executable = cls.root / "shell-check"
        sources = MACOS / "shell/Sources/LoonInspect"
        result = subprocess.run(
            [
                "xcrun",
                "swiftc",
                "-swift-version",
                language_mode(),
                "-module-cache-path",
                str(cls.root / "module-cache"),
                str(sources / "Tools.swift"),
                str(sources / "Supervisor.swift"),
                str(sources / "MCPCommand.swift"),
                str(sources / "InAppUpdating.swift"),
                str(sources / "ManagedSettings.swift"),
                str(sources / "CrashRestarts.swift"),
                str(harness),
                "-o",
                str(cls.executable),
            ],
            env=environment(),
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if result.returncode:
            raise RuntimeError(f"Swift test harness did not compile:\n{result.stderr}")

    def test_remembered_ports_reject_invalid_values_before_integer_conversion(self):
        values = [
            "-1",
            "0",
            "65536",
            "999999999999999999999999",
            "broken",
            "",
            " 49152\n",
            "1",
            "65535",
        ]
        result = subprocess.run(
            [str(self.executable), "port", *values],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            ["60000:0"] * 6 + ["49152:49152", "1:1", "65535:65535"],
        )

    def test_occupied_saved_port_falls_back_to_a_new_port(self):
        result = subprocess.run(
            [str(self.executable), "port-busy"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "60000:49152,0")

    def socket_directory(self, place, account, temporary="t/"):
        # `temporary` is relative to `place`, so that the limit on the whole path does not depend on where the tests run.
        run = f"/Users/{account}/Library/Application Support/LoonInspect/run"
        (said,) = self.run_harness("socket-directory", run, temporary, cwd=place)
        return run, said

    def test_a_long_home_directory_moves_the_socket_and_a_shorter_one_does_not(self):
        with tempfile.TemporaryDirectory(dir=self.root) as place:
            temporary = Path(place, "t")
            temporary.mkdir()
            run, said = self.socket_directory(place, "a" * 38)
            self.assertEqual((said, len(f"{run}/.s.PGSQL.5432")), (run, 103))
            self.assertEqual(list(temporary.iterdir()), [], "a folder was made that nothing uses")
            folder = temporary / "io.loonsec.looninspect.db"
            for account in ["a" * 39, "\u00e9" * 20]:  # bytes, not characters
                with self.subTest(account=account):
                    _, said = self.socket_directory(place, account)
                    self.assertTrue(os.path.samefile(said, folder), said)
                    self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
            # This user's own from an earlier start is used again, and closed to everyone else.
            (folder / "kept").touch()
            folder.chmod(0o755)
            self.socket_directory(place, "a" * 39)
            self.assertEqual((stat.S_IMODE(folder.stat().st_mode), [path.name for path in folder.iterdir()]), (0o700, ["kept"]))

    def test_a_socket_folder_that_cannot_be_used_stops_the_start_and_says_what_to_do(self):
        makes = {
            "a link": lambda path: path.symlink_to(path.parent.parent),
            "a link to nothing": lambda path: path.symlink_to(path.parent / "nothing"),
            "a file": lambda path: path.write_text("kept"),
        }
        for what, make in makes.items():
            with self.subTest(what), tempfile.TemporaryDirectory(dir=self.root) as place:
                folder = Path(place, "t/io.loonsec.looninspect.db")
                folder.parent.mkdir()
                make(folder)
                before = folder.lstat()
                run, said = self.socket_directory(place, "a" * 39)
                self.assertTrue(said.startswith(f"The database socket would be {run}/.s.PGSQL.5432, 104 bytes, and macOS allows 103"), said)
                self.assertTrue(said.endswith("the folder used instead, t/io.loonsec.looninspect.db, is not a directory owned by this user. "
                                              "Move it aside, or shorten the home directory path, and open LoonInspect again."), said)
                self.assertEqual((folder.lstat(), os.listdir(folder.parent)), (before, [folder.name]))
        # Nothing of that name is in the way: the sentence does not ask for it to be moved.
        for what, mode, why in [("no such folder", None, "No such file or directory"), ("a folder closed to its owner", 0o500, "Permission denied")]:
            with self.subTest(what), tempfile.TemporaryDirectory(dir=self.root) as place:
                if mode:
                    Path(place, "t").mkdir(mode)
                _, said = self.socket_directory(place, "a" * 39)
                self.assertTrue(said.endswith(f"the folder used instead, t/io.loonsec.looninspect.db, could not be made ({why}). Check that the "
                                              "startup disk has room, or shorten the home directory path, and open LoonInspect again."), said)
        for temporary in ["-", "t" * 70 + "/"]:
            with self.subTest(temporary=temporary), tempfile.TemporaryDirectory(dir=self.root) as place:
                Path(place, "t" * 70).mkdir()
                _, said = self.socket_directory(place, "a" * 39, temporary)
                self.assertIn("macOS named no temporary folder for this account with room for it either", said)
                self.assertEqual(list(Path(place, "t" * 70).iterdir()), [])

    def test_the_socket_folder_is_in_this_accounts_own_temporary_folder(self):
        # As macOS names it, whatever TMPDIR says. It is read here and nothing is made in it.
        (named,) = self.run_harness("account-temporary-folder", env={**os.environ, "TMPDIR": "/tmp"})
        self.assertEqual(named, os.confstr(65537))  # _CS_DARWIN_USER_TEMP_DIR, in <unistd.h>
        info, resolved = os.stat(named), os.path.realpath(named)
        self.assertEqual((info.st_uid, stat.S_IMODE(info.st_mode)), (os.getuid(), 0o700))
        self.assertLessEqual(len(os.fsencode(f"{resolved}/io.loonsec.looninspect.db/.s.PGSQL.5432")), 103)
        # The app and the helper that removes the folder are two programs, and each names it. WebKit has the folder
        # named for the bundle identifier alone, and /tmp is every account's.
        supervisor, helper = ((MACOS / name).read_text() for name in ("shell/Sources/LoonInspect/Supervisor.swift", "uninstall/main.swift"))
        self.assertIn('static let socketFolderName = "io.loonsec.looninspect.db"', supervisor)
        self.assertIn("Self.socketDirectory(run: runDir, temporary: Self.accountTemporaryFolder())", supervisor)
        self.assertIn('socket: String(cString: temporary) + "/io.loonsec.looninspect.db")', helper)
        self.assertIn("confstr(_CS_DARWIN_USER_TEMP_DIR, &named, named.count)", helper)
        self.assertIn("let temporary = realpath(named, nil)", helper)  # macOS names it through its /var link, which a plan refuses
        # Whose folder it is, held here only: a test cannot make a folder that belongs to someone else.
        self.assertIn("(status.st_mode & S_IFMT) == S_IFDIR, status.st_uid == getuid(),", supervisor)
        for source in (supervisor, helper):
            self.assertNotRegex(source, r'"(/private)?/tmp')

    def test_closed_stderr_does_not_prevent_file_logging(self):
        target = self.root / "broken-stderr.log"
        reader, writer = os.pipe()
        os.close(reader)
        try:
            result = subprocess.run(
                [str(self.executable), "log", str(target)],
                check=False,
                stdout=subprocess.PIPE,
                stderr=writer,
                text=True,
                timeout=10,
            )
        finally:
            os.close(writer)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), "survived")
        self.assertIn("INFO survived a failed log sink", target.read_text())

    def test_file_write_error_does_not_prevent_stderr_logging(self):
        # Restrict only this disposable child. Ignoring SIGXFSZ makes write return EFBIG,
        # exercising the same FileHandle error path as a full log volume, without filling it.
        def reject_file_writes():
            import resource

            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))

        target = self.root / "unwritable.log"
        result = subprocess.run(
            [str(self.executable), "log", str(target)],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
            preexec_fn=reject_file_writes,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "survived")
        self.assertIn("INFO survived a failed log sink", result.stderr)
        self.assertEqual(target.stat().st_size, 0)

    def test_tool_closed_input_reports_failure_without_crashing(self):
        result = subprocess.run(
            [str(self.executable), "closed-input"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "reported closed input")

    def test_backend_environment_for_each_choice_and_app_environment(self):
        # Whole, so no later line can undo the choice unseen. Never chosen is on (#820); the app's own
        # UPDATE_CHECK and UPDATE_CHECK_URL pass as they are and win; nothing else of its environment does.
        url = "http://127.0.0.1:9/v1/update"
        cases = [
            ("unset", [], {}),
            ("on", [], {}),
            ("off", [], {"UPDATE_CHECK": "false"}),
            ("on", ["UPDATE_CHECK=false"], {"UPDATE_CHECK": "false"}),
            ("off", ["UPDATE_CHECK=true"], {}),
            ("off", [f"UPDATE_CHECK_URL={url}"], {"UPDATE_CHECK": "false", "UPDATE_CHECK_URL": url}),
            ("unset", [f"UPDATE_CHECK_URL={url}"], {"UPDATE_CHECK_URL": url}),
            ("on", ["UPDATE_CHECK=0", f"UPDATE_CHECK_URL={url}"], {"UPDATE_CHECK": "0", "UPDATE_CHECK_URL": url}),
            (
                "off",
                ["INSTANCE_KIND=container", "DATABASE_URL=elsewhere", "PYTHONPATH=/x", "PGDATA=/x", "HOME=/Users/t",
                 "LOONINSPECT_INSTANCE_ID=untrusted-inherited-instance", "LOONINSPECT_SHELL_TOKEN=untrusted-inherited-token"],
                {"UPDATE_CHECK": "false", "HOME": "/Users/t"},
            ),
        ]
        for choice, inherited, told in cases:
            with self.subTest(choice=choice, inherited=inherited):
                result = subprocess.run(
                    [str(self.executable), "backend-env", choice, *inherited],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), BACKEND_ENVIRONMENT | told)

    def test_start_backend_adds_only_the_watchdog_names(self):
        body = (MACOS / "shell/Sources/LoonInspect/Supervisor.swift").read_text().split("func startBackend(")[1]
        added = [line.split('"')[1] for line in body.split("\n    }\n")[0].splitlines() if '"] = ' in line]
        watchdog = ["LOON_SHELL_LISTENER", "LOON_SHELL_PGDATA", "LOON_SHELL_PID", "LOON_SHELL_POSTGRES_PID"]
        self.assertEqual(added, watchdog, "set it in backendEnvironment, which the environment test reads")

    def run_json(self, *arguments):
        (line,) = self.run_harness(*arguments)
        return json.loads(line)

    def test_only_a_profiles_value_manages_updates_and_shell_log_says_what_was_read(self):
        # #1115: a forced value of UpdateAuthority, whatever its case and spaces, decides; one written with defaults write is
        # ignored and said to be; a forced value the app does not know is read as MDM, and the line names it to correct.
        named = "UpdateAuthority (io.loonsec.looninspect)"
        managed = {"UPDATE_AUTHORITY": "mdm", "UPDATE_CHECK": "false"}
        cases = [
            ([], {}, [f"managed settings: no configuration profile sets {named}"], {}),
            (["UpdateAuthority=forced:MDM"], {"UpdateAuthority": "MDM"},
             [f"managed settings: a configuration profile sets {named} to MDM"], managed),
            (["UpdateAuthority=forced: mdm\n"], {"UpdateAuthority": "MDM"},
             [f"managed settings: a configuration profile sets {named} to MDM"], managed),
            (["UpdateAuthority=forced:app"], {"UpdateAuthority": "App"},
             [f"managed settings: a configuration profile sets {named} to App"], {}),
            (["UpdateAuthority=forced:Jamf"], {"UpdateAuthority": "MDM"},
             [f"managed settings: a configuration profile sets {named} to 'Jamf', which is not App or MDM, so it is read "
              "as MDM. Correct the value in the profile (docs/troubleshooting.md §51)"], managed),
            (["UpdateAuthority=forced-number:1"], {"UpdateAuthority": "MDM"},
             [f"managed settings: a configuration profile sets {named} to a value that is not text (1), which is not App or "
              "MDM, so it is read as MDM. Correct the value in the profile (docs/troubleshooting.md §51)"], managed),
            (["UpdateAuthority=set:MDM"], {},
             [f"managed settings: {named} is 'MDM' in this app's preferences, and no configuration profile sets it, so it "
              "is ignored: a value written there with defaults write manages nothing (docs/troubleshooting.md §51)"], {}),
        ]
        for given, values, lines, backend in cases:
            with self.subTest(given=given):
                answer = self.run_json("managed", *given)
                self.assertEqual(answer["values"], values)
                self.assertEqual(answer["lines"], lines)
                self.assertEqual(answer["managed"], values.get("UpdateAuthority") == "MDM")
                self.assertEqual(answer["backend"], backend)

    def test_a_profile_that_manages_updates_wins_over_the_menu_and_the_app_environment(self):
        # The backend is told UPDATE_AUTHORITY=mdm and UPDATE_CHECK=false whatever Check for Updates Daily or UPDATE_CHECK
        # in the app's environment say; UPDATE_CHECK_URL still passes, and asks nothing while the check is off.
        url = "http://127.0.0.1:9/v1/update"
        cases = [
            ("MDM", "on", [], {"UPDATE_AUTHORITY": "mdm", "UPDATE_CHECK": "false"}),
            ("MDM", "on", ["UPDATE_CHECK=true", f"UPDATE_CHECK_URL={url}"],
             {"UPDATE_AUTHORITY": "mdm", "UPDATE_CHECK": "false", "UPDATE_CHECK_URL": url}),
            ("App", "on", [], {"UPDATE_CHECK": "true"}),
            ("App", "off", [], {"UPDATE_CHECK": "false"}),
            ("-", "on", ["UPDATE_CHECK=false"], {"UPDATE_CHECK": "false"}),
            # An UPDATE_AUTHORITY in the app's own environment is not passed: only a profile manages updates.
            ("-", "on", ["UPDATE_AUTHORITY=mdm"], {"UPDATE_CHECK": "true"}),
        ]
        for authority, choice, inherited, told in cases:
            with self.subTest(authority=authority, choice=choice, inherited=inherited):
                self.assertEqual(self.run_json("backend-env-managed", authority, choice, *inherited),
                                 {"INSTANCE_KIND": "mac-app"} | told)

    def test_while_updates_are_managed_nothing_is_downloaded_or_installed(self):
        answers = self.run_json("managed-answers")
        for choice in ["install", "skip", "dismiss"]:
            # Unmanaged, the person's answer is Sparkle's, as before.
            self.assertEqual(answers[f"found {choice} false"], choice)
            self.assertEqual(answers[f"ready {choice} false"], choice)
            # Managed: Install found downloads nothing, and every answer at Ready to Install cancels the update.
            self.assertEqual(answers[f"ready {choice} true"], "skip")
        self.assertEqual([answers[f"found {c} true"] for c in ["install", "skip", "dismiss"]], ["dismiss", "skip", "dismiss"])
        # An update waiting at Ready to Install is cancelled while its answer is open; one answered is under way.
        self.assertEqual(answers["dropped none"], "nothing waits")
        self.assertEqual(answers["dropped open"], "cancelled 1.7.1 (10701.91.1)")
        self.assertEqual(answers["dropped answered"], "under way 1.7.1 (10701.91.1)")
        self.assertIn("1.7.1 (10701.91.1), downloaded and waiting for the quit, was cancelled before it was installed; "
                      "1.7.0 (10700.90.1) stays installed", answers["line cancelled"])
        self.assertIn("is installed at the quit all the same", answers["line underway"])
        # The person reads the version installed, who updates it and the next step, and is sent to no second copy.
        self.assertEqual(answers["managed title"], "Your organization manages updates")
        self.assertIn("This is 1.7.0 (10700.90.1).", answers["managed message"])
        self.assertIn("ask your IT team", answers["managed message"])
        for message in [answers["managed message"], answers["no longer message"]]:
            for elsewhere in ["release page", "disk image", "github", "download it"]:
                self.assertNotIn(elsewhere, message.lower())
        self.assertEqual(answers["managed failure"], "false")
        self.assertIn("Quit and reopen LoonInspect", answers["no longer message"])
        self.assertIn("the updater was not started, its feed is not read", answers["off line"])
        self.assertIn("UPDATE_AUTHORITY=mdm and UPDATE_CHECK=false", answers["off line"])
        self.assertIn("(looninspectCanUpdate false)", answers["capability line"])

    def test_the_sample_profile_sets_update_authority_to_mdm_and_the_reader_reads_it(self):
        # macos/profiles is what docs/macos-app.md gives an administrator: one profile, one payload for the app's domain.
        import plistlib
        with open(MACOS / "profiles/LoonInspect-UpdateAuthority-MDM.mobileconfig", "rb") as handle:
            profile = plistlib.load(handle)
        self.assertEqual((profile["PayloadType"], profile["PayloadVersion"], profile["PayloadScope"]), ("Configuration", 1, "System"))
        self.assertEqual(len(profile["PayloadContent"]), 1)
        payload = profile["PayloadContent"][0]
        self.assertEqual(payload["PayloadType"], "io.loonsec.looninspect")
        self.assertEqual(payload["PayloadVersion"], 1)
        uuids = [profile["PayloadUUID"], payload["PayloadUUID"]]
        for uuid in uuids:
            self.assertRegex(uuid, r"^[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}$")
        self.assertEqual(len(set(uuids)), 2)
        self.assertNotEqual(profile["PayloadIdentifier"], payload["PayloadIdentifier"])
        # The payload's settings are the managed keys, and nothing else: each read as a profile forces it.
        settings = {k: v for k, v in payload.items() if not k.startswith("Payload")}
        self.assertEqual(settings, {"UpdateAuthority": "MDM"})
        answer = self.run_json("managed", *[f"{key}=forced:{value}" for key, value in settings.items()])
        self.assertTrue(answer["managed"])
        self.assertEqual(answer["backend"], {"UPDATE_AUTHORITY": "mdm", "UPDATE_CHECK": "false"})

    def test_in_app_update_is_off_and_shell_log_says_why(self):
        feed = "SUFeedURL=https://example.invalid/appcast.xml"
        key = "SUPublicEDKey=not-a-real-key"
        by_hand = "Take an update by hand from the release's disk image (Help › Using LoonInspect on This Mac)."
        cases = [
            ([], "This build carries no update feed address (SUFeedURL) and no update signing key (SUPublicEDKey), "
                 "so the updater was not started and the menu has no item for it."),
            # Blank is absent: a key stamped with nothing in it names no feed and no key.
            (["SUFeedURL=", "SUPublicEDKey=  "], "This build carries no update feed address (SUFeedURL) and no update signing key"),
            ([feed], "This build's Info.plist carries SUFeedURL and not SUPublicEDKey, and the updater needs both, so it was "
                     "not started. That is a fault in how this app was built, not a setting on this Mac"),
            ([key], "This build's Info.plist carries SUPublicEDKey and not SUFeedURL, and the updater needs both"),
        ]
        for info, why in cases:
            with self.subTest(info=info):
                line = self.run_harness("in-app-update-off", "2.10.1", *info)[0]
                self.assertTrue(line.startswith("in-app update: off. This build"), line)
                self.assertIn(why, line)
                self.assertIn(by_hand, line)
                self.assertTrue(line.endswith("Sparkle 2.10.1 is in the bundle and is not running."), line)
        # With both keys the updater starts, and the line is the ready one (SparkleUpdater.start).
        self.assertEqual(self.run_harness("in-app-update-off", "2.10.1", feed, key), ["on"])

    def run_harness(self, *arguments, **options):
        result = subprocess.run([str(self.executable), *arguments], check=False, capture_output=True, text=True, timeout=10, **options)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.splitlines()

    def test_the_feed_is_the_bundles_unless_the_apps_environment_names_another(self):
        # Sparkle reads SUFeedURL from the app's preferences before its Info.plist; the delegate's answer never does.
        bundle, candidate = FEED, "https://github.com/LoonSecIO/LoonInspect/releases/download/v1.6.1-rc.2/appcast.xml"
        planted = "https://planted.invalid/appcast.xml"
        for given, said in [
            ((bundle, "-", "-"), ["no preference", bundle, "", "from this build's Info.plist"]),
            ((bundle, "-", planted), [planted, bundle, "", "from this build's Info.plist"]),
            ((bundle, candidate, planted), [planted, candidate, "candidate", "named by UPDATE_FEED_URL in the app's environment"]),
            ((bundle, "  ", "-"), ["no preference", bundle, "", "from this build's Info.plist"]),
            ((bundle, "not an address", "-"), ["no preference", bundle, "", "from this build's Info.plist, because "
                                               "UPDATE_FEED_URL in the app's environment is not an address (not an address)"]),
            ((bundle, "file:///etc/appcast.xml", "-"), ["no preference", bundle, "", "from this build's Info.plist, because "
                                                        "UPDATE_FEED_URL in the app's environment is not an address (file:///etc/appcast.xml)"]),
            (("-", "-", planted), [planted, "no feed", "", ""]),
        ]:
            with self.subTest(given=given):
                self.assertEqual(self.run_harness("feed-answer", *given), said)

    def test_only_a_persons_request_reads_the_feed(self):
        lines = dict(line.split(": ", 1) for line in self.run_harness("may-check"))
        self.assertEqual(lines.pop("updates true"), "allowed")
        for check, words in [("updates false", "refused a check that no Check for Updates… started"),
                             ("inBackground true", "refused a check Sparkle's own schedule wanted, which is off in this build"),
                             ("inBackground false", "refused a check Sparkle's own schedule wanted"),
                             ("information true", "refused a check for update information nobody asked for"),
                             ("information false", "refused a check for update information nobody asked for")]:
            with self.subTest(check=check):
                refusal = lines.pop(check)
                self.assertTrue(refusal.startswith("in-app update: " + words), refusal)
                self.assertTrue(refusal.endswith("only a person's request, LoonInspect › Check for Updates…, reads the feed. "
                                                 "Nothing was sent."), refusal)
        self.assertEqual(lines, {})

    def test_each_failure_gets_the_findings_sentence(self):
        hosts = "github.com and release-assets.githubusercontent.com are allowed"
        for (code, stage, said, feed, approval), (title, words) in [
            (("1002", "checking", "Could not connect to the server.", "stable", "folder"),
             ("LoonInspect could not read its update feed", "LoonInspect could not read its update feed at github.com (Could not "
              f"connect to the server). Nothing was changed. Check this Mac's connection and that {hosts}, then choose Check "
              "for Updates… again, or take the disk image from the release page.")),
            (("1002", "checking", "The resource could not be loaded.", "candidate", "folder"),
             ("LoonInspect could not read its update feed", f"Check this Mac's connection and that {hosts}")),
            (("1002", "checking", "Could not connect to the server.", "walk", "folder"),
             ("LoonInspect could not read its update feed", "at 127.0.0.1 (Could not connect to the server). Nothing was changed. "
              "Check this Mac's connection and that 127.0.0.1 is allowed")),
            # A feed that answers 404, or nothing that answers: Sparkle's download error, while the feed is read.
            (("2001", "checking", "Could not connect to the server.", "stable", "folder"),
             ("LoonInspect could not read its update feed", "at github.com (Could not connect to the server). Nothing was changed.")),
            (("1000", "checking", "-", "stable", "folder"), ("LoonInspect could not read its update feed", hosts)),
            (("3001", "checking", "-", "stable", "folder"),
             ("The update feed was refused", "The update feed did not carry LoonSec's signature, so LoonInspect did not read it. "
              "Nothing was downloaded. Do not install this release from anywhere else until the release page says why; report it "
              "privately (Settings › Support, Report a vulnerability privately).")),
            (("3002", "checking", "-", "stable", "folder"), ("The update feed was refused", "did not carry LoonSec's signature")),
            (("3001", "unpacking", "-", "stable", "folder"),
             ("The download was refused", "The download of 1.6.1 (10601.80.1) did not match LoonSec's signature and was thrown "
              "away before it was unpacked. 1.6.0 (10600.72.1) is still installed and running. A damaged download and a changed "
              "one look the same from here: ask again, and if it repeats, report it privately")),
            (("3002", "downloading", "-", "stable", "folder"), ("The download was refused", "did not match LoonSec's signature")),
            (("2001", "downloading", "The network connection was lost.", "stable", "folder"),
             ("The download stopped", "The download of 1.6.1 (10601.80.1) stopped: The network connection was lost. Nothing was "
              "changed. Ask again with Check for Updates…; it starts over.")),
            (("4007", "unpacking", "-", "stable", "folder"),
             ("The update was not installed", "The update was not installed: macOS's permission prompt was cancelled. An "
              "administrator has to approve it because this account cannot change the folder it is in (/Applications). Ask "
              "again, or move LoonInspect to the Applications folder in your home folder, where no approval is needed.")),
            (("4007", "unpacking", "-", "stable", "another"), ("The update was not installed", "because the app belongs to another account.")),
            (("4005", "installing", "Operation not permitted", "stable", "folder"),
             ("The update was not installed", "macOS did not let LoonInspect start its installer (Operation not permitted). "
              "Nothing was changed. An administrator can install the disk image from the release page by hand.")),
            (("4010", "installing", "x", "stable", "folder"), ("The update was not installed", "did not let LoonInspect start its installer")),
            (("1003", "checking", "-", "stable", "folder"), ("LoonInspect cannot update itself from here", "Sparkle's own sentence.")),
            (("4006", "installing", "-", "stable", "folder"),
             ("The update was not installed", "Check for Updates… stopped (Sparkle error 4006): Sparkle's own sentence. Nothing "
              "was changed: 1.6.0 (10600.72.1) is still installed and running.")),
        ]:
            with self.subTest(code=code, stage=stage, feed=feed):
                shown_title, message = self.run_harness("failure", code, stage, said, feed, approval)
                self.assertEqual(shown_title, title)
                self.assertIn(words, message)
                self.assertNotIn("..", message)

    def test_nothing_to_install_says_why_in_the_apps_words(self):
        for reason, words in [
            ("1", "1.6.0 (10600.72.1) is the newest version LoonInspect's signed update feed offers, so there is nothing to install."),
            ("2", "This is 1.6.0 (10600.72.1), newer than 1.5.9 (10509.70.1), the newest version LoonInspect's signed update feed offers"),
            ("3", "The newest version LoonInspect's signed update feed offers, 1.5.9 (10509.70.1), needs a newer macOS than this Mac has"),
            ("4", "The newest version LoonInspect's signed update feed offers, 1.5.9 (10509.70.1), does not run on a macOS as new as this Mac's"),
            ("5", "The newest version LoonInspect's signed update feed offers, 1.5.9 (10509.70.1), needs an Apple silicon Mac"),
            ("0", "LoonInspect's signed update feed offers nothing newer than 1.6.0 (10600.72.1), so there is nothing to install."),
        ]:
            with self.subTest(reason=reason):
                message = self.run_harness("nothing", reason)[0]
                self.assertTrue(message.startswith(words), message)
                self.assertTrue(message.endswith("nothing to install." if reason in "012" else "1.6.0 (10600.72.1) stays installed."), message)

    def test_update_check_is_carried_across_the_relaunch_once(self):
        # Sparkle reopens the app through Launch Services, which drops `open --env`: what the app was started with is
        # written beside the data when Install is answered, and the launch after it tells the backend the same.
        url = "http://127.0.0.1:9/v1/update"
        for asking, next_launch, carried, told in [
            (["UPDATE_CHECK=false", f"UPDATE_CHECK_URL={url}", "PATH=/x", "UPDATE_FEED_URL=https://x.invalid/a.xml"], [],
             {"UPDATE_CHECK": "false", "UPDATE_CHECK_URL": url}, {"UPDATE_CHECK": "false", "UPDATE_CHECK_URL": url}),
            # The environment of the launch itself wins over what was carried.
            (["UPDATE_CHECK=false"], ["UPDATE_CHECK=true"], {"UPDATE_CHECK": "false"}, {"UPDATE_CHECK": "true"}),
            # Nothing in the environment: nothing carried, and the menu item's choice decides.
            ([], [], {}, {"UPDATE_CHECK": "true"}),
        ]:
            with self.subTest(asking=asking, next_launch=next_launch), tempfile.TemporaryDirectory(prefix="looninspect-carry-") as dir:
                answer = json.loads(self.run_harness("carry", dir, *asking, "--", *next_launch)[0])
                self.assertEqual(answer, {"carried": carried, "told": told, "again": "none", "said": []})
                self.assertEqual(os.listdir(dir), [], "the record, taken, is gone")

    def test_a_value_is_carried_whole_to_its_bound_and_shell_log_says_when_one_is_left_out(self):
        # The bound is 2048 bytes, judged over the whole value. A value past 200 characters used to be left out with no
        # line in shell.log, and the launch after the update then told the backend no UPDATE_CHECK_URL (the second
        # review of pull request 1105, #1087).
        start = "http://127.0.0.1:9/v1/update?walk="

        def address(length, end=""):
            return start + "x" * (length - len(start) - len(end)) + end

        def left_out(name, why):
            return (f"in-app update: {name} from this app's environment is not carried across the relaunch: {why}. The "
                    f"launch after the update gets no {name} from this one, and its \"update check: the backend is told\" line "
                    f"here says what the backend was told then. To have {name} again, quit that launch and open the app with "
                    "it in its environment (docs/troubleshooting.md §51).")

        too_long = "its value is {} bytes long, and at most 2048 are carried"
        not_printing = "its value has a character in it that does not print, such as a line break, a tab or a zero-width space"
        for case, asking, said in [
            ("201 characters", {"UPDATE_CHECK_URL": address(201)}, []),
            ("2048 characters", {"UPDATE_CHECK_URL": address(2048)}, []),
            ("2049 characters", {"UPDATE_CHECK_URL": address(2049)}, [("UPDATE_CHECK_URL", too_long.format(2049))]),
            # Fewer characters than the bound and more bytes: the record is bounded in bytes.
            ("1058 characters, 2082 bytes", {"UPDATE_CHECK_URL": start + "é" * 1024}, [("UPDATE_CHECK_URL", too_long.format(2082))]),
            ("a line break", {"UPDATE_CHECK_URL": "http://127.0.0.1:9/v1/update\n"}, [("UPDATE_CHECK_URL", not_printing)]),
            ("a zero-width space", {"UPDATE_CHECK_URL": "http://127.0.0.1:9/v1/" + chr(0x200B) + "update"}, [("UPDATE_CHECK_URL", not_printing)]),
            ("a control character past the first 200", {"UPDATE_CHECK_URL": address(300, end="\x07")},
             [("UPDATE_CHECK_URL", not_printing)]),
            ("neither", {"UPDATE_CHECK": "false\t", "UPDATE_CHECK_URL": address(2049)},
             [("UPDATE_CHECK", not_printing), ("UPDATE_CHECK_URL", too_long.format(2049))]),
            # Both at the bound, of the character the record spends two bytes on: what is written is still read.
            ("both at the bound", {"UPDATE_CHECK": "/" * 2048, "UPDATE_CHECK_URL": "http:" + "/" * 2043}, []),
        ]:
            with self.subTest(case=case), tempfile.TemporaryDirectory(prefix="looninspect-carry-") as dir:
                asking = {"UPDATE_CHECK": "false"} | asking
                carried = {name: value for name, value in asking.items() if name not in dict(said)}
                answer = json.loads(self.run_harness("carry", dir, *[f"{name}={value}" for name, value in asking.items()], "--")[0])
                self.assertEqual(answer["carried"], carried)
                self.assertEqual(answer["told"], {"UPDATE_CHECK": "true"} | carried)
                self.assertEqual(answer["again"], "none")
                # One line for each left out, which names it and the next check and never prints the value.
                self.assertEqual(answer["said"], [left_out(name, why) for name, why in said])
        # The line reaches shell.log where the Install line does.
        install = (MACOS / "shell/Sources/LoonInspect/AppDelegate.swift").read_text().split("func personAnsweredInstall(")[1]
        self.assertIn("InAppUpdate.notCarriedLines(supervisor.appEnvironment).forEach { supervisor.log.error($0) }",
                      install.split("\n    }\n")[0])

    def test_sparkle_stays_behind_in_app_updating(self):
        sources = MACOS / "shell/Sources/LoonInspect"
        importers = sorted(path.name for path in sources.glob("*.swift") if "import Sparkle" in path.read_text())
        self.assertEqual(importers, ["SparkleUpdater.swift"], "only SparkleUpdater.swift imports Sparkle")
        code = "\n".join(line for line in (sources / "SparkleUpdater.swift").read_text().splitlines()
                         if not line.strip().startswith("//"))
        # The feed, its channels and the refusal are InAppUpdate's answers, which the tests above read.
        self.assertIn("func feedURLString(for updater: SPUUpdater) -> String? { feed?.address }", code)
        self.assertIn("func allowedChannels(for updater: SPUUpdater) -> Set<String> { feed?.channels ?? [] }", code)
        self.assertIn("guard let feed = InAppUpdate.feed(info: info, environment: environment)", code)
        self.assertIn("InAppUpdate.refusal(check, personAsked: personAsked)", code)
        self.assertIn("func updaterShouldPromptForPermissionToCheck(forUpdates updater: SPUUpdater) -> Bool { false }", code)
        # The menu item, and the failed start's pointer at it, only for an updater Sparkle started.
        self.assertIn("var isAvailable: Bool { updater != nil }", code)
        # Sparkle's schedule is reset in the preferences before Sparkle reads them.
        start = code.split("func start(ui: InAppUpdateUI) {")[1].split("\n    }\n")[0]
        self.assertLess(start.index("updater.automaticallyChecksForUpdates = false"), start.index("try updater.start()"))
        # The stop is the quit's: nothing stops the services before the installer is told to go on.
        self.assertNotIn("shouldPostponeRelaunchForUpdate", code)
        # LoonInspect's own sheets for a failure and for nothing to install; the standard driver's windows for the rest.
        driver = code.split("private final class UserDriver")[1]
        for own in ["func showUpdaterError(", "func showUpdateNotFoundWithError("]:
            body = driver.split(own)[1].split("\n    }\n")[0]
            self.assertIn("owner.show(", body, own)
            self.assertNotIn("standard.show", body, own)

    def test_every_end_with_nothing_installed_removes_the_attempt(self):
        # The record Install writes must go whenever Sparkle 2.10.1 ends that attempt with nothing installed, or the next
        # ordinary launch says an update failed and carries the old environment. A failure reaches didAbortWithError and
        # Skip reaches userDidMake; the Cancel of Sparkle's download window reaches only userDidCancelDownload, and the
        # request then ends with no error (SPUUIBasedUpdateDriver's cancellation; SPUUpdater calls didAbortWithError
        # only for an error).
        code = "\n".join(line for line in (MACOS / "shell/Sources/LoonInspect/SparkleUpdater.swift").read_text().splitlines()
                         if not line.strip().startswith("//"))
        for callback in ["func updater(_ updater: SPUUpdater, didAbortWithError error: Error) {",
                         "func userDidCancelDownload(_ updater: SPUUpdater) {"]:
            self.assertIn(callback, code)
            self.assertIn("ui?.updateAttemptEnded()", code.split(callback)[1].split("\n    }\n")[0], callback)
        self.assertIn("case .skip: ui?.updateAttemptEnded()", code)
        self.assertEqual(code.count("ui?.personAnsweredInstall("), 1, "only Install writes the record")

    def test_mcp_profile_and_token_validation_without_keychain_access(self):
        token = "loon_pat_" + "a" * 32 + "_fake_credential"
        for profile, candidate, expected in [
            ("claude-desktop", token, ["true", "true"]),
            ("../escape", token, ["false", "true"]),
            ("codex", "bad\ncredential", ["true", "false"]),
            ("x" * 65, token, ["false", "true"]),
        ]:
            result = subprocess.run(
                [str(self.executable), "mcp-validate", profile, candidate],
                check=False, capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), expected)

    def wait_for_health(self, answers, instance, child, seconds=60):
        """Runs the shell's health wait against a listener of this test's on an ephemeral loopback
        port, which gives `answers` in order and then repeats the last; returns the harness's lines,
        how long the wait took, and how many requests the listener saw."""
        with HealthListener(answers) as listener:
            began = time.monotonic()
            result = subprocess.run(
                [str(self.executable), "health-wait", str(listener.port), instance, child, str(seconds),
                 str(self.root / "no-backend.log")],
                check=False, capture_output=True, text=True, timeout=seconds + 30,
            )
            elapsed = time.monotonic() - began
        self.assertEqual(result.returncode, 0, result.stderr)
        # Who answers is not known until this wait is over, so no question it asks carries this start's token.
        self.assertEqual(set(listener.tokens), {None}, "the health check carried a token")
        return result.stdout.splitlines(), elapsed, listener.requests, listener.port

    def test_health_from_another_program_is_refused_at_once(self):
        # The shell holds the port, and does not rely on that: whatever answers there without this start's
        # identity is not handed the window or mcp.json, and the wait does not run on to its deadline.
        for body, said in [
            ({"status": "ok"}, "with no instanceId"),
            ({"status": "ok", "instanceId": EARLIER_INSTANCE}, "with another instanceId"),
            ({"status": "ok", "instanceId": 17}, "with another instanceId"),
            ("<html>a page</html>", "with a body that is not the backend's JSON"),
        ]:
            with self.subTest(body=body):
                lines, elapsed, requests, port = self.wait_for_health([(200, body)], THIS_INSTANCE, "live")
                self.assertEqual(lines[0], f"refused 200 {said}")
                sentence = "\n".join(lines[1:])
                self.assertIn(f"Another program on this Mac answered on 127.0.0.1:{port}", sentence)
                self.assertIn("your workspace was not opened", sentence)
                self.assertIn(f"lsof -nP -iTCP:{port} -sTCP:LISTEN", sentence)
                self.assertNotIn(THIS_INSTANCE, sentence)
                self.assertEqual(requests, 1)
                self.assertLess(elapsed, 15)

    def test_a_redirect_is_refused_at_once_and_never_followed(self):
        # By the wait for the server's health, and by the question about runs, which carries this start's token: a
        # URLSession that follows a redirect sends the request's own headers along.
        for status in (301, 302, 303, 307, 308):
            with self.subTest(status=status), HealthListener([(200, {"runs": []})]) as elsewhere:
                moved = (status, {}, ("Location", f"http://localhost:{elsewhere.port}/"))
                lines, elapsed, requests, port = self.wait_for_health([moved], THIS_INSTANCE, "live")
                self.assertEqual(lines[0], f"refused {status} with a redirect")
                self.assertIn(f"Another program on this Mac answered on 127.0.0.1:{port}", lines[1])
                self.assertLess(elapsed, 15)
                with HealthListener([moved]) as listener:
                    said, _ = self.run_harness("ask", str(listener.port), "fake-token", "5")
                self.assertEqual((said, listener.tokens), (str(status), ["fake-token"]))
                self.assertEqual((requests, elsewhere.requests), (1, 0))

    def test_an_answer_that_never_completes_ends_at_the_limit(self):
        # A quit waits for this answer on the main thread. One byte at a time restarts a request's own timeoutInterval.
        # 120 bytes take 30 s, so 15 tells a wait that ended from one that did not, on a busy Mac too.
        for drips in (0, 120):
            with self.subTest(drips=drips), HealthListener([(200, {})], owes=1000, drips=drips) as listener:
                asked = [str(self.executable), "ask", str(listener.port), "fake-token", "1.2"]
                said, took = subprocess.run(asked, check=True, capture_output=True, text=True, timeout=25).stdout.splitlines()
                self.assertEqual(said, "no complete answer within 1.2 s")
                self.assertGreater(float(took), 1.1)
                self.assertLess(float(took), 15)
                self.assertGreater(time.monotonic() - listener.hung_up, 0.5, "the request went on after its answer was given up on")

    def test_this_macs_proxy_settings_are_not_asked_about_the_backend(self):
        # Empty, not nil: nil means this Mac's settings, and a PAC file is asked about 127.0.0.1 too.
        self.assertEqual(self.run_harness("probe-proxies"), ["0 settings"])
        supervisor = (MACOS / "shell/Sources/LoonInspect/Supervisor.swift").read_text()
        self.assertEqual(re.findall(r"URLSession\(.*", supervisor), ["URLSession(configuration: probeConfiguration(), delegate: NoRedirects(), delegateQueue: nil)"])

    def test_the_runs_question_carries_the_token_which_is_kept_only_once_this_starts_backend_has_answered(self):
        # looninspectctl can have the question asked from the moment the app opens.
        supervisor = (MACOS / "shell/Sources/LoonInspect/Supervisor.swift").read_text()
        def body(head):
            return supervisor.split(head)[1].split("\n    }\n")[0]
        self.assertEqual(re.findall(r"^ +(?:self\.)?shellToken = \S+", supervisor, re.M), ["        self.shellToken = nil", "        shellToken = backend.shellToken"])
        self.assertLess(body("func startBackend(").index("self.shellToken = nil"), body("func startBackend(").index("try launch(process"))
        wait = body("func waitUntilHealthy(")
        self.assertLess(wait.index("try Self.waitForOwnHealth("), wait.index("throw refused.failure"))
        refused, answered = wait.split("            throw refused.failure\n        }\n")
        self.assertNotIn("shellToken", refused, "kept before the answer, or after another program's")
        self.assertIn("shellToken = backend.shellToken", answered)
        self.assertIn("/api/health answered \\(refused.status) \\(refused.answer) while", refused)
        # Without it the server answers 403, and an update would go in without the question.
        self.assertIn("Self.ask(port: port, path: InAppUpdate.runsPath, token: token, timeout: timeout)", body("func collectionRunsInProgress("))

    def test_this_starts_identity_from_an_exited_backend_is_refused(self):
        lines, _, _, _ = self.wait_for_health([(200, {"status": "ok", "instanceId": THIS_INSTANCE})], THIS_INSTANCE, "exited")
        self.assertEqual(lines[0], "failed")
        self.assertTrue(lines[1].startswith("The backend exited while starting (status 0). Its log is "), lines)

    def test_this_starts_identity_from_its_running_backend_is_accepted(self):
        lines, _, requests, _ = self.wait_for_health(
            [(200, {"status": "ok", "instanceId": THIS_INSTANCE})], THIS_INSTANCE, "live")
        self.assertEqual(lines, ["accepted"])
        self.assertEqual(requests, 1)

    def test_answers_that_are_not_200_keep_the_wait_going(self):
        # A 503 is the backend saying its database is unavailable; no identity is read from it.
        unavailable = {"status": "unavailable", "reason": "database"}
        lines, _, requests, _ = self.wait_for_health(
            [(503, unavailable), (503, unavailable), (200, {"status": "ok", "instanceId": THIS_INSTANCE})],
            THIS_INSTANCE, "live")
        self.assertEqual(lines, ["accepted"])
        self.assertEqual(requests, 3)

    def test_the_lines_shown_from_a_log_never_hold_a_claim_token(self):
        log, said = self.root / "tail.log", "First-run claim token: synthetic-secret\n"
        # Whole; and with the 64 KB that are read beginning between the words and the token, and at the line's end.
        for padding in [10, 65536 - len(" synthetic-secret\n") - len("last\n") - 1, 65536 - len("last\n") - 1]:
            log.write_text(said + "y" * padding + "\nlast\n")
            with self.subTest(padding=padding):
                shown = self.run_harness("tail", str(log), "0")
                self.assertIn("last", shown)
                self.assertNotIn("synthetic-secret", "\n".join(shown))
        # A whole line that begins exactly where the 64 KB do is kept.
        log.write_text("earlier\n" + "z" * 65535 + "\n")
        self.assertIn("z" * 65535, self.run_harness("tail", str(log), "0"))
        log.write_text("the last server's\nthis server's\n")
        self.assertEqual([line for line in self.run_harness("tail", str(log), str(len("the last server's\n"))) if line], ["this server's"])

    def test_a_server_that_keeps_crashing_is_not_started_for_ever(self):
        for crashes, answers in [
            ("0 1 2 3", "restart restart restart stop"),
            # A restart stops counting ten minutes after it was made, to the second.
            ("0 60 120 599", "restart restart restart stop"),
            ("0 60 120 600 601", "restart restart restart restart stop"),
            # A crash now and then is always answered.
            ("0 300 600 900 1200 1500", "restart restart restart restart restart restart"),
        ]:
            with self.subTest(crashes=crashes):
                self.assertEqual(self.run_harness("crash-restarts", *crashes.split()), [answers])

    def test_each_backend_start_gets_its_own_identity(self):
        result = subprocess.run(
            [str(self.executable), "instance-ids"], check=False, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        ids = result.stdout.split()
        self.assertEqual(len(set(ids)), 3, ids)
        # The shape mcp.json carries and the MCP helper accepts.
        self.assertIn(MCP_DESCRIPTOR_ID, (MACOS / "launcher/loon_mcp.py").read_text())
        for value in ids:
            self.assertRegex(value, rf"^{MCP_DESCRIPTOR_ID}$")
        # Minted inside startBackend, which the first start and every restart go through; the window
        # and mcp.json follow only the wait for that start's own answer.
        source = (MACOS / "shell/Sources/LoonInspect/Supervisor.swift").read_text()
        self.assertIn("let instanceID = Self.newInstanceID()", source.split("func startBackend(")[1].split("\n    }\n")[0])
        self.assertEqual(source.count("newInstanceID()"), 2, "minted only in startBackend")
        for caller in ["func start() throws -> Int {", "func restartBackend() throws {"]:
            body = source.split(caller)[1].split("\n    }\n")[0]
            self.assertRegex(
                body,
                r"let backend = try startBackend\(port: port, secrets: secrets\)\n\s+"
                r"try waitUntilHealthy\(port: port, backend: backend\)\n\s+"
                r"try publishMCPRuntime\(port: port, instanceID: backend\.instanceID\)",
                caller,
            )

    def test_each_backend_start_gets_its_own_shell_token_and_no_log_line_carries_it(self):
        # The proof that the question about runs comes from this shell (#1089): per start, secret, never written down.
        tokens = self.run_harness("shell-tokens")
        self.assertEqual(len(set(tokens)), 3, tokens)
        for token in tokens:
            self.assertRegex(token, r"^[0-9a-f]{64}$")
        sources = MACOS / "shell/Sources/LoonInspect"
        supervisor = (sources / "Supervisor.swift").read_text()
        self.assertIn("let instanceID = Self.newInstanceID(), shellToken = Self.newShellToken()",
                      supervisor.split("func startBackend(")[1].split("\n    }\n")[0])
        self.assertEqual(supervisor.count("newShellToken()"), 2, "minted only in startBackend")
        for line in supervisor.splitlines():
            if "shellToken" in line:
                self.assertNotRegex(line, r"log\.|print\(|\.write\(|arguments", line.strip())
        others = [path.name for path in sources.glob("*.swift") if re.search(r"\bshellToken\b", path.read_text())]
        self.assertEqual(others, ["Supervisor.swift"], "only the supervisor holds it")

    def test_the_servers_answer_about_runs_is_read_and_each_failure_named(self):
        run = {"jobId": "0193", "connectionName": "Jamf Production", "lockClass": "device_sweep", "startedAt": "2026-12-10T04:00:00Z"}
        catalog = run | {"jobId": "0194", "connectionName": "", "lockClass": "catalog"}
        for status, body, said in [
            ("200", {"runs": [run, catalog]}, ["run: the device sweep on Jamf Production (job 0193, since 2026-12-10T04:00:00Z)",
                                               "run: the catalog refresh (job 0194, since 2026-12-10T04:00:00Z)"]),
            ("200", {"runs": []}, ["none"]),
            ("403", {"detail": "Only LoonInspect.app's own shell asks this."},
             ["no answer: the local server answered 403: Only LoonInspect.app's own shell asks this.; backend.log says why"]),
            ("-", "", ["no answer: the local server did not answer (The request timed out.)"]),
            ("200", "<html>a page</html>", ["no answer: the local server's answer is not the list of runs this version of the shell reads"]),
            ("200", {"runs": [run | {"jobId": None}]}, ["no answer: the local server's answer is not the list of runs this version of the shell reads"]),
        ]:
            with self.subTest(status=status, body=body):
                text = body if isinstance(body, str) else json.dumps(body)
                self.assertEqual(self.run_harness("runs-answer", status, text, "The request timed out."), said)

    def test_the_question_says_the_findings_sentence_and_what_after_this_run_does(self):
        ruled = ("A collection run is in progress on Jamf Production. Updating now stops it. What it has already written is "
                 "kept, and it runs again on its schedule.")
        reopens = " After This Run waits until no collection run is in progress; then LoonInspect installs 1.6.1 (10601.80.1) and reopens."
        quits = (" After This Run waits until no collection run is in progress; then LoonInspect quits, and 1.6.1 (10601.80.1) "
                 "is installed as it quits.")
        plural = "Updating now stops them. What they have already written is kept, and they run again on their schedules."
        for relaunches, runs, said in [
            ("true", ["Jamf Production=device_sweep"], ["A collection run is in progress", ruled + reopens]),
            ("false", ["Jamf Production=catalog"], ["A collection run is in progress", ruled + quits]),
            ("true", ["Jamf Production=device_sweep", "Jamf Production=catalog"],
             ["2 collection runs are in progress", f"2 collection runs are in progress on Jamf Production. {plural}{reopens}"]),
            ("true", ["A=device_sweep", "B=catalog"], ["2 collection runs are in progress", f"2 collection runs are in progress on A and B. {plural}{reopens}"]),
            ("true", [f"{name}=device_sweep" for name in "ABCDE"],
             ["5 collection runs are in progress", f"5 collection runs are in progress on A, B, C and 2 more. {plural}{reopens}"]),
            # A name the server could not give: the sentence without its "on".
            ("true", ["=device_sweep"], ["A collection run is in progress", "A collection run is in progress. Updating now stops it. "
                                         "What it has already written is kept, and it runs again on its schedule." + reopens]),
        ]:
            with self.subTest(runs=runs):
                self.assertEqual(self.run_harness("run-question", relaunches, *runs), said)


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"), "requires macOS and swiftc")
class SupervisorStopTests(unittest.TestCase):
    def test_what_a_quit_waits_for_in_the_middle_of_a_restart_or_a_start(self):
        # From here, so run-shell-tests.sh and CI run it, and in a process of its own: it constructs a real Supervisor (#1335).
        result = subprocess.run([sys.executable, str(MACOS / "tests/test_supervisor_stop.py")],
                                check=False, capture_output=True, text=True, timeout=900)
        self.assertEqual(result.returncode, 0, f"test_supervisor_stop.py failed:\n{result.stdout}{result.stderr}")


class WindowOrderTests(unittest.TestCase):
    def test_an_update_asks_at_the_quit_and_not_at_the_menu_item(self):
        # One path (#1089): every route to an install passes the quit, and the page's action (issue 1088) will open the
        # same flow as the menu item, so the question is in applicationShouldTerminate, before the stop, and never in
        # the item's handler. macos/tests/window/run.py holds what it shows and what each answer does.
        source = (MACOS / "shell/Sources/LoonInspect/AppDelegate.swift").read_text()
        quit = source.split("func applicationShouldTerminate(")[1].split("\n    }\n")[0]
        self.assertLess(quit.index("if asksBeforeInstalling() { return .terminateCancel }"), quit.index("quitting = true"))
        item = source.split("@objc private func checkForUpdates() {")[1].split("\n    }\n")[0]
        for asking in ["asksBeforeInstalling", "collectionRunsInProgress", "waitingToInstall"]:
            self.assertNotIn(asking, item)
        self.assertEqual(source.count("collectionRunsInProgress("), 2, "asked at the quit and by After This Run's wait")

    def test_the_quit_asks_from_ready_to_install_and_not_from_the_unpacking(self):
        # Sparkle 2.10.1's installer exits, installing nothing, when the app goes away before it has unpacked and checked
        # the download (Autoupdate/AppInstaller.m, _willCompleteInstallation). So a quit installs from Ready to Install:
        # showReady, or willInstallUpdateOnQuit when Sparkle downloaded on its own. The window harness fakes the updater.
        source = (MACOS / "shell/Sources/LoonInspect/SparkleUpdater.swift").read_text()
        def body(head):
            return source.split(head)[1].split("\n    }\n")[0]
        self.assertIn("installsAtTheQuit(found)", body("func showReady(toInstallAndRelaunch"))
        self.assertIn("installsAtTheQuit(Self.build(item))", body("willInstallUpdateOnQuit item: SUAppcastItem"))
        self.assertNotIn("installsAtTheQuit", body("func showDownloadDidStartExtractingUpdate()"))
        self.assertEqual(source.count("installsAtTheQuit("), 3, "declared once, and called at Ready to Install alone")

    def test_a_profile_that_manages_updates_is_read_before_the_updater_each_request_and_the_quit(self):
        # #1115: read before the updater starts, which it then never does; again before any check a person asks for; and
        # at the quit before an update waiting for it is asked about or installed. Only ManagedSettings.swift reads the
        # profile's domain, so a later managed key is one more entry there.
        source = (MACOS / "shell/Sources/LoonInspect/AppDelegate.swift").read_text()
        def body(head):
            return source.split(head)[1].split("\n    }\n")[0]
        launch = body("func applicationDidFinishLaunching(")
        self.assertLess(launch.index("supervisor.managedSettings()"), launch.index("updater.start(ui: self)"))
        self.assertIn("if updatesManaged {\n            self.supervisor.log.info(updatesByAdministrator.map("
                      "InAppUpdate.administratorOffLine) ?? InAppUpdate.managedOffLine)\n        } else {\n"
                      "            updater.start(ui: self)", launch)
        # Every reading the app acts on includes whether only an administrator can replace this copy (#1115): the
        # supervisor's, which the launch, each request and the quit read, and the updater's own default, which main.swift
        # leaves in place and which Sparkle's found update, Ready to Install and Install and Relaunch read.
        settings = (MACOS / "shell/Sources/LoonInspect/ManagedSettings.swift").read_text()
        self.assertIn("static func system() -> Settings { read(SystemManagedPreferences.read, copy: { AppCopy.administrator() }) }",
                      settings)
        supervisor = (MACOS / "shell/Sources/LoonInspect/Supervisor.swift").read_text()
        self.assertIn("func managedSettings() -> ManagedSettings.Settings { ManagedSettings.system() }", supervisor)
        sparkle = (MACOS / "shell/Sources/LoonInspect/SparkleUpdater.swift").read_text()
        self.assertIn("managed: @escaping () -> Bool = { ManagedSettings.system().updatesManaged },", sparkle)
        self.assertIn("SparkleUpdater(log: supervisor.log)", (MACOS / "shell/Sources/LoonInspect/main.swift").read_text())
        app = MACOS / "shell/Sources/LoonInspect"
        reads = sorted(path.name for path in app.glob("*.swift") if "ManagedSettings.read(" in path.read_text())
        self.assertEqual(reads, [], "no reading of the profile alone is left in the app")
        item = body("@objc private func checkForUpdates() {")
        self.assertLess(item.index("if manageUpdates() {"), item.index("updater.checkForUpdates()"))
        quit = body("func applicationShouldTerminate(")
        self.assertLess(quit.index("manageUpdates(atQuit: true)"), quit.index("if asksBeforeInstalling() { return .terminateCancel }"))
        self.assertIn("let canUpdate = updaterRuns && !updatesManaged", body("private func handClaimTokenToWindow("))
        self.assertIn("if updaterRuns {", body("private func buildWindow() {"))
        sources = MACOS / "shell/Sources/LoonInspect"
        readers = sorted(path.name for path in sources.glob("*.swift") if "CFPreferencesAppValueIsForced" in path.read_text())
        self.assertEqual(readers, ["ManagedSettings.swift"])

    def test_sparkle_is_answered_through_the_managed_answers(self):
        # Install found while updates are managed downloads nothing, and Ready to Install's one answer is held, so a profile
        # can cancel the update before the quit installs it.
        source = (MACOS / "shell/Sources/LoonInspect/SparkleUpdater.swift").read_text()
        def body(head):
            return source.split(head)[1].split("\n    }\n")[0]
        self.assertIn("InAppUpdate.foundAnswer(", body("func showUpdateFound(with appcastItem"))
        ready = body("func showReady(toInstallAndRelaunch")
        self.assertLess(ready.index("readyReply = reply"), ready.index("standard.showReady(toInstallAndRelaunch:"))
        self.assertIn("standard.showReady(toInstallAndRelaunch: { [weak self] choice in self?.answerReady(choice) })", ready)
        self.assertIn("InAppUpdate.readyAnswer(", body("private func answerReady("))
        self.assertIn("InAppUpdate.dropped(waitingToInstall, answerOpen: driver?.readyAnswerOpen == true)",
                      body("func dropWaitingInstall()"))

    def test_the_window_lets_go_of_its_page_before_the_server_stops(self):
        # macos/tests/window/run.py shows it in WebKit on a Mac with a window session; this holds the
        # order where there is none. A page left loaded keeps asking the port, which is free once the
        # backend stops, with its sign-in.
        source = (MACOS / "shell/Sources/LoonInspect/AppDelegate.swift").read_text()
        for caller, call in [
            ("private func restartServer(", "supervisor.restartBackend()"),
            ("private func stopServices(", "supervisor.stop()"),
        ]:
            with self.subTest(caller=caller):
                body = source.split(caller)[1].split("\n    }\n")[0]
                self.assertIn("blankWindow {", body)
                self.assertLess(body.index("blankWindow {"), body.index(call))


FEED = "https://github.com/LoonSecIO/LoonInspect/releases/latest/download/appcast.xml"
class SaidBeforeSentTests(unittest.TestCase):
    def test_the_update_check_page_and_the_help_guide_say_what_check_for_updates_sends(self):
        # #819's rule: a request is described before it is sent. The frontend's UpdatesBlock test holds Settings › Support.
        for name, text in [("docs/update-check.md", (MACOS.parent / "docs/update-check.md").read_text()),
                           ("the Help guide", (MACOS / "shell/Sources/LoonInspect/MacGuideWindow.swift").read_text())]:
            with self.subTest(surface=name):
                said = " ".join(text.split())
                for words in ["github.com", "release-assets.githubusercontent.com",
                              "User-Agent: LoonInspect/<version> Sparkle/<version>", "Accept-Language", "Check for Updates Daily"]:
                    self.assertIn(words, said)
                self.assertRegex(said, r"(only a person sends|Only your choice sends it)")

    def test_each_says_github_sets_its_own_cookies(self):
        # The feed's first answer from github.com sets _gh_sess, and _octo and logged_in for a year, and Sparkle's
        # downloader (URLSession's default configuration) keeps them and sends them back with each later request.
        for name, path, words in [
            ("docs/update-check.md", MACOS.parent / "docs/update-check.md", "(`_gh_sess`, and `_octo` and `logged_in`, which last a year)"),
            ("docs/macos-app.md", MACOS.parent / "docs/macos-app.md", "(`_gh_sess`, and `_octo` and `logged_in`, which last a year)"),
            ("the Help guide", MACOS / "shell/Sources/LoonInspect/MacGuideWindow.swift",
             "github.com sets cookies of its own, two of them for a year"),
        ]:
            with self.subTest(surface=name):
                said = " ".join(path.read_text().split())
                self.assertIn(words, said)
                self.assertNotRegex(said, r"no query string, no cookie|no cookie (and|or) (no )?identifier")


THIS_INSTANCE = "6F0D2A4E-8B1C-4D3E-9A7F-2C5B8E1D4A60"
EARLIER_INSTANCE = "0B9E3C7A-5D2F-4E1A-8C6B-7F4A1D2E3B95"
# loon_mcp.read_runtime's check of a descriptor's instance_id.
MCP_DESCRIPTOR_ID = r"[a-fA-F0-9-]{36}"


class HealthListener:
    """A loopback HTTP listener on an ephemeral port that answers every request with the next of
    `answers` (status, JSON object or text, then any more headers), repeating the last. One that `owes`
    bytes never completes: it promises that many more, sends `drips` of them a quarter of a second
    apart, and holds the connection until the shell closes it, at `hung_up`. `tokens` has what each
    request carried as the shell's token. Stands where another program or the backend would answer on
    the shell's port; nothing else is listening or reached."""

    def __init__(self, answers, owes=0, drips=0):
        self.answers = list(answers)
        self.closing = threading.Event()
        self.hung_up = float("inf")
        self.requests = 0
        self.tokens = []
        listener = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                status, body, *headers = listener.answers[min(listener.requests, len(listener.answers) - 1)]
                listener.requests += 1
                listener.tokens.append(self.headers.get("X-LoonInspect-Shell-Token"))
                data = (json.dumps(body) if isinstance(body, dict) else body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json" if isinstance(body, dict) else "text/html")
                self.send_header("Content-Length", str(len(data) + owes))
                for name, value in headers:
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(data)
                for _ in range(drips):
                    if listener.closing.wait(0.25):
                        break
                    try:
                        self.wfile.write(b" ")
                    except OSError:  # the shell has hung up
                        break
                if owes:
                    with contextlib.suppress(OSError):
                        self.rfile.read(1)  # nothing comes: it ends with the connection
                    listener.hung_up = time.monotonic()

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.closing.set()
        self.server.shutdown()
        self.server.server_close()


# What the backend is told with the choice on, for the harness's port, paths and secrets.
BACKEND_ENVIRONMENT = {
    "LOONINSPECT_INSTANCE_ID": "shell-generated-instance",
    "LOONINSPECT_SHELL_TOKEN": "shell-generated-token",
    "DATABASE_MODE": "bundled",
    "DATABASE_URL": "postgresql+asyncpg://looninspect_app:password@/looninspect?host=/socket",
    "ENCRYPTION_KEY": "key",
    "HOST": "127.0.0.1",
    "INSTANCE_KIND": "mac-app",
    "LANG": "en_US.UTF-8",
    "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
    "PORT": "49152",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONNOUSERSITE": "1",
    "PYTHONPATH": "/Resources/backend",
    "PYTHONUNBUFFERED": "1",
    "SECURE_COOKIES": "false",
    "TLS_MODE": "off",
    "UPDATE_CHECK": "true",
}


class WatchdogTests(unittest.TestCase):
    def setUp(self):
        LAUNCHER._shell_gone.clear()
        self.addCleanup(LAUNCHER._shell_gone.clear)

    def test_main_uses_shell_pid_even_when_already_reparented(self):
        serve = types.ModuleType("app.serve")
        serve.main = mock.Mock(return_value=0)
        with (
            mock.patch.dict(os.environ, {"LOON_SHELL_PID": "4321"}),
            mock.patch.dict(
                sys.modules, {"app": types.ModuleType("app"), "app.serve": serve}
            ),
            mock.patch.object(LAUNCHER.os, "getppid", return_value=1),
            mock.patch.object(LAUNCHER.signal, "signal"),
            mock.patch.object(LAUNCHER.threading, "Thread") as thread,
        ):
            self.assertEqual(LAUNCHER.main(), 0)
        self.assertEqual(thread.call_args.kwargs["args"], (4321,))
        thread.return_value.start.assert_called_once_with()
        serve.main.assert_called_once_with(None)

    def test_the_backend_serves_on_the_shells_socket_and_hands_it_to_no_program(self):
        ask = ("import os, sys, types; sys.path.insert(0, sys.argv[1]); import loon_backend; serve = types.ModuleType('app.serve'); "
               "serve.main = lambda held: print(held.getsockname()[1], os.path.samestat(os.fstat(0), os.stat('/dev/null')), "
               "os.get_inheritable(held.fileno())); sys.modules.update({'app': types.ModuleType('app'), 'app.serve': serve}); loon_backend.main()")
        with socket.create_server(("127.0.0.1", 0)) as held:
            said = subprocess.run([sys.executable, "-B", "-c", ask, str(MACOS / "launcher")], stdin=held, capture_output=True, text=True,
                                  env={**os.environ, "LOON_SHELL_LISTENER": "stdin"}, check=True, timeout=30).stdout.split()
            self.assertEqual(said, [str(held.getsockname()[1]), "True", "False"])

    def test_watchdog_stops_children_when_parent_was_already_lost(self):
        self.check_watchdog([1], [LAUNCHER.GRACE_SECONDS])

    def test_watchdog_still_waits_while_expected_shell_is_alive(self):
        self.check_watchdog([4321, 4321, 1], [1, 1, LAUNCHER.GRACE_SECONDS])

    def check_watchdog(self, parents, sleeps):
        # Every signal/exit is mocked; this test never signals a real process or sleeps.
        with (
            mock.patch.object(LAUNCHER.os, "getppid", side_effect=parents),
            mock.patch.object(LAUNCHER.os, "getpid", return_value=5678),
            mock.patch.object(LAUNCHER.os, "kill") as kill,
            mock.patch.object(LAUNCHER.time, "sleep") as sleep,
            mock.patch.object(LAUNCHER, "_stop_postgres") as stop,
            mock.patch.object(LAUNCHER.os, "_exit") as exit_process,
        ):
            LAUNCHER._watch(4321)
        self.assertTrue(LAUNCHER._shell_gone.is_set())
        kill.assert_called_once_with(5678, signal.SIGTERM)
        self.assertEqual(sleep.call_args_list, [mock.call(value) for value in sleeps])
        stop.assert_called_once_with()
        exit_process.assert_called_once_with(1)

    def test_postgres_cleanup_never_signals_a_newer_database_process(self):
        with tempfile.TemporaryDirectory(
            prefix="looninspect-watchdog-tests-"
        ) as directory:
            (Path(directory) / "postmaster.pid").write_text("8765\n")
            with (
                mock.patch.dict(
                    os.environ,
                    {"LOON_SHELL_PGDATA": directory, "LOON_SHELL_POSTGRES_PID": "4321"},
                ),
                mock.patch.object(LAUNCHER.os, "kill") as kill,
            ):
                LAUNCHER._stop_postgres()
            kill.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
