import AppKit
import WebKit
import ObjectiveC

// These substitutions affect only this isolated test executable, never production source.
extension WKWebsiteDataStore {
    @objc class func isolatedTestDataStore() -> WKWebsiteDataStore { .nonPersistent() }
}
extension NSWindow {
    @objc func isolatedTestAutosave(_ name: String) -> Bool { false }
}

/// The window's address when the fake supervisor began to stop or restart the backend.
final class AddressAtServerStop: @unchecked Sendable {
    private let lock = NSLock()
    private var recorded: String?
    var value: String? { lock.lock(); defer { lock.unlock() }; return recorded }
    /// Called on the supervisor's thread; the window is read on the main thread, which is free meanwhile.
    func record(_ web: WKWebView) {
        let address = DispatchQueue.main.sync { MainActor.assumeIsolated { web.url?.absoluteString ?? "none" } }
        lock.lock(); recorded = address; lock.unlock()
    }
}

enum HarnessFailure: Error, CustomStringConvertible {
    case failed(String)
    var description: String { switch self { case .failed(let message): return message } }
}

@MainActor
final class HarnessRunner: NSObject, NSApplicationDelegate {
    private var delegates: [AppDelegate] = []
    var windows: [NSWindow] = []
    let port = Int(ProcessInfo.processInfo.environment["LOONINSPECT_TEST_PORT"]!)!
    let directory = URL(fileURLWithPath: ProcessInfo.processInfo.environment["LOONINSPECT_TEST_DIR"]!)
    /// The last line of a run that passed; printed as the process ends (exerciseQuitWithAnUpdateSheet).
    static let summary = "PASS: real-AppDelegate window, lifecycle, in-app update, Find and navigation regression checks complete"

    func applicationDidFinishLaunching(_ notification: Notification) {
        Task { @MainActor in
            do {
                try await exercisePrivacy()
                try await exerciseWindowRecovery()
                try await exerciseLateStartup()
                try await exerciseUpdateCheckSwitch()
                try await exerciseInAppUpdate()
                try await exerciseFind()
                try await exerciseNavigation()
                try await exerciseServerCrash()
                // Last, because it ends the process: AppKit's own quit, with an update's sheet up (#1087).
                try await exerciseQuitWithAnUpdateSheet()
            } catch {
                windows.forEach { $0.orderOut(nil) }
                fputs("FAIL: \(error)\n", stderr)
                exit(1)
            }
        }
    }

    /// A quit asked of AppKit while this runner is the app's delegate: counted and called off, so the harness runs on.
    /// The last test makes the delegate under test the app's, as LoonInspect.app's is (#1089).
    private(set) var quitsAsked = 0
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        quitsAsked += 1
        return .terminateCancel
    }

    func check(_ condition: @autoclosure () -> Bool, _ message: String) throws {
        if !condition() { throw HarnessFailure.failed(message) }
    }
    func eventually(_ message: String, timeout: TimeInterval = 15,
                            condition: @escaping @MainActor () -> Bool) async throws {
        let deadline = Date().addingTimeInterval(timeout)
        while !condition() {
            if Date() > deadline { throw HarnessFailure.failed("Timed out: \(message)") }
            try await Task.sleep(for: .milliseconds(25))
        }
    }
    func views(_ view: NSView) -> [NSView] { [view] + view.subviews.flatMap(views) }
    private func heading(_ status: StatusView) -> String {
        views(status).compactMap { $0 as? NSTextField }.first { ($0.font?.pointSize ?? 0) >= 20 }?.stringValue ?? ""
    }
    private func menuItem(_ action: String) -> NSMenuItem {
        NSMenuItem(title: action, action: NSSelectorFromString(action), keyEquivalent: "")
    }
    func launch(_ supervisor: Supervisor, updater given: FakeInAppUpdater? = nil) throws -> (AppDelegate, WKWebView, StatusView) {
        let previous = Set(NSApp.windows.map(ObjectIdentifier.init))
        let updater = given ?? FakeInAppUpdater()
        let delegate = AppDelegate(supervisor: supervisor, updater: updater)
        delegates.append(delegate)
        delegate.applicationDidFinishLaunching(Notification(name: NSApplication.didFinishLaunchingNotification))
        // While a configuration profile manages updates (#1115), the updater is never started, and the item says so.
        let managed = supervisor.managed.updatesManaged
        try check(updater.starts == (managed ? 0 : 1), "A launch should tell the updater once that the app has launched, and never "
                  + "while a profile manages updates (\(managed)); it was told \(updater.starts) times")
        // The menu has Check for Updates… only for an updater that started, so it is built after the start (#1087).
        try check(!updater.askedBeforeStart, "The window asked whether there is an updater before it was started")
        // A build that cannot update itself keeps 1.5.1's app menu; one that can has Check for Updates… after About (#1087).
        let appMenu = NSApp.mainMenu?.items.first?.submenu?.items.map { $0.isSeparatorItem ? "-" : $0.title } ?? []
        try check(appMenu == ["About LoonInspect"] + (managed || updater.isAvailable ? ["Check for Updates…"] : []) + ["-", "Check for Updates Daily", "-",
                              "Open in Browser", "Show Logs in Finder", "-", "Hide LoonInspect", "Quit LoonInspect"], "The app menu changed: \(appMenu)")
        guard let window = NSApp.windows.first(where: { !previous.contains(ObjectIdentifier($0)) && $0.title == "LoonInspect" }),
              let content = window.contentView,
              let web = views(content).compactMap({ $0 as? WKWebView }).first,
              let status = views(content).compactMap({ $0 as? StatusView }).first else {
            throw HarnessFailure.failed("Actual delegate did not create its expected window/views")
        }
        windows.append(window)
        window.orderOut(nil)
        try NavigationHarness.assertDisabled(delegate: delegate, web: web, reason: "startup")
        try check(!web.configuration.websiteDataStore.isPersistent, "WebKit data store must be ephemeral")
        try check(window.frameAutosaveName.isEmpty, "Window-frame autosaving must be disabled")
        return (delegate, web, status)
    }
    private func requestMarker(_ web: WKWebView) async throws -> String {
        try await web.evaluateJavaScript("document.body.dataset.request") as? String ?? ""
    }
    private func pageError(_ url: URL, code: Int = NSURLErrorCannotConnectToHost) -> NSError {
        NSError(domain: NSURLErrorDomain, code: code,
                userInfo: [NSURLErrorFailingURLErrorKey: url, NSLocalizedDescriptionKey: "Isolated test navigation error"])
    }

    @MainActor private final class Seen { var cover = false }

    private func exercisePrivacy() async throws {
        let supervisor = Supervisor(port: port, directory: directory)
        let (delegate, web, status) = try launch(supervisor)
        try await eventually("privacy fixture loaded") { web.url != nil && !web.isLoading && !web.isHidden }
        let first = try await requestMarker(web)
        // Another app in front leaves the workspace visible beside it (ruled 2026-12-13, PR #1123).
        let loss = Notification(name: NSApplication.willResignActiveNotification, object: NSApp)
        (delegate as NSApplicationDelegate).applicationWillResignActive?(loss)
        NotificationCenter.default.post(loss)
        try check(!web.isHidden && status.isHidden, "Switching to another app covered the workspace")
        // Display sleep stands in for every cover the Mac's own events start; user switching is below.
        let workspace = NSWorkspace.shared.notificationCenter
        workspace.post(name: NSWorkspace.screensDidSleepNotification, object: nil)
        try check(web.isHidden && !status.isHidden, "The workspace was not synchronously covered")
        workspace.post(name: NSWorkspace.screensDidWakeNotification, object: nil)
        try check(web.isHidden, "Workspace exposed before validation")
        NotificationCenter.default.post(name: NSWindow.willMiniaturizeNotification, object: web.window)
        try await Task.sleep(for: .milliseconds(200))
        try check(web.isHidden, "Stale response revealed a minimized page")
        NotificationCenter.default.post(name: NSWindow.didDeminiaturizeNotification, object: web.window)
        try await eventually("valid workspace restored") { !web.isHidden }
        let restored = try await requestMarker(web)
        try check(restored == first, "A valid session lost its work")
        _ = try await web.evaluateJavaScript("document.cookie='probe=failed; path=/'")
        workspace.post(name: NSWorkspace.sessionDidResignActiveNotification, object: nil)
        workspace.post(name: NSWorkspace.sessionDidBecomeActiveNotification, object: nil)
        try await eventually("unavailable session remains covered") { self.heading(status) == "Session check failed" }
        try check(web.isHidden, "A failed check revealed data")
        _ = try await web.evaluateJavaScript("document.cookie='probe=expired; path=/'")
        let button = views(status).compactMap { $0 as? NSButton }.first { $0.title == "Reload Window" }
        button?.performClick(nil)
        try await eventually("manual recovery reload") { !web.isHidden && !web.isLoading }
        let beforeExpiry = try await requestMarker(web)
        workspace.post(name: NSWorkspace.screensDidSleepNotification, object: nil)
        workspace.post(name: NSWorkspace.screensDidWakeNotification, object: nil)
        try check(web.isHidden, "An expired session flashed on return")
        try await eventually("expired session reloads without input") { !web.isHidden && !web.isLoading }
        let refreshed = try await requestMarker(web)
        try check(refreshed != beforeExpiry, "The expired document survived")
        // A session of 3 s in the nonpersistent test store, on a reply as the server sends it, with WebKit's own report
        // of the change switched off: the app reads its session's end by itself.
        guard let report = class_getInstanceMethod(WorkspacePrivacy.self, NSSelectorFromString("cookiesDidChangeInCookieStore:")) else {
            throw HarnessFailure.failed("WorkspacePrivacy no longer takes WebKit's report by that name")
        }
        let silent: @convention(block) (AnyObject, AnyObject) -> Void = { _, _ in }
        let reported = method_setImplementation(report, imp_implementationWithBlock(silent))
        defer { method_setImplementation(report, reported) }
        var page = refreshed
        // On the clock; and with the clock stopped, when the window comes forward and when the Mac wakes.
        let forward = { NotificationCenter.default.post(name: NSWindow.didBecomeKeyNotification, object: web.window) }
        let wake = { workspace.post(name: NSWorkspace.didWakeNotification, object: nil) }
        for (how, every, happens) in [("the clock", 0.5, {}), ("coming forward", 3600, forward), ("waking", 3600, wake)] {
            delegate.sessionReread = every
            _ = try await web.callAsyncJavaScript("await fetch('/session?seconds=3')", contentWorld: .page)
            let began = Date(), before = page
            happens()
            while page == before {
                if Date().timeIntervalSince(began) > 12 { throw HarnessFailure.failed("session clock: no new page after 12 s, by \(how)") }
                try await Task.sleep(for: .milliseconds(50))
                if !web.isHidden && !web.isLoading { page = try await requestMarker(web) }
            }
            let took = Date().timeIntervalSince(began)
            try check(took > 1.5, "session clock: a new page after \(took) s, before the session's end, by \(how)")
        }
        print("PASS: the window follows its session's end on its own clock, on coming forward and on waking, without WebKit's report")

        // Signing out moves the page to /login without loading it. The session's end is read then, and not later under
        // somebody's typing: what is in the field stays, and so does the keyboard.
        _ = try await web.callAsyncJavaScript("await fetch('/session?seconds=60')", contentWorld: .page)
        forward()
        try await Task.sleep(for: .seconds(1))
        web.window?.makeFirstResponder(web)
        // The cover is there for a few milliseconds, so it is watched for and not looked for.
        let seen = Seen()
        let watch = web.observe(\.isHidden, options: [.new]) { _, change in
            let hidden = change.newValue == true
            MainActor.assumeIsolated { if hidden { seen.cover = true } }
        }
        defer { watch.invalidate() }
        _ = try await web.callAsyncJavaScript("""
            await fetch('/session?seconds=0'); history.pushState({}, '', '/login');
            const field = document.createElement('input'); field.id = 'typed'; document.body.append(field); field.focus(); field.value = 'half';
            """, contentWorld: .page)
        try await eventually("session clock: signing out is read at the change of route", timeout: 5) { seen.cover }
        try await eventually("the page is back after signing out") { !web.isHidden }
        let typed = try await web.evaluateJavaScript("document.activeElement.id + ' ' + document.getElementById('typed').value") as? String
        let after = try await requestMarker(web)
        try check(after == page && typed == "typed half", "Signing out lost what was typed: \(typed ?? "nothing")")
        try check((web.window?.firstResponder as? NSView)?.isDescendant(of: web) == true, "Signing out took the keyboard from the page")
        print("PASS: signing out is read at the change of route, and leaves a field that is being typed in as it was")
        print("PASS: privacy cover (not on app switch), validation, minimized race, unavailable and expired without input")
    }

    private func exerciseWindowRecovery() async throws {
        let supervisor = Supervisor(port: port, directory: directory)
        let (delegate, web, status) = try launch(supervisor)
        let base = URL(string: "http://127.0.0.1:\(port)/")!
        try await eventually("initial dummy page loads") { web.url == base && !web.isLoading && !web.isHidden && status.isHidden }

        delegate.webView(web, didFailProvisionalNavigation: nil, withError: pageError(base, code: NSURLErrorCancelled))
        try check(!web.isHidden && status.isHidden && supervisor.stopCount == 0, "Cancelled navigation changed the healthy window")
        print("PASS: cancelled provisional navigation is ignored")

        let route = base.appendingPathComponent("assessment/demo")
        web.load(URLRequest(url: route))
        try await eventually("dummy route loads") { web.url == route && !web.isLoading && status.isHidden }
        let before = try await requestMarker(web)
        try check(!before.isEmpty, "Dummy server response marker missing")
        delegate.webView(web, didFailProvisionalNavigation: nil, withError: pageError(route))
        try check(web.isHidden && !status.isHidden && heading(status) == "The window could not load", "Page failure did not present recovery")
        try NavigationHarness.assertDisabled(delegate: delegate, web: web, reason: "page recovery")
        try check(delegate.validateMenuItem(menuItem("reload")), "Recovery reload should remain enabled")
        guard let reload = views(status).compactMap({ $0 as? NSButton }).first(where: { $0.title == "Reload Window" }) else {
            throw HarnessFailure.failed("Actual recovery button missing")
        }
        reload.performClick(nil)
        try await eventually("reload returns to original local route") { web.url == route && !web.isLoading && !web.isHidden && status.isHidden }
        let after = try await requestMarker(web)
        try check(after != before, "Reload did not fetch the local page again")
        print("PASS: page failure → actual Reload button restores local route with a new response")

        delegate.webView(web, didFail: nil, withError: pageError(route))
        try check(!status.isHidden && heading(status) == "The window could not load", "Committed navigation failure lacked recovery")
        reload.performClick(nil)
        try await eventually("committed failure reload recovers") { !web.isLoading && !web.isHidden && status.isHidden }
        print("PASS: committed-navigation failure uses the same recovery")

        let atStop = AddressAtServerStop()
        supervisor.onStop = { [web] in atStop.record(web) }
        supervisor.onUnexpectedExit?("Fixture service stopped.")
        try await eventually("failed service is stopped") { supervisor.stopCount == 1 && !status.isHidden }
        // The page's own timers would otherwise keep asking a port any program can bind once the backend is gone.
        try check(atStop.value == "about:blank" && web.url?.absoluteString == "about:blank",
                  "The window still held the local page when the service was stopped: \(atStop.value ?? "never stopped")")
        try NavigationHarness.assertDisabled(delegate: delegate, web: web, reason: "service failure")
        try check(heading(status) == "The local service stopped", "Runtime failure used a startup heading")
        try check(!views(status).compactMap { ($0 as? NSTextView)?.string ?? ($0 as? NSTextField)?.stringValue }.joined()
                    .contains("Check for Updates…") && views(status).contains { ($0 as? NSTextView)?.string.contains("quit and reopen") == true },
                  "A build that cannot update itself points its failure at Check for Updates…")
        try check(!delegate.validateMenuItem(menuItem("reload")), "Reload enabled after service stopped")
        try check(!delegate.validateMenuItem(menuItem("openInBrowser")), "Browser enabled after service stopped")
        supervisor.onUnexpectedExit?("Duplicate fixture exit.")
        supervisor.onProgress?("Late progress", "Must not replace the failure")
        try await Task.sleep(for: .milliseconds(150))
        try check(supervisor.stopCount == 1 && heading(status) == "The local service stopped", "Duplicate event repeated cleanup or overwrote failure")
        print("PASS: service exit empties the page before the stop, disables actions, stops once, and ignores duplicate/late progress")
    }

    private func exerciseLateStartup() async throws {
        let supervisor = Supervisor(port: port, directory: directory, delayedStart: true)
        let (delegate, web, status) = try launch(supervisor)
        try await eventually("delayed startup enters fake supervisor") { supervisor.startEntered }
        supervisor.onUnexpectedExit?("Fixture startup service exited.")
        try await eventually("startup failure is shown and stopped") {
            supervisor.stopCount == 1 && self.heading(status) == "LoonInspect could not start"
        }
        supervisor.releaseStart.signal()
        try await eventually("fake start returns after failure") { supervisor.startReturned }
        try await Task.sleep(for: .milliseconds(250))
        try check(web.url == nil && !status.isHidden && heading(status) == "LoonInspect could not start", "Late startup callback overwrote failed state")
        try check(supervisor.stopCount == 1 && !delegate.validateMenuItem(menuItem("reload")), "Late startup reenabled actions or repeated stop")
        print("PASS: late successful startup callback cannot replace the failure")
    }

    private func exerciseFind() async throws {
        let (delegate, web, status) = try launch(Supervisor(port: port, directory: directory))
        try await eventually("find fixture loads") { web.url != nil && !web.isLoading && !web.isHidden && status.isHidden }
        try await FindHarness.run(delegate: delegate, web: web)
    }

    private func exerciseNavigation() async throws {
        let supervisor = Supervisor(port: port, directory: directory)
        let (delegate, web, status) = try launch(supervisor)
        try await eventually("initial navigation page loads") { web.url != nil && !web.isLoading && !web.isHidden && status.isHidden }
        try await NavigationHarness.run(delegate: delegate, web: web, supervisor: supervisor)
    }

    private func exerciseUpdateCheckSwitch() async throws {
        let supervisor = Supervisor(port: port, directory: directory)
        let (delegate, web, status) = try launch(supervisor)
        try await eventually("initial dummy page loads") { web.url != nil && !web.isLoading && !web.isHidden && status.isHidden }
        guard let item = NSApp.mainMenu?.items.first?.submenu?.items.first(where: { $0.title == "Check for Updates Daily" }),
              let action = item.action else { throw HarnessFailure.failed("Check for Updates Daily is not in the app menu") }
        try check(delegate.validateMenuItem(item) && item.state == .on, "Check for Updates Daily should start enabled and on")
        let before = try await requestMarker(web)
        let page = web.url
        let atRestart = AddressAtServerStop()
        supervisor.onRestart = { [web] in atRestart.record(web) }
        NSApp.sendAction(action, to: delegate, from: item)
        try await eventually("the change restarts the server, then reloads the page") {
            supervisor.restartCount == 1 && !web.isLoading && !web.isHidden && status.isHidden
        }
        try check(atRestart.value == "about:blank",
                  "The window still held the local page when the server restarted: \(atRestart.value ?? "never restarted")")
        try check(web.url == page, "The restart did not reload the page it replaced: \(web.url?.absoluteString ?? "none")")
        let after = try await requestMarker(web)
        try check(after != before && !supervisor.checksForUpdatesDaily && delegate.validateMenuItem(item) && item.state == .off,
                  "The choice should be stored off, the item read off, and the page be loaded again")
        supervisor.updateCheckSetByEnvironment = true
        try check(!delegate.validateMenuItem(item), "An UPDATE_CHECK in the app's environment should dim the item")
        print("PASS: Check for Updates Daily empties the page, restarts the server once, and reloads the page")
    }

    private func exerciseServerCrash() async throws {
        let supervisor = Supervisor(port: port, directory: directory)
        let (delegate, web, status) = try launch(supervisor)
        let route = URL(string: "http://127.0.0.1:\(port)/assessment/demo")!
        try await eventually("initial dummy page loads") { web.url != nil && !web.isLoading && !web.isHidden && status.isHidden }
        web.load(URLRequest(url: route))
        try await eventually("dummy route loads") { web.url == route && !web.isLoading && status.isHidden }
        let before = try await requestMarker(web)
        let atRestart = AddressAtServerStop()
        let mayRestart = DispatchSemaphore(value: 0)
        supervisor.onRestart = { [web] in atRestart.record(web); mayRestart.wait() }
        let restarted = { (count: Int) in supervisor.restartCount == count && !web.isLoading && !web.isHidden && status.isHidden }

        supervisor.crash()
        try await eventually("a crash begins a restart") { atRestart.value != nil }
        try check(web.isHidden && heading(status) == "Restarting LoonInspect", "The window does not say that the crashed server restarts")
        try check(!delegate.validateMenuItem(menuItem("reload")), "Reload enabled while the crashed server restarts")
        supervisor.onRestart = nil
        mayRestart.signal()
        try await eventually("the crashed server is back") { restarted(1) }
        try check(atRestart.value == "about:blank", "The window still held the local page when the crashed server restarted: \(atRestart.value ?? "never")")
        let after = try await requestMarker(web)
        try check(web.url == route && after != before && supervisor.stopCount == 0, "A crash should load the same page again and stop nothing")
        // The same exit, heard of again after the restart that answered it.
        supervisor.onBackendCrash?()
        try await Task.sleep(for: .milliseconds(150))
        try check(restarted(1), "An exit already answered restarted the server again")
        print("PASS: a crashed server is started again behind an empty page, and the window returns to where it was")

        // While the Mac's display sleeps the server comes back, and the page waits until somebody is there.
        let workspace = NSWorkspace.shared.notificationCenter
        workspace.post(name: NSWorkspace.screensDidSleepNotification, object: nil)
        supervisor.crash()
        try await eventually("a server that crashed under a sleeping display is back") {
            supervisor.restartCount == 2 && !web.isLoading && self.heading(status) == "Workspace hidden"
        }
        try await Task.sleep(for: .milliseconds(200))
        // Loading it would lengthen the session of whoever has left.
        try check(web.isHidden && web.url?.absoluteString == "about:blank", "A restart loaded the page while the display slept: \(web.url?.absoluteString ?? "none")")
        workspace.post(name: NSWorkspace.screensDidWakeNotification, object: nil)
        try await eventually("the page is back after waking") { restarted(2) }

        // The third restart's server ends before the window has heard that it is up, which is one crash too many.
        supervisor.crash(andAfterRestarts: 1)
        try await eventually("the server is left down") { supervisor.stopCount == 1 && self.heading(status) == "The local service stopped" }
        try check(supervisor.restartCount == 3 && web.isHidden, "Expected three restarts, then none: \(supervisor.restartCount)")
        let said = views(status).compactMap { ($0 as? NSTextView)?.string }.joined()
        try check(said.contains("(signal 8). Its log is") && said.contains("started it again 3 times in the last 10 minutes")
                    && said.contains("quit and reopen"), "The failure does not say why the server stays down: \(said)")
        print("PASS: a crash during a restart is not lost, and a fourth crash leaves the server down and says why")

        // One that ends before the window has its port, and whose first restart ends before the window hears that it is up:
        // each exit is answered once.
        let early = Supervisor(port: port, directory: directory, delayedStart: true)
        let (_, page, cover) = try launch(early)
        try await eventually("delayed startup enters fake supervisor") { early.startEntered }
        early.crash(andAfterRestarts: 1)
        early.releaseStart.signal()
        try await eventually("a server that crashed as it came up is started again") {
            early.restartCount == 2 && page.url != nil && !page.isLoading && !page.isHidden && cover.isHidden
        }
        try await Task.sleep(for: .milliseconds(300))
        try check(early.restartCount == 2 && early.stopCount == 0 && !page.isHidden, "Two crashes should be two restarts, and stop nothing: \(early.restartCount)")
        print("PASS: a server that crashed as it came up, and again as it came back, is started again once for each")

        // macOS short of memory can end the page's own process along with the server.
        let up = { (restarts: Int) in early.restartCount == restarts && !page.isLoading && !page.isHidden && cover.isHidden }
        guard let content = page.value(forKey: "_webProcessIdentifier") as? Int32, content > 1 else { throw HarnessFailure.failed("The page has no process") }
        let old = try await requestMarker(page)
        try check(kill(content, SIGKILL) == 0, "The page's process could not be ended")
        early.crash()
        try await eventually("the page is back after both processes ended") { up(3) }
        let new = try await requestMarker(page)
        let another = page.value(forKey: "_webProcessIdentifier") as? Int32 ?? 0
        try check(another > 1 && another != content && !old.isEmpty && !new.isEmpty && new != old,
                  "The page was not loaded again in a process of its own: \(content) \(old), \(another) \(new)")

        // A page that does not load is said to have failed, and is shown all the same if it comes late.
        let held = Supervisor(port: port, directory: directory)
        let (slow, late, notice) = try launch(held)
        try await eventually("initial dummy page loads") { late.url != nil && !late.isLoading && !late.isHidden && notice.isHidden }
        late.load(URLRequest(url: URL(string: "http://127.0.0.1:\(port)/navigation/slow")!))
        try await eventually("the slow page is the window's") { late.url?.path == "/navigation/slow" && !late.isLoading && notice.isHidden }
        slow.openingLimit = 0.5
        _ = slow.perform(NSSelectorFromString("reload"))
        try await eventually("a page that does not load is said to have failed") { late.isHidden && self.heading(notice) == "The window could not load" }
        try check(views(notice).contains { ($0 as? NSButton)?.title == "Reload Window" && !$0.isHidden && ($0 as? NSButton)?.isEnabled == true },
                  "A page that does not load leaves no Reload Window")
        try await eventually("a late page is shown") { !late.isLoading && !late.isHidden && notice.isHidden }
        // Somebody who leaves while it loads: it is given up, and loaded when they are back.
        slow.openingLimit = 30
        _ = slow.perform(NSSelectorFromString("reload"))
        try await Task.sleep(for: .milliseconds(200))
        workspace.post(name: NSWorkspace.screensDidSleepNotification, object: nil)
        try await Task.sleep(for: .milliseconds(2300))
        try check(late.isHidden && late.url?.absoluteString == "about:blank", "A page went on loading for nobody: \(late.url?.absoluteString ?? "none")")
        workspace.post(name: NSWorkspace.screensDidWakeNotification, object: nil)
        try await eventually("the page loads once somebody is back") { late.url?.path == "/navigation/slow" && !late.isLoading && !late.isHidden && notice.isHidden }
        // A failure while it loads stays on the screen, whoever comes and goes.
        _ = slow.perform(NSSelectorFromString("reload"))
        try await Task.sleep(for: .milliseconds(200))
        held.onUnexpectedExit?("Fixture service stopped.")
        try await eventually("the failure is shown") { held.stopCount == 1 && self.heading(notice) == "The local service stopped" }
        workspace.post(name: NSWorkspace.screensDidSleepNotification, object: nil)
        workspace.post(name: NSWorkspace.screensDidWakeNotification, object: nil)
        try await Task.sleep(for: .milliseconds(200))
        try check(late.isHidden && heading(notice) == "The local service stopped", "A display that slept took the failure off the screen: \(heading(notice))")
        print("PASS: the page is back when its process ended with the server's, and one that does not load is said to have failed")

        // A server that does not come back, in a window that has not used its restarts up.
        let gone = Supervisor(port: port, directory: directory)
        let (_, _, ending) = try launch(gone)
        gone.refusal = Supervisor.Refusal(description: "fixture reason")
        try await eventually("the server is up") { ending.isHidden }
        gone.crash()
        try await eventually("a server that does not come back is a failure") { gone.stopCount == 1 && self.heading(ending) == "The local service stopped" }
        try check(views(ending).contains { ($0 as? NSTextView)?.string.contains("stopped unexpectedly, and did not come back: fixture reason") == true },
                  "The failure does not say that the crashed server did not come back")
    }
}

@main
enum Harness {
    @MainActor static func main() {
        guard let defaultStore = class_getClassMethod(WKWebsiteDataStore.self, NSSelectorFromString("defaultDataStore")),
              let ephemeralStore = class_getClassMethod(WKWebsiteDataStore.self, #selector(WKWebsiteDataStore.isolatedTestDataStore)),
              let autosave = class_getInstanceMethod(NSWindow.self, NSSelectorFromString("setFrameAutosaveName:")),
              let noAutosave = class_getInstanceMethod(NSWindow.self, #selector(NSWindow.isolatedTestAutosave(_:))) else {
            fputs("FAIL: could not establish isolated WebKit/preferences behavior\n", stderr)
            exit(1)
        }
        method_exchangeImplementations(defaultStore, ephemeralStore)
        method_exchangeImplementations(autosave, noAutosave)
        let app = NSApplication.shared
        app.setActivationPolicy(.accessory)
        let runner = HarnessRunner()
        app.delegate = runner
        withExtendedLifetime(runner) { app.run() }
    }
}
