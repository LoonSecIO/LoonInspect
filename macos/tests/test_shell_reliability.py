"""Check shell recovery helpers, and the environment the shell gives the backend, without
launching the app, accessing the Keychain or writing the app's preferences.

Run with python3 macos/tests/test_shell_reliability.py. Swift checks require macOS and
Xcode's compiler. They compile the real shell sources into an isolated test executable;
all files live in a temporary directory, and Supervisor is never instantiated.
"""

import importlib.util
import json
import os
import shutil
import signal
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
        checksDaily: Supervisor.checksForUpdatesDaily(in: defaults), instanceID: "shell-generated-instance")
    print(String(decoding: try JSONSerialization.data(withJSONObject: env, options: .sortedKeys), as: UTF8.self))
case "in-app-update-off":
    // Each argument is KEY=value, an entry of a bundle's Info.plist; the last names the embedded Sparkle.
    let entries = CommandLine.arguments.dropFirst(3).map { $0.split(separator: "=", maxSplits: 1, omittingEmptySubsequences: false).map(String.init) }
    print(InAppUpdate.offLine(Dictionary(uniqueKeysWithValues: entries.map { ($0[0], $0[1]) }), sparkle: CommandLine.arguments[2]))
case "mcp-validate":
    print(MCPCommand.validProfile(CommandLine.arguments[2]))
    print(MCPCommand.validToken(CommandLine.arguments[3]))
case "instance-ids":
    for _ in 0..<3 { print(Supervisor.newInstanceID()) }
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
            backend: Supervisor.BackendStart(process: child, instanceID: CommandLine.arguments[3]),
            seconds: Double(CommandLine.arguments[5])!, logURL: URL(fileURLWithPath: CommandLine.arguments[6]))
        print("accepted")
    } catch let refused as Supervisor.HealthRefusal {
        print("refused \(refused.answer)")
        print(refused.failure)
    } catch {
        print("failed")
        print(error)
    }
    if child.isRunning { child.terminate(); child.waitUntilExit() }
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
                "swiftc",
                "-module-cache-path",
                str(cls.root / "module-cache"),
                str(sources / "Tools.swift"),
                str(sources / "Supervisor.swift"),
                str(sources / "MCPCommand.swift"),
                str(sources / "InAppUpdating.swift"),
                str(harness),
                "-o",
                str(cls.executable),
            ],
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
                 "LOONINSPECT_INSTANCE_ID=untrusted-inherited-instance"],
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
        watchdog = ["LOON_SHELL_PGDATA", "LOON_SHELL_PID", "LOON_SHELL_POSTGRES_PID"]
        self.assertEqual(added, watchdog, "set it in backendEnvironment, which the environment test reads")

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
            ([feed, key], "and this version of LoonInspect has no way to ask the feed, so the updater was not started."),
        ]
        for info, why in cases:
            with self.subTest(info=info):
                result = subprocess.run(
                    [str(self.executable), "in-app-update-off", "2.10.1", *info],
                    check=False, capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                line = result.stdout.strip()
                self.assertTrue(line.startswith("in-app update: off. This build"), line)
                self.assertIn(why, line)
                self.assertIn(by_hand, line)
                self.assertTrue(line.endswith("Sparkle 2.10.1 is in the bundle and is not running."), line)

    def test_this_version_embeds_sparkle_and_never_starts_it(self):
        sources = MACOS / "shell/Sources/LoonInspect"
        importers = sorted(path.name for path in sources.glob("*.swift") if "import Sparkle" in path.read_text())
        self.assertEqual(importers, ["SparkleUpdater.swift"], "only SparkleUpdater.swift imports Sparkle")
        updater = (sources / "SparkleUpdater.swift").read_text()
        code = "\n".join(line for line in updater.splitlines() if not line.strip().startswith("//"))
        # The updater is off until the menu flow is built (#1087): nothing here may make one.
        for starts_sparkle in ["SPUUpdater(", "SPUStandardUpdaterController(", "SPUStandardUserDriver(", ".start()"]:
            self.assertNotIn(starts_sparkle, code)
        self.assertIn("log.info(InAppUpdate.offLine(", code)
        # Nothing stamps a feed or a key into the bundle either, in the plist or at build time.
        for stamped in ["shell/Info.plist", "scripts/build-app.sh"]:
            text = (MACOS / stamped).read_text()
            self.assertNotIn("SUFeedURL", text, stamped)
            self.assertNotIn("SUPublicEDKey", text, stamped)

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
        return result.stdout.splitlines(), elapsed, listener.requests, listener.port

    def test_health_from_another_program_is_refused_at_once(self):
        # The port is free until the backend binds it; whatever answers there without this start's
        # identity is not handed the window or mcp.json, and the wait does not run on to its deadline.
        for body, said in [
            ({"status": "ok"}, "with no instanceId"),
            ({"status": "ok", "instanceId": EARLIER_INSTANCE}, "with another instanceId"),
            ({"status": "ok", "instanceId": 17}, "with another instanceId"),
            ("<html>a page</html>", "with a body that is not the backend's JSON"),
        ]:
            with self.subTest(body=body):
                lines, elapsed, requests, port = self.wait_for_health([(200, body)], THIS_INSTANCE, "live")
                self.assertEqual(lines[0], f"refused {said}")
                sentence = "\n".join(lines[1:])
                self.assertIn(f"Another program on this Mac answered on 127.0.0.1:{port}", sentence)
                self.assertIn("your workspace was not opened", sentence)
                self.assertIn(f"lsof -nP -iTCP:{port} -sTCP:LISTEN", sentence)
                self.assertNotIn(THIS_INSTANCE, sentence)
                self.assertEqual(requests, 1)
                self.assertLess(elapsed, 15)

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


class WindowOrderTests(unittest.TestCase):
    def test_the_window_lets_go_of_its_page_before_the_server_stops(self):
        # macos/tests/window/run.py shows it in WebKit on a Mac with a window session; this holds the
        # order where there is none. A page left loaded keeps asking the port, which is free once the
        # backend stops, with its sign-in.
        source = (MACOS / "shell/Sources/LoonInspect/AppDelegate.swift").read_text()
        for caller, call in [
            ("private func applyUpdateCheckChoice() {", "supervisor.restartBackend()"),
            ("private func stopServices(", "supervisor.stop()"),
        ]:
            with self.subTest(caller=caller):
                body = source.split(caller)[1].split("\n    }\n")[0]
                self.assertIn("blankWindow {", body)
                self.assertLess(body.index("blankWindow {"), body.index(call))


THIS_INSTANCE = "6F0D2A4E-8B1C-4D3E-9A7F-2C5B8E1D4A60"
EARLIER_INSTANCE = "0B9E3C7A-5D2F-4E1A-8C6B-7F4A1D2E3B95"
# loon_mcp.read_runtime's check of a descriptor's instance_id.
MCP_DESCRIPTOR_ID = r"[a-fA-F0-9-]{36}"


class HealthListener:
    """A loopback HTTP listener on an ephemeral port that answers every request with the next of
    `answers` (status, JSON object or text), repeating the last. Stands where another program or
    the backend would answer on the shell's port; nothing else is listening or reached."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.requests = 0
        listener = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                status, body = listener.answers[min(listener.requests, len(listener.answers) - 1)]
                listener.requests += 1
                data = (json.dumps(body) if isinstance(body, dict) else body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json" if isinstance(body, dict) else "text/html")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


# What the backend is told with the choice on, for the harness's port, paths and secrets.
BACKEND_ENVIRONMENT = {
    "LOONINSPECT_INSTANCE_ID": "shell-generated-instance",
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
        serve.main.assert_called_once_with()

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
