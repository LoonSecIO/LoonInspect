import AppKit
import CryptoKit
import WebKit

/// The native cover is synchronous. A suspended web page cannot reliably paint its own lock screen.
/// Switching to another app does not cover the workspace: the window is still on screen beside that app,
/// and a cover there would blank it for as long as LoonInspect is not frontmost (ruled 2026-12-13, PR #1123).
@MainActor
final class WorkspacePrivacy: NSObject, WKHTTPCookieStoreObserver {
    enum Reason { case minimized, closed, sleeping, switched, display }
    var cover: () -> Void = {}
    var reveal: () -> Void = {}
    var expired: () -> Void = {}
    var failed: () -> Void = {}
    /// Nobody can see the window from now on; somebody can again.
    var left: () -> Void = {}
    var returned: () -> Void = {}
    /// Nobody can: it is closed or minimized, the display or the Mac sleeps, or another user has the screen.
    var away: Bool { !reasons.isEmpty }

    private weak var webView: WKWebView?
    private var reasons = Set<Reason>()
    private var covered = false
    private var generation = 0
    private var cookieGeneration = 0
    private var deadline: Timer?
    /// The reading that set `deadline`, which stands until another reading replaces it.
    private var deadlineReading = 0
    private var rereading: Timer?
    /// How often the session's end is read again from WebKit's own cookie store; the window harness shortens it.
    var rereadEvery: TimeInterval = 10 { didSet { if rereading != nil { rereadOnTheClock() } } }
    private var session: SHA256.Digest?
    private var checking: DispatchWorkItem?

    init(webView: WKWebView, window: NSWindow) {
        self.webView = webView
        super.init()
        webView.configuration.websiteDataStore.httpCookieStore.add(self)
        for name in [NSWindow.willMiniaturizeNotification, NSWindow.didDeminiaturizeNotification,
                     NSWindow.willCloseNotification, NSWindow.didBecomeKeyNotification] {
            NotificationCenter.default.addObserver(self, selector: #selector(workspaceChanged), name: name, object: window)
        }
        NotificationCenter.default.addObserver(self, selector: #selector(workspaceChanged), name: NSApplication.didBecomeActiveNotification,
                                               object: nil)
        let center = NSWorkspace.shared.notificationCenter
        for name in [NSWorkspace.willSleepNotification, NSWorkspace.didWakeNotification,
                     NSWorkspace.sessionDidResignActiveNotification, NSWorkspace.sessionDidBecomeActiveNotification,
                     NSWorkspace.screensDidSleepNotification, NSWorkspace.screensDidWakeNotification] {
            center.addObserver(self, selector: #selector(workspaceChanged), name: name, object: nil)
        }
    }

    @objc private func workspaceChanged(_ event: Notification) {
        switch event.name {
        case NSWindow.willMiniaturizeNotification: hide(.minimized)
        case NSWindow.didDeminiaturizeNotification: resume(.minimized)
        case NSWindow.willCloseNotification: hide(.closed)
        case NSWindow.didBecomeKeyNotification: resume(.closed)
            readDeadline()
        case NSApplication.didBecomeActiveNotification: readDeadline()
        case NSWorkspace.willSleepNotification: hide(.sleeping)
        case NSWorkspace.didWakeNotification: resume(.sleeping)
            readDeadline()
        case NSWorkspace.sessionDidResignActiveNotification: hide(.switched)
        case NSWorkspace.sessionDidBecomeActiveNotification: resume(.switched)
        case NSWorkspace.screensDidSleepNotification: hide(.display)
        case NSWorkspace.screensDidWakeNotification: resume(.display)
        default: break
        }
    }

    // Normal loading, error and shutdown views always take precedence over a late probe.
    func cancelCheck() {
        generation += 1
        checking?.cancel()
        checking = nil
        covered = false
    }

    func pageLoaded() {
        cancelCheck()
        readDeadline()
        rereadOnTheClock()
        if reasons.isEmpty { reveal() } else { shield() }
    }

    private func shield() {
        cover()
        covered = true
    }

    private func hide(_ reason: Reason) {
        reasons.insert(reason)
        left()
        if covered || webView?.isHidden == false { shield() }
    }

    private func resume(_ reason: Reason) {
        guard reasons.remove(reason) != nil else { return }
        if reasons.isEmpty { returned() }
        validate()
    }

    private func validate() {
        guard covered, reasons.isEmpty, let webView else { return }
        let current = generation
        // This probe checks the WebKit session, including revocation, without extending its lifetime.
        let script = """
        const r = await fetch('/api/auth/status', {credentials:'same-origin', cache:'no-store',
            redirect:'error', signal:AbortSignal.timeout(5000)});
        if (!r.ok) throw Error();
        const status = await r.json();
        if (typeof status.authenticated !== 'boolean') throw Error();
        return status.authenticated || location.pathname === '/login' || location.pathname === '/setup';
        """
        let timeout = DispatchWorkItem { [weak self] in
            guard let self, current == self.generation else { return }
            self.cancelCheck()
            self.failed()
        }
        checking = timeout
        DispatchQueue.main.asyncAfter(deadline: .now() + 6, execute: timeout)
        webView.callAsyncJavaScript(script, arguments: [:], in: nil, in: .defaultClient) { [weak self] result in
            guard let self, current == self.generation, self.reasons.isEmpty, self.covered else { return }
            self.cancelCheck()
            guard case let .success(valid as Bool) = result else { return self.failed() }
            if valid { return self.reveal() }
            self.session = nil  // its end is dealt with here, once: the page that loads next starts with none
            self.expired()
        }
    }

    func cookiesDidChange(in cookieStore: WKHTTPCookieStore) { readDeadline() }

    /// The page moved to another route without loading: signing in and out do.
    func routeChanged() { readDeadline() }

    /// The session's end is the app's to keep. WebKit's report of a changed cookie is used too, when it is sooner.
    /// This reads the store on this Mac and asks the server nothing.
    private func rereadOnTheClock() {
        rereading?.invalidate()
        let timer = Timer(timeInterval: rereadEvery, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.readDeadline() }
        }
        timer.tolerance = rereadEvery / 5
        rereading = timer
        RunLoop.main.add(timer, forMode: .common)
    }

    // The sliding session cookie is reissued by real requests. Never poll /me to measure idleness.
    private func readDeadline() {
        cookieGeneration += 1
        let current = cookieGeneration
        webView?.configuration.websiteDataStore.httpCookieStore.getAllCookies { [weak self] cookies in
            guard let self, current == self.cookieGeneration else { return }
            self.deadline?.invalidate()
            let cookie = cookies.first {
                $0.name == "loon_session" && $0.domain == "127.0.0.1" && $0.path == "/"
                    && ($0.expiresDate ?? .distantFuture) > Date()
            }
            let previous = self.session
            self.session = cookie.map { SHA256.hash(data: Data($0.value.utf8)) }
            if let expires = cookie?.expiresDate {
                let timer = Timer(fire: expires, interval: 0, repeats: false) { [weak self] _ in
                    Task { @MainActor in
                        guard let self, current == self.deadlineReading else { return }
                        if self.webView?.isHidden == false {
                            self.shield()
                            self.validate()
                        }
                    }
                }
                self.deadline = timer
                self.deadlineReading = current
                RunLoop.main.add(timer, forMode: .common)
            }
            // Never reveal one session's buffered workspace under another session.
            if previous != nil && previous != self.session && (self.covered || self.webView?.isHidden == false) {
                self.shield()
                if self.session == nil {
                    self.validate()
                } else {
                    self.cancelCheck()
                    self.expired()
                }
            }
        }
    }
}
