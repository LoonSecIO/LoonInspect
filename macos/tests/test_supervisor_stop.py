"""What Supervisor.stop() waits for and lets go of, when it arrives in the middle of something (#1335), and what the
shell does about a backend that crashes.

The real Supervisor.swift is compiled with a test extension appended to a temporary copy, since the state these
orders turn on is private, and driven against shell scripts in place of the backend, pg_ctl and Python. start() is
never called: it reads the login keychain. A Supervisor opens the live data folder unless CFFIXED_USER_HOME moves it,
so the program checks first that macOS answers with the temporary home, and constructs nothing if it does not.
Each order is forced by files the scripts write and wait for.

Run with python3 macos/tests/test_supervisor_stop.py. run-shell-tests.sh runs it through test_shell_reliability.py.
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from shell_build import MACOS, environment, language_mode

SOURCES = MACOS / "shell/Sources/LoonInspect"

# Appended to the copy of Supervisor.swift: an extension in the same file reads its private members.
EXTENSION = r"""
extension Supervisor {
    /// The folders start() has made by the time it takes the instance lock. Not prepareDirectories() itself: for a home
    /// with a path as long as this one, it makes a folder outside the home too.
    func beginStart() throws {
        for dir in [support, runDir, logDir] { try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true) }
    }
    /// The step start() takes next, called where a quit has come first.
    func continueStart() throws { try takeInstanceLock() }
    func openPort() throws { _ = try choosePort() }
    /// The lock held and a database up, as stop() finds them.
    func holdData() throws {
        try beginStart()
        try takeInstanceLock()
        try FileManager.default.createDirectory(at: pgdata, withIntermediateDirectories: true)
        try "1\n".write(to: pgdata.appendingPathComponent("postmaster.pid"), atomically: true, encoding: .utf8)
    }
    /// A running instance: the lock held, `process` its backend, a database up.
    func run(backend process: Process) throws {
        try holdData()
        lock.lock()
        secrets = Secrets(encryptionKey: "synthetic", appPassword: "synthetic", superuserPassword: "")
        lock.unlock()
        _ = try choosePort()  // nothing answers there
        try take(backend: process)
    }
    /// The end of start(), after its keychain and its database: a backend of its own on a free port, answering as itself.
    func bringUp() throws {
        try holdData()
        let port = try choosePort()
        try waitUntilHealthy(port: port, backend: startBackend(
            port: port, secrets: Secrets(encryptionKey: "synthetic", appPassword: "synthetic", superuserPassword: "")))
    }
    var backendPID: Int32 { lock.lock(); defer { lock.unlock() }; return backend?.processIdentifier ?? 0 }
    /// Starts `process` and holds it as the backend, as startBackend does.
    func take(backend process: Process) throws { try launch(process, name: "backend") { $0.backend = $1 } }
}
"""

HARNESS = r"""
import Foundation

signal(SIGPIPE, SIG_IGN)
func real(_ path: String) -> String? {
    guard let found = realpath(path, nil) else { return nil }
    defer { free(found) }
    return String(cString: found)
}
guard let given = ProcessInfo.processInfo.environment["CFFIXED_USER_HOME"], let home = real(given), CommandLine.arguments.count == 2,
      let root = real(Bundle.main.resourceURL!.path), home.hasPrefix(root + "/"),
      let support = real(FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].path),
      support.hasPrefix(home + "/") else {
    print("the data folder is not in the temporary home; nothing was constructed")
    exit(1)
}

func path(_ name: String) -> String { root + "/" + name }
func exists(_ name: String) -> Bool { FileManager.default.fileExists(atPath: path(name)) }
@Sendable func said(_ line: String) { print(line); fflush(stdout) }
/// Whether another launch could take the instance lock now, asked the way takeInstanceLock asks.
@Sendable func lockIsFree(_ supervisor: Supervisor) -> Bool {
    let fd = open(supervisor.runDir.appendingPathComponent("shell.lock").path, O_RDWR | O_CLOEXEC)
    guard fd >= 0 else { return true }
    defer { close(fd) }
    return flock(fd, LOCK_EX | LOCK_NB) == 0
}
func waitFor(_ seconds: Double, _ happened: () -> Bool) -> Bool {
    let deadline = Date().addingTimeInterval(seconds)
    while !happened() {
        guard Date() < deadline else { return false }
        usleep(10_000)
    }
    return true
}
/// A backend.sh that writes its files under `name`, and exits only once letExit(name) says so.
func backend(_ name: String) -> Process {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: "/bin/sh")
    process.arguments = [path("backend.sh"), name]
    return process
}
func letExit(_ name: String) { FileManager.default.createFile(atPath: path("\(name)-may-exit"), contents: nil) }

let supervisor = Supervisor()
supervisor.onUnexpectedExit = { said("reported as a crash: " + $0) }
let crashed = DispatchSemaphore(value: 0)
/// The running backend ends by a signal it cannot answer. Not one of a crash's own, such as SIGSEGV: macOS files a crash
/// report for each of those.
func crashBackend() {
    kill(supervisor.backendPID, SIGKILL)
    if crashed.wait(timeout: .now() + 30) == .timedOut { said("no crash was reported") }
}
/// A socket of another program's, and what `call` (bind or connect) answers for it on the shell's port.
func other(_ call: (Int32, UnsafePointer<sockaddr>?, socklen_t) -> Int32) -> (fd: Int32, done: Bool) {
    let fd = socket(AF_INET, SOCK_STREAM, 0)
    var yes: Int32 = 1
    for option in [SO_REUSEADDR, SO_REUSEPORT] { setsockopt(fd, SOL_SOCKET, option, &yes, 4) }
    var address = sockaddr_in()
    address.sin_family = sa_family_t(AF_INET)
    address.sin_port = in_port_t(UInt16(supervisor.port!).bigEndian)
    address.sin_addr.s_addr = inet_addr("127.0.0.1")
    return (fd, withUnsafePointer(to: &address) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { call(fd, $0, 16) } } == 0)
}
/// Whether another program could listen on the port now.
func portIsFree() -> Bool { let (fd, bound) = other(bind); close(fd); return bound }
/// Sends a request and does not wait for its answer.
func ask(_ name: String) {
    let (fd, connected) = other(connect), request = "GET /\(name) HTTP/1.0\r\n\r\n"
    if !connected || write(fd, request, request.utf8.count) != request.utf8.count { said("\(name) was not sent") }
}
let old = backend("old"), restarted = DispatchSemaphore(value: 0), stopped = DispatchSemaphore(value: 0)
/// A running instance in the middle of a restart: `old` was asked to stop, so restartBackend has let go of it, and
/// waits for it to exit.
func restartOld() throws {
    try supervisor.run(backend: old)
    guard waitFor(30, { exists("old-ready") }) else { fatalError("the old backend did not start") }
    DispatchQueue.global().async {
        do { try supervisor.restartBackend(); said("restart: done") } catch { said("restart: \(error)") }
        restarted.signal()
    }
    guard waitFor(30, { exists("old-asked-1") }) else { fatalError("restartBackend never asked the old backend to stop") }
}

switch CommandLine.arguments[1] {
case "quit-during-restart":
    try restartOld()
    DispatchQueue.global().async {
        supervisor.stop()
        said("stop returned: old backend \(old.isRunning ? "running" : "gone"), instance lock \(lockIsFree(supervisor) ? "free" : "held")")
        stopped.signal()
    }
    // The old backend exits only when told to: once stop() has gone past it, or after stop() has waited on it this long.
    _ = waitFor(5, { exists("pg_ctl-called") })
    if exists("pg_ctl-called") { stopped.wait(); stopped.signal() }
    // Meanwhile the supervisor still answers: a wait that held its lock would stop here until SIGKILL ended the old backend.
    _ = supervisor.isStopping
    letExit("old")
    stopped.wait()
    restarted.wait()
case "quit-with-two":
    // What is left when a restart has gone on without an old backend that even SIGKILL did not end: that one and a new one.
    try restartOld()
    try supervisor.take(backend: backend("new"))
    guard waitFor(30, { exists("new-ready") }) else { fatalError("the new backend did not start") }
    DispatchQueue.global().async { supervisor.stop(); stopped.signal() }
    // The restart asked the old one the first time. Neither exits before it is let.
    let both = waitFor(10, { exists("old-asked-2") && exists("new-asked-1") })
    said("stop asked both before either exited: \(both)")
    letExit("old")
    letExit("new")
    stopped.wait()
    restarted.wait()
case "restart":
    // The old backend's exit was asked for: no crash is reported for it, whatever still holds it meanwhile.
    try restartOld()
    let handled = DispatchSemaphore(value: 0), handler = old.terminationHandler
    old.terminationHandler = { handler?($0); handled.signal() }
    letExit("old")
    handled.wait()
    restarted.wait()
    supervisor.stop()
case "quit-before-the-lock":
    // Quit arrives while start() is between its folders and the lock, and stop() is over before start() goes on.
    try supervisor.beginStart()
    supervisor.stop()
    do { try supervisor.continueStart(); said("start went on") } catch { said("start: \(error)") }
    do { try supervisor.openPort(); said("the port was opened") } catch { said("port: \(error)") }
    said("instance lock \(lockIsFree(supervisor) ? "free" : "held")")
case "crash":
    supervisor.onBackendCrash = { said("restart owed"); crashed.signal() }
    try supervisor.bringUp()
    for _ in 0..<2 {
        let before = supervisor.backendPID
        said("up: \(supervisor.backendExit ?? "no exit")")
        crashBackend()
        said("down: \(supervisor.backendExit ?? "no exit")")
        said("the port is \(portIsFree() ? "free" : "held")")
        ask("sent-while-down")
        try supervisor.restartBackend()
        said("another process: \(supervisor.backendPID != before)")
    }
    supervisor.stop()
    said("after the quit the lock is \(lockIsFree(supervisor) ? "free" : "held"), the port \(portIsFree() ? "free" : "held")")
case "crash-with-no-window":
    supervisor.onUnexpectedExit = { said($0); crashed.signal() }
    try supervisor.bringUp()
    crashBackend()
    supervisor.stop()
case "crash-while-starting":
    // The restart's backend ends before it has answered: a start that failed, which no further restart is owed for.
    supervisor.onBackendCrash = { said("restart owed"); crashed.signal() }
    try supervisor.bringUp()
    crashBackend()
    try FileManager.default.removeItem(atPath: path("server.py"))
    do { try supervisor.restartBackend() } catch { said("restart: \(error)") }
    supervisor.stop()
default:
    fatalError("Unknown harness operation")
}
"""

SCRIPTS = {
    # A backend that drains: it notes each SIGTERM, and exits once it is let, or once the program that started it is gone.
    "backend.sh": """
asked=0
trap 'asked=$((asked + 1)); : > "$root/$1-asked-$asked"' TERM
echo $$ > "$root/$1.pid"
: > "$root/$1-ready"
while kill -0 $PPID 2>/dev/null && [ ! -e "$root/$1-may-exit" ]; do sleep 0.05; done
exit 3
""",
    # pg_ctl, which says which of the backends that hold connections are still there.
    "postgres/bin/pg_ctl": """
running=
for pid in "$root"/*.pid; do
    if kill -0 "$(cat "$pid")" 2>/dev/null; then running="$running $(basename "$pid" .pid)"; fi
done
echo "pg_ctl $1, backends running:${running:- none}" >> "$root/pg_ctl-said"
rm -f "$3/postmaster.pid"
: > "$root/pg_ctl-called"
""",
    # What a start starts: a server that answers /api/health as the backend does, where the order has one, and otherwise
    # a program that ends at once.
    "python/bin/python3": f"""
if [ -e "$root/server.py" ]; then echo $$ > "$root/$$.pid"; exec '{sys.executable}' "$root/server.py"; fi
: > "$root/new-backend-started"
exit 7
""",
}
SERVER = """
import http.server, json, os, socket, threading, time
def end_with(shell):  # a test program that is killed leaves no server behind
    while os.getppid() == shell: time.sleep(0.2)
    os._exit(0)
threading.Thread(target=end_with, args=(os.getppid(),), daemon=True).start()
class Health(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        with open(os.path.join(os.path.dirname(__file__), "asked"), "a") as asked: print(self.path, file=asked)
        body = json.dumps({"status": "ok", "instanceId": os.environ["LOONINSPECT_INSTANCE_ID"]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
assert os.environ["LOON_SHELL_LISTENER"] == "stdin"
server = http.server.HTTPServer(("127.0.0.1", 0), Health, bind_and_activate=False)
server.socket = socket.socket(fileno=os.dup(0))
server.serve_forever()
"""


@unittest.skipUnless(sys.platform == "darwin", "requires macOS")
class SupervisorStop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="looninspect-supervisor-stop-")
        cls.addClassCleanup(scratch.cleanup)
        cls.root = Path(scratch.name).resolve()
        (cls.root / "Supervisor.swift").write_text((SOURCES / "Supervisor.swift").read_text() + EXTENSION)
        (cls.root / "main.swift").write_text(HARNESS)
        cls.built = cls.root / "supervisor-stop"
        result = subprocess.run(
            ["xcrun", "swiftc", "-swift-version", language_mode(), "-module-cache-path", cls.root / "cache",
             *[SOURCES / f"{name}.swift" for name in ("Tools", "MCPCommand", "InAppUpdating", "ManagedSettings")],
             cls.root / "Supervisor.swift", cls.root / "main.swift", "-o", cls.built],
            env=environment(), capture_output=True, text=True, timeout=300)
        if result.returncode:
            raise RuntimeError(f"the supervisor's test program did not compile:\n{result.stderr}")

    def run_order(self, name, home=True, server=False):
        """The program in a folder of its own, which is also where it finds the scripts, and what it said."""
        folder = self.root / f"{name}{'' if home else '-no-home'}"
        (folder / "home/Library/Application Support").mkdir(parents=True)
        for script, body in SCRIPTS.items():
            path = folder / script
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"#!/bin/sh\nroot='{folder}'\n{body}")
            path.chmod(0o700)
        if server:
            (folder / "server.py").write_text(SERVER)
        program = folder / self.built.name
        os.link(self.built, program)
        env = {"PATH": "/usr/bin:/bin", "TMPDIR": str(folder), "HOME": str(folder / "home")}
        if home:
            env["CFFIXED_USER_HOME"] = str(folder / "home")
        result = subprocess.run([program, name], env=env, capture_output=True, text=True, timeout=90)
        return folder, result

    def test_without_the_temporary_home_nothing_is_constructed(self):
        folder, result = self.run_order("quit-before-the-lock", home=False)
        self.assertEqual((result.returncode, result.stdout),
                         (1, "the data folder is not in the temporary home; nothing was constructed\n"), result.stderr)

    def test_a_quit_during_a_restart_waits_for_the_backend_being_replaced(self):
        folder, result = self.run_order("quit-during-restart")
        self.assertEqual(result.returncode, 0, result.stderr)
        said = result.stdout.splitlines()
        # The database is stopped under no backend, and no backend of this instance outlives its lock.
        self.assertEqual([*(folder / "pg_ctl-said").read_text().splitlines(), *[line for line in said if line.startswith("stop returned")]],
                         ["pg_ctl stop, backends running: none", "stop returned: old backend gone, instance lock free"], result.stderr)
        self.assertIn("restart: LoonInspect is quitting.", said, result.stderr)
        self.assertFalse((folder / "new-backend-started").exists(), "a backend was started after the quit")
        self.assertNotIn("crash", result.stdout)
        self.assertNotIn("killing it", result.stderr, "the supervisor's lock was held through a wait, so the old backend was not let go")

    def test_a_quit_asks_two_backends_at_once(self):
        # In turn, with 15 s and 5 s for each, a quit could outlast the 35 s LoonInspect-Uninstall gives it.
        folder, result = self.run_order("quit-with-two")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("stop asked both before either exited: true", result.stdout.splitlines(), result.stderr)
        self.assertEqual((folder / "pg_ctl-said").read_text(), "pg_ctl stop, backends running: none\n", result.stderr)

    def test_a_restart_reports_no_crash_for_the_backend_it_replaces(self):
        folder, result = self.run_order("restart")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("restart: The backend exited while starting (status 7).", result.stdout)
        self.assertTrue((folder / "new-backend-started").exists(), result.stderr)
        self.assertNotIn("(status 3)", result.stdout, "the old backend's exit, which the restart asked for, was reported")

    def test_a_quit_before_the_instance_lock_leaves_it_free(self):
        _, result = self.run_order("quit-before-the-lock")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["start: LoonInspect is quitting.", "port: LoonInspect is quitting.", "instance lock free"], result.stderr)

    def test_a_backend_that_crashes_is_restarted_as_often_as_it_is_asked(self):
        folder, result = self.run_order("crash", server=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"^(up: no exit\nrestart owed\ndown: backend exited unexpectedly \(status 9\)\. Its log is "
                         r"\S.*/logs/backend\.log\.\nthe port is held\nanother process: true\n){2}"
                         r"after the quit the lock is free, the port free\n$", result.stderr)
        # What was asked while no backend was there is not the next one's to answer.
        self.assertEqual(set((folder / "asked").read_text().split()), {"/api/health"})
        self.assertEqual((folder / "pg_ctl-said").read_text(), "pg_ctl stop, backends running: none\n", result.stderr)

    def test_without_a_window_a_crash_ends_the_app_as_before(self):
        _, result = self.run_order("crash-with-no-window", server=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"^backend exited unexpectedly \(status 9\)\. .* Quit and reopen LoonInspect to start it again\.\n$")

    def test_a_restart_whose_backend_never_answers_is_a_failed_start(self):
        _, result = self.run_order("crash-while-starting", server=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("restart owed"), 1, result.stdout)
        self.assertIn("restart: The backend exited while starting (status 7).", result.stdout)
        self.assertNotIn("reported as a crash", result.stdout, "the start that waited says it, with the log's last lines")


if __name__ == "__main__":
    unittest.main(verbosity=2)
