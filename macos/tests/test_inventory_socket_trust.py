"""Whom looninspectctl believes, and what the app's listener gives away (#1118, #1122).

test_inventory_cli.py covers the answers. This covers the trust around them: a session whose socket the
caller may not open reads as access denied (77) and never as idle, a socket that some other process
serves under a session's name is not believed, and the listener is a 0600 socket that says one byte, to
root and to its own account only (#1167).
Every session here is a disposable stand-in with a name no other process has, so a LoonInspect that is
open on this Mac is neither asked nor disturbed.
"""

import glob
import json
import os
import socket
import stat
import subprocess
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from pathlib import Path

MAC = Path(__file__).resolve().parents[1]
SOCKET = MAC / "shell/Sources/LoonInspect/InventorySocket.swift"
CLI = MAC / "shell/cli/main.swift"
# The process name the CLI looks for, at most 15 bytes, and not test_inventory_cli.py's.
NAME = f"TLITrust{os.getpid()}"
# <sys/un.h>, which Python's socket module does not name.
SOL_LOCAL, LOCAL_PEERPID = 0, 2

# A stand-in session: the product's own listener, or none, under the name the CLI looks for.
SESSION = """
import Foundation
let arguments = Array(CommandLine.arguments.dropFirst())
// Held for the life of the process: a listener that is let go closes its socket.
var listener: DispatchSourceRead?
let counting = NSLock()
var reading = 0, most = 0
if arguments.first == "planted" {
    // Something is already at this session's socket path when the listener starts: a file, or a link.
    if arguments.count > 1 { symlink(arguments[1], InventorySocket.path(getpid())) }
    else { FileManager.default.createFile(atPath: InventorySocket.path(getpid()), contents: Data("planted".utf8)) }
    listener = InventorySocket.serve { .idle }
    print(listener == nil ? "refused" : "served")
} else if arguments.first == "silent" {
    print("ready")
} else if arguments.first == "slow" {
    // Each read takes a while and counts the reads in progress with it.
    listener = InventorySocket.serve {
        counting.lock(); reading += 1; most = max(most, reading); counting.unlock()
        usleep(200_000)
        counting.lock(); reading -= 1; counting.unlock()
        return .idle
    }
    guard listener != nil else { exit(1) }
    print("ready")
} else if arguments.first == "counted" {
    // Answers as an idle session does, and says at the end how many callers it read an answer for.
    listener = InventorySocket.serve { counting.lock(); most += 1; counting.unlock(); return .idle }
    guard listener != nil else { exit(1) }
    print("ready")
} else if arguments.first == "peers" {
    // The decision itself, for each "peer:owner" pair of accounts, with no connection and no second account.
    print(arguments.dropFirst().map { pair in
        let ids = pair.split(separator: ":").map { uid_t($0)! }
        return InventorySocket.answers(ids[0], owner: ids[1]) ? "yes" : "no"
    }.joined(separator: " "))
    exit(0)
} else {
    listener = InventorySocket.serve { .reply(for: arguments) }
    guard listener != nil else { exit(1) }
    print("ready")
}
print(getpid())
fflush(stdout)
_ = readLine()
if ["slow", "counted"].contains(arguments.first) { print(most) }
if arguments.first != "silent" { unlink(InventorySocket.path(getpid())) }
"""

# Declared in the program itself, these stand in front of the system's functions of the same names.
ANOTHER_ACCOUNT = """
import Darwin
func getuid() -> uid_t { Darwin.getuid() + 1 }
func geteuid() -> uid_t { Darwin.geteuid() + 1 }
"""


def path(pid):
    return f"/private/tmp/io.loonsec.looninspect.inventory-v1.{pid}"


class InventorySocketTrust(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        root = Path(cls.scratch.name).resolve()
        cli = CLI.read_text()
        assert cli.count('"LoonInspect".utf8') == 1
        assert 'static func path(_ pid: pid_t) -> String { "/private/tmp/io.loonsec.looninspect.inventory-v1.\\(pid)" }' in SOCKET.read_text()
        compile_swift = ["swiftc", "-module-cache-path", root / "cache", SOCKET]
        main = root / "main.swift"
        main.write_text(cli.replace('"LoonInspect".utf8', f'"{NAME}".utf8'))
        cls.cli = root / "looninspectctl"
        subprocess.run([*compile_swift, main, "-o", cls.cli], check=True)
        main.write_text(SESSION)
        cls.session_binary = root / NAME
        subprocess.run([*compile_swift, main, "-o", cls.session_binary], check=True)
        # The same listener, unchanged, as another account's app would run it: every way the app has of asking
        # which account is its own answers another one, and the peer is still the one the kernel reports.
        elsewhere = root / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "Account.swift").write_text(ANOTHER_ACCOUNT)
        cls.other_accounts = elsewhere / NAME
        subprocess.run([*compile_swift, elsewhere / "Account.swift", main, "-o", cls.other_accounts], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    @contextmanager
    def session(self, *arguments, expect="ready"):
        with subprocess.Popen([self.session_binary, *arguments], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
            try:
                self.assertEqual(process.stdout.readline().strip(), expect)
                self.assertEqual(int(process.stdout.readline()), process.pid)
                yield process.pid
            finally:
                process.communicate("\n", timeout=5)

    def ask(self, arguments, expected, status=0):
        result = subprocess.run([self.cli, *arguments.split()], capture_output=True, text=True, timeout=5)
        self.assertEqual((result.stdout, result.returncode, result.stderr), (expected + "\n", status, ""), arguments)

    # --- access denied is its own answer (#1118: a permissions error is not a deferral) ----------

    @unittest.skipIf(os.geteuid() == 0, "root opens the socket this case closes")
    def test_a_session_the_caller_may_not_ask_reads_as_denied_and_never_as_idle(self):
        with self.session() as pid:
            self.ask("busy", "idle")
            os.chmod(path(pid), 0o000)
            self.ask("busy", "unknown", 77)
            self.ask("device-sweep", "unknown", 77)
            self.ask("catalog-refresh", "unknown", 77)
            self.ask("busy --json", json.dumps({"busy": "unknown"}, separators=(",", ":")), 77)
            self.ask("device-sweep --json", json.dumps({"device-sweep": None}, separators=(",", ":")), 77)
            # Jamf needs a successful script for any reading, so EA mode still exits 0.
            self.ask("busy --ea", "<result>unknown</result>")
            self.ask("device-sweep --ea", "<result>unknown</result>")
            # That a session runs is read from the process table, not the socket.
            self.ask("running", "true")
            # One session that answers idle does not speak for the one that could not be asked.
            with self.session():
                self.ask("busy", "unknown", 77)
            # A session seen busy is busy, whoever else could not be asked.
            with self.session("catalog"):
                self.ask("busy", "busy", 1)
                self.ask("catalog-refresh", "true")
            os.chmod(path(pid), 0o600)
            self.ask("busy", "idle")

    # --- only the session's own process is believed (#1122) --------------------------------------

    def test_a_socket_another_process_serves_under_a_sessions_name_is_not_believed(self):
        with self.session("device_sweep"):
            self.ask("busy", "busy", 1)
        with self.session("silent") as pid:
            # The session found by name has no listener. This process binds the path the CLI derives
            # from that session's pid and gives the answer a busy session would.
            server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.addCleanup(server.close)
            server.bind(path(pid))
            self.addCleanup(lambda: os.path.lexists(path(pid)) and os.unlink(path(pid)))
            server.listen(8)
            server.settimeout(0.2)
            reached, stop = [], threading.Event()

            def impersonate():
                while not stop.is_set():
                    try:
                        client, _ = server.accept()
                    except socket.timeout:
                        continue
                    reached.append(1)
                    with client:
                        try:
                            client.sendall(b"\x01")
                        except OSError:
                            pass  # The CLI hung up once it saw who was answering.

            thread = threading.Thread(target=impersonate, daemon=True)
            thread.start()
            try:
                self.ask("busy", "unknown", 3)
                self.ask("device-sweep", "unknown", 3)
                self.ask("busy --ea", "<result>unknown</result>")
            finally:
                stop.set()
                thread.join(timeout=5)
            self.assertTrue(reached, "the CLI never reached the other process, so the answers above prove nothing")

    # --- what the listener gives away (#1122) ----------------------------------------------------

    def test_the_listener_is_a_0600_socket_that_says_one_byte_and_closes(self):
        with self.session("device_sweep", "catalog") as pid:
            info = os.lstat(path(pid))
            self.assertTrue(stat.S_ISSOCK(info.st_mode))
            self.assertEqual(stat.S_IMODE(info.st_mode), 0o600)
            self.assertEqual(info.st_uid, os.geteuid())
            for _ in range(3):
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                    client.settimeout(5)
                    client.connect(path(pid))
                    # No request is read: whatever a client sends, the reply is the state and nothing else.
                    try:
                        client.sendall(b"runs? token? " * 8)
                    except OSError:
                        pass  # The listener had already answered and hung up, which is the same point.
                    reply = b""
                    while chunk := client.recv(64):
                        reply += chunk
                    self.assertEqual(reply, b"\x03")

    def test_only_root_and_the_apps_own_account_are_answered(self):
        me, nobody = os.geteuid() or 501, 4294967294
        for pair, answered in {
            f"{me}:{me}": "yes",
            f"0:{me}": "yes",
            f"{me + 1}:{me}": "no",
            f"{me - 1}:{me}": "no",
            f"{nobody}:{me}": "no",
            "0:0": "yes",
            f"{me}:0": "no",
        }.items():
            with self.subTest(peer_and_owner=pair):
                result = subprocess.run([self.session_binary, "peers", pair], capture_output=True, text=True, timeout=5)
                self.assertEqual((result.stdout, result.returncode, result.stderr), (answered + "\n", 0, ""))

    def callers_read_for(self, binary):
        """Two callers' replies, what looninspectctl says, and how many of the three the app read an answer for."""
        with subprocess.Popen([binary, "counted"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
            try:
                self.assertEqual(process.stdout.readline().strip(), "ready")
                pid, replies = int(process.stdout.readline()), []
                for _ in range(2):
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                        client.settimeout(5)
                        client.connect(path(pid))
                        replies.append(client.recv(8))
                asked = subprocess.run([self.cli, "busy"], capture_output=True, text=True, timeout=5)
            finally:
                output, _ = process.communicate("\n", timeout=5)
        return replies, (asked.stdout, asked.returncode), int(output)

    @unittest.skipIf(os.geteuid() == 0, "root is answered whoever owns the app")
    def test_a_caller_from_another_account_gets_no_reply_and_no_reading(self):
        # The connection is open, so the 0600 mode is not what refuses here: the filter is.
        self.assertEqual(self.callers_read_for(self.session_binary), ([b"\x00"] * 2, ("idle\n", 0), 3))
        self.assertEqual(self.callers_read_for(self.other_accounts), ([b""] * 2, ("unknown\n", 3), 0))

    def test_the_caller_can_still_ask_whose_socket_it_is_after_the_reply(self):
        # The CLI reads the peer's pid after it connects, and macOS gives it only while both ends are open.
        # A listener that hung up with its reply made an idle session read as unknown.
        with self.session() as pid, socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(5)
            client.connect(path(pid))
            self.assertEqual(client.recv(8), b"\x00")
            self.assertEqual(client.recv(8), b"", "the reply ends without waiting for the caller")
            self.assertEqual(client.getsockopt(SOL_LOCAL, LOCAL_PEERPID), pid)

    def test_a_caller_that_never_hangs_up_does_not_hold_the_listener(self):
        with self.session() as pid, socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(5)
            client.connect(path(pid))
            self.assertEqual(client.recv(8), b"\x00")
            # Still connected. The next caller has its answer inside the CLI's two seconds.
            self.ask("busy", "idle")

    def test_the_listener_reads_for_one_caller_at_a_time(self):
        # Three callers at once, and a read that takes a fifth of a second: a slow backend is asked by one
        # of them at a time, so callers cannot pile probes onto it.
        with subprocess.Popen([self.session_binary, "slow"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
            try:
                self.assertEqual(process.stdout.readline().strip(), "ready")
                pid = int(process.stdout.readline())
                replies = []

                def call():
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                        client.settimeout(10)
                        client.connect(path(pid))
                        replies.append(client.recv(8))

                callers = [threading.Thread(target=call) for _ in range(3)]
                started = time.monotonic()
                for caller in callers:
                    caller.start()
                for caller in callers:
                    caller.join(timeout=15)
                elapsed = time.monotonic() - started
            finally:
                output, _ = process.communicate("\n", timeout=5)
        self.assertEqual(replies, [b"\x00"] * 3)
        self.assertEqual(output.strip(), "1", "more than one read was in progress at once")
        self.assertGreaterEqual(elapsed, 0.55, "three reads of a fifth of a second each cannot have run one at a time")

    def test_the_listener_never_takes_over_a_file_already_at_its_path(self):
        with self.session("planted", expect="refused") as pid:
            with open(path(pid)) as planted:
                self.assertEqual(planted.read(), "planted")
            self.assertTrue(stat.S_ISREG(os.lstat(path(pid)).st_mode))
            # With no listener of its own the session is unknown, not idle.
            self.ask("busy", "unknown", 3)

    def test_a_listener_leaves_no_more_than_its_socket(self):
        with self.session() as pid:
            self.assertEqual(glob.glob(path(pid) + ".*"), [])
        # One whose path is taken does not start, and leaves nothing behind.
        with tempfile.TemporaryDirectory() as folder:
            with self.session("planted", folder + "/elsewhere", expect="refused") as pid:
                self.assertTrue(os.path.islink(path(pid)))
                self.assertEqual((glob.glob(path(pid) + ".*"), os.listdir(folder)), ([], []))
                self.ask("busy", "unknown", 3)


if __name__ == "__main__":
    unittest.main()
