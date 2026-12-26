"""What the window does with an address its page asks for: only a clicked link to a web address leaves it.

AppDelegate's own methods are cut out of its source and compiled, with ExternalLink.swift, against stand-ins for the
few WebKit and AppKit types they name, and asked. No window opens, no WebKit view is made, and nothing is opened: the
stand-in for NSWorkspace keeps what it was given. Which navigations WebKit asks the delegate about is not shown here;
that the page is replaced with about:blank before a restart or a stop is the window harness's (macos/tests/window/run.py).

Run with python3 macos/tests/test_window_links.py. It needs swiftc.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from shell_build import MACOS, environment, language_mode

SOURCES = MACOS / "shell/Sources/LoonInspect"
METHODS = [
    "private func isOurs(_ url: URL)",
    "private func openOutside(",
    "func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction",
    "func webView(_ webView: WKWebView, createWebViewWith configuration",
]
STAND_INS = r"""
import Foundation

enum WKNavigationType: String { case linkActivated, backForward, other }
enum WKNavigationActionPolicy: String { case allow, cancel, download }
@MainActor final class WKFrameInfo { let isMainFrame: Bool; init(_ main: Bool) { isMainFrame = main } }
@MainActor final class WKNavigationAction {
    let request: URLRequest, navigationType: WKNavigationType, targetFrame: WKFrameInfo?, shouldPerformDownload: Bool
    init(_ url: URL, _ type: WKNavigationType, _ frame: WKFrameInfo?, download: Bool) {
        request = URLRequest(url: url); navigationType = type; targetFrame = frame; shouldPerformDownload = download
    }
}
final class WKWebViewConfiguration {}
final class WKWindowFeatures {}
@MainActor final class WKWebView { func load(_ request: URLRequest) { happened.append("loads \(request.url!)") } }
@MainActor final class NSWorkspace { static let shared = NSWorkspace(); func open(_ url: URL) { happened.append("opens \(url)") } }
@MainActor final class Log { func error(_ line: String) { happened.append("logs \(line)") } }
@MainActor final class Services { let log = Log() }
@MainActor var happened: [String] = []

// Arguments: how the page asks, then the address. One window takes them all, as one launch does.
@main struct Ask {
    @MainActor static func main() throws {
        let window = Window(), asked = Array(CommandLine.arguments.dropFirst())
        var answers: [[String]] = []
        for index in stride(from: 0, to: asked.count, by: 2) {
            let how = asked[index], url = URL(string: asked[index + 1])!
            happened = []
            if how == "new window" {
                let made = window.webView(WKWebView(), createWebViewWith: WKWebViewConfiguration(),
                                          for: WKNavigationAction(url, .other, nil, download: false), windowFeatures: WKWindowFeatures())
                happened.insert(made == nil ? "none" : "a window", at: 0)
            } else {
                window.restarting = how == "while restarting"
                let type: WKNavigationType = how == "back" ? .backForward : how.hasPrefix("click") || how == "export" ? .linkActivated : .other
                let frame = how == "click for a new tab" ? nil : WKFrameInfo(how != "frame")
                window.webView(WKWebView(), decidePolicyFor: WKNavigationAction(url, type, frame, download: how == "export")) {
                    happened.insert($0.rawValue, at: 0)
                }
            }
            answers.append(happened)
        }
        print(String(decoding: try JSONSerialization.data(withJSONObject: answers), as: UTF8.self))
    }
}
"""
OWN = "http://127.0.0.1:41234/devices"
WEB = ["https://github.com/LoonSecIO", "http://jamf.example.invalid/computers.html?id=7", "http://127.0.0.1:9/elsewhere"]
OTHERS = ["file:///Applications/Example.app", "smb://files.example.invalid/share", "ssh://host.example.invalid", "x-example://payload",
          "mailto:a@example.invalid", "javascript:void(0)"]


@unittest.skipUnless(sys.platform == "darwin", "requires macOS")
class WindowLinks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="looninspect-window-links-")
        cls.addClassCleanup(scratch.cleanup)
        root = Path(scratch.name)
        cls.source = (SOURCES / "AppDelegate.swift").read_text()
        cut = []
        for head in METHODS:
            assert cls.source.count("    " + head) == 1, f"AppDelegate.swift has no one {head!r}: read the new code, then update METHODS"
            cut.append("    " + head + cls.source.split("    " + head)[1].split("\n    }\n")[0] + "\n    }\n")
        (root / "Window.swift").write_text(
            "import Foundation\n@MainActor final class Window {\n    var port: Int? = 41234, restarting = false, quitting = false, lastLocalURL: URL?\n"
            "    let supervisor = Services()\n    var refusedAddresses = RefusedAddresses()\n" + "\n".join(cut) + "}\n")
        (root / "StandIns.swift").write_text(STAND_INS)
        cls.program = root / "window-links"
        built = subprocess.run(
            ["xcrun", "swiftc", "-swift-version", language_mode(), "-parse-as-library", "-module-cache-path", root / "cache",
             SOURCES / "ExternalLink.swift", root / "Window.swift", root / "StandIns.swift", "-o", cls.program],
            env=environment(), capture_output=True, text=True, timeout=300)
        if built.returncode:
            raise RuntimeError(f"AppDelegate's link methods did not compile against the stand-ins:\n{built.stderr}")

    def ask(self, *asked):
        """What the window decides for each (how, address), in one launch."""
        result = subprocess.run([self.program, *[word for pair in asked for word in pair]], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_a_clicked_web_link_opens_in_the_browser(self):
        for how, decided in [("click", "cancel"), ("click for a new tab", "cancel"), ("new window", "none")]:
            for url in WEB:
                with self.subTest(how=how, url=url):
                    self.assertEqual(self.ask((how, url)), [[decided, f"opens {url}"]])

    def test_no_other_kind_of_address_leaves_the_window_and_the_log_names_it_once(self):
        for how, decided in [("click", "cancel"), ("click for a new tab", "cancel"), ("move", "cancel"), ("frame", "cancel"), ("new window", "none")]:
            for url in OTHERS:
                with self.subTest(how=how, url=url):
                    first, second = self.ask((how, url), (how, url))
                    self.assertEqual((first[0], second), (decided, [decided]))
                    (line,) = first[1:]
                    self.assertTrue(line.startswith(f"logs the page asked to open an address that begins {url.split(':')[0]}:"), line)

    def test_a_page_that_moves_by_itself_opens_no_browser(self):
        for how in ["move", "frame"]:
            for url in WEB:
                with self.subTest(how=how, url=url):
                    ((decided, said),) = self.ask((how, url))
                    self.assertEqual(decided, "cancel")
                    self.assertIn("begins http", said)
        # And with this off, WebKit does not ask createWebViewWith for a window a script opens unasked.
        built = self.source.split("private func buildWindow() {")[1].split("\n    }\n")[0]
        off = "configuration.preferences.javaScriptCanOpenWindowsAutomatically = false"
        self.assertIn(off, built)
        self.assertLess(built.index(off), built.index("WKWebView(frame: .zero, configuration: configuration)"), "a web view copies its configuration")

    def test_the_windows_own_loads_and_exports_are_as_they_were(self):
        # about:blank is how the window lets go of its page before the server's port is free (blankWindow), and every
        # export is a blob: link the page marks as a download.
        blob = "blob:http://127.0.0.1:41234/7"
        self.assertEqual(
            self.ask(("move", "about:blank"), ("export", blob), ("click", blob), ("click", "data:text/plain,x"), ("click", OWN), ("move", OWN),
                     ("new window", OWN), ("while restarting", OWN), ("while restarting", "about:blank"), ("back", WEB[0])),
            [["allow"], ["download"], ["allow"], ["allow"], ["allow"], ["allow"], ["none", f"loads {OWN}"], ["cancel"], ["allow"], ["cancel"]])


if __name__ == "__main__":
    unittest.main()
