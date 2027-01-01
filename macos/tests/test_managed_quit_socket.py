"""The socket a managed update asks a running app over, from the management tool's side (#1116): who is heard, and
when a request is over. The app's own listener, compiled with a stand-in for what the app does with a request.
Only the account that may ask is changed, from root to this one; a build without that change shows that this
account, whose app it is, is refused. No window opens, nothing quits and nothing is installed.
"""

import os
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "shell/Sources/LoonInspect/ManagedQuitSocket.swift"
REQUESTER = "static let requester: uid_t = 0"
# Says the question is up when asked to prepare, and that it has stopped when told to quit.
HARNESS = """
import Foundation
MainActor.assumeIsolated {
    func said(_ line: String) { print(line); fflush(stdout) }
    // Something is already at this app's path: a file, or a link to where nothing is.
    switch CommandLine.arguments.dropFirst().first {
    case "file": FileManager.default.createFile(atPath: ManagedQuitSocket.path(getpid()), contents: Data("planted".utf8))
    case "link": symlink(CommandLine.arguments[2], ManagedQuitSocket.path(getpid()))
    default: break
    }
    let late = CommandLine.arguments.contains("late")
    var listener: ManagedQuitListener?
    listener = ManagedQuitListener(ordered: { order, request in
        said(order == .prepare ? "prepare" : "quit")
        // The app is slow, and has not heard yet that this request is over when it answers.
        if late && request == 1 { usleep(500_000); listener?.answer(.agreed, to: request); return }
        listener?.answer(order == .prepare ? .asking : .stopped, to: request, last: order == .quit)
    }, ended: { _ in said("ended") })
    said(listener == nil ? "no" : "ready")
    withExtendedLifetime(listener) { RunLoop.main.run() }
}
"""


@unittest.skipUnless(sys.platform == "darwin" and os.geteuid() != 0, "requires macOS and an account that is not root")
class ManagedQuitSocketTrust(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="looninspect-managed-quit-")
        cls.addClassCleanup(scratch.cleanup)
        root = Path(scratch.name)
        source = SOURCE.read_text()
        assert source.count(REQUESTER) == 1, "the socket no longer names who may ask the way this test replaces it"
        (root / "main.swift").write_text(HARNESS)
        cls.built = {}
        for name, text in (("shipped", source), ("this-account", source.replace(REQUESTER, REQUESTER[:-1] + str(os.geteuid())))):
            (root / name).mkdir()
            (root / name / SOURCE.name).write_text(text)
            cls.built[name] = root / name / "app"
            subprocess.run(["swiftc", "-module-cache-path", root / "cache", root / name / SOURCE.name, root / "main.swift",
                            "-o", cls.built[name]], check=True)

    @contextmanager
    def app(self, build="this-account", *arguments, expect="ready"):
        """A running stand-in: its socket's path, and a call that ends it and returns what it was asked."""
        with subprocess.Popen([self.built[build], *arguments], stdout=subprocess.PIPE, text=True) as process:
            path = Path(f"/private/tmp/io.loonsec.looninspect.quit-v1.{process.pid}")

            def did():
                time.sleep(0.2)
                process.kill()
                return process.stdout.read().split()

            try:
                self.assertEqual(process.stdout.readline().strip(), expect)
                yield path, did
            finally:
                process.kill()
                path.unlink(missing_ok=True)

    @staticmethod
    def connect(path):
        tool = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        tool.settimeout(10)
        tool.connect(str(path))
        return tool

    def assert_hung_up_on(self, tool, sent=b""):
        try:
            tool.sendall(sent)
            self.assertEqual(tool.recv(8), b"")
        except (BrokenPipeError, ConnectionResetError):
            pass  # it had hung up before the order was written

    def test_a_request_stands_while_the_connection_does(self):
        with self.app() as (path, did):
            with self.connect(path) as tool:
                tool.sendall(b"P")
                self.assertEqual(tool.recv(8), b"a")
                tool.sendall(b"Q")
                self.assertEqual(tool.recv(8), b"d")
                self.assertEqual(tool.recv(8), b"", "the last answer ends the request")
            # And another may follow it, which ends when the tool goes away, without a word.
            with self.connect(path) as tool:
                tool.sendall(b"P")
                self.assertEqual(tool.recv(8), b"a")
            self.assertEqual(did(), ["prepare", "quit", "ended", "prepare", "ended"])

    def test_the_apps_own_account_is_not_heard(self):
        # As it ships. The connection is open, so it is the listener that refuses, and not the socket's 0600 mode.
        with self.app("shipped") as (path, did):
            for _ in range(2):
                with self.connect(path) as tool:
                    self.assert_hung_up_on(tool, b"P")
            self.assertEqual(did(), [])

    def test_a_second_caller_is_hung_up_on_and_the_first_stands(self):
        with self.app() as (path, did), self.connect(path) as tool:
            tool.sendall(b"P")
            self.assertEqual(tool.recv(8), b"a")
            with self.connect(path) as second:
                self.assert_hung_up_on(second, b"Q")
            tool.sendall(b"Q")
            self.assertEqual(tool.recv(8), b"d")
            self.assertEqual(did(), ["prepare", "quit", "ended"])

    def test_an_answer_never_reaches_another_request(self):
        with self.app("this-account", "late") as (path, did):
            with self.connect(path) as gone:
                gone.sendall(b"P")
                time.sleep(0.1)
            with self.connect(path) as tool:  # the first is over, and the app is still busy with it
                time.sleep(0.6)
                tool.sendall(b"P")
                self.assertEqual(tool.recv(8), b"a", "the answer to the request before it")
            self.assertEqual(did(), ["prepare", "ended", "prepare", "ended"])

    def test_what_is_not_an_order_ends_the_request(self):
        with self.app() as (path, did):
            with self.connect(path) as tool:
                self.assert_hung_up_on(tool, b"please quit")
            self.assertEqual(did(), ["ended"])

    def test_the_socket_is_the_accounts_own_and_never_takes_over_a_file(self):
        with self.app() as (path, _):
            info = path.lstat()
            self.assertTrue(stat.S_ISSOCK(info.st_mode))
            self.assertEqual((stat.S_IMODE(info.st_mode), info.st_uid), (0o600, os.geteuid()))
        with self.app("this-account", "file", expect="no") as (path, _):
            self.assertEqual(path.read_text(), "planted")
        with tempfile.TemporaryDirectory() as elsewhere, self.app("this-account", "link", f"{elsewhere}/s", expect="no") as (path, _):
            self.assertTrue(path.is_symlink())


if __name__ == "__main__":
    unittest.main()
