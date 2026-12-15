import AppKit
import WebKit

/// In-app update through the real delegate, with a fake updater (#1087): the menu item's state, LoonInspect's
/// own sheets, the line a launch after an update writes, and a quit while a sheet is up. Sparkle is never
/// linked; a test speaks for it through the window the fake was handed.
extension HarnessRunner {
    private func appMenu() -> [NSMenuItem] { NSApp.mainMenu?.items.first?.submenu?.items ?? [] }
    private func menuItem(titled title: String) throws -> NSMenuItem {
        guard let item = appMenu().first(where: { $0.title == title }) else { throw HarnessFailure.failed("\(title) is not in the app menu") }
        return item
    }
    private func available() -> FakeInAppUpdater {
        let updater = FakeInAppUpdater()
        updater.startsWell = true
        return updater
    }

    func exerciseInAppUpdate() async throws {
        try await exerciseCheckForUpdatesItem()
        try await exerciseUpdateSheets()
        try await exerciseLaunchAfterAnUpdate()
        try await exercisePageAsks()
        try await exerciseUpdateAsksFirst()
        try await exerciseManagedUpdates()
    }

    /// Updates an organization manages (#1115). The fake Supervisor stands for the configuration profile: at launch,
    /// arriving or going while LoonInspect runs (reported, as KVO tells it, or not), and at the quit. No preferences are
    /// read or written, and Sparkle is never linked: the fake updater answers as SparkleUpdater does.
    private func exerciseManagedUpdates() async throws {
        let mdm = ManagedSettings.read { _ in ManagedSettings.Read(value: "MDM", forced: true) }
        let none = ManagedSettings.read { _ in ManagedSettings.Read(value: nil, forced: false) }
        let told = ["UPDATE_AUTHORITY": "mdm", "UPDATE_CHECK": "false"]
        let this = InAppUpdate.Build.of(Bundle.main.infoDictionary ?? [:]), next = InAppUpdate.Build(version: "9.8.8", build: "90808.1.1")
        let managedSheet = InAppUpdate.managedSheet(this: this), noLonger = InAppUpdate.noLongerManagedSheet(this: this)
        let sweep = InAppUpdate.RunInProgress(jobId: "0193f1c2-7a10-7000-8000-00000000a003", connection: "Jamf Production",
                                              lockClass: "device_sweep", startedAt: "2026-12-15T04:00:00.000000Z")
        func shown(_ window: NSWindow) -> [String] {
            window.attachedSheet.map { views($0.contentView!).compactMap { ($0 as? NSTextField)?.stringValue } } ?? []
        }
        func close(_ window: NSWindow) async throws {
            views(window.attachedSheet!.contentView!).compactMap { $0 as? NSButton }.first { $0.title == "OK" }?.performClick(nil)
            try await eventually("the sheet closes") { window.attachedSheet == nil }
        }
        func loaded(_ web: WKWebView, _ status: StatusView) async throws {
            try await eventually("the page loads") { web.url != nil && !web.isLoading && !web.isHidden && status.isHidden }
        }
        func capability(_ web: WKWebView) async throws -> String {
            try await web.evaluateJavaScript("String(window.\(InAppUpdate.pageCapability))") as? String ?? "?"
        }
        func launched(_ supervisor: Supervisor, _ updater: FakeInAppUpdater) async throws -> (AppDelegate, WKWebView, StatusView, NSWindow) {
            let (delegate, web, status) = try launch(supervisor, updater: updater)
            try await loaded(web, status)
            guard let window = web.window else { throw HarnessFailure.failed("the web view has no window") }
            return (delegate, web, status, window)
        }

        // At launch: the updater is never started; Check for Updates… is there and says who updates the app, reading no
        // feed; Check for Updates Daily is dimmed and off; the page is told false, and has nothing to post to.
        var supervisor = Supervisor(port: port, directory: directory)
        supervisor.managed = mdm
        var updater = available()
        var (delegate, web, status, window) = try await launched(supervisor, updater)
        try check(updater.starts == 0 && supervisor.log.lines.contains(InAppUpdate.managedOffLine)
                  && supervisor.log.lines.contains("managed settings: a configuration profile sets UpdateAuthority (io.loonsec.looninspect) to MDM"),
                  "A launch with the profile started the updater, or shell.log did not say why not: \(supervisor.log.lines)")
        try check(supervisor.told == told && supervisor.restartCount == 0, "The backend was not told the profile as it started: \(supervisor.told)")
        var said = try await capability(web)
        let handler = try await web.evaluateJavaScript("typeof window.webkit?.messageHandlers?.\(InAppUpdate.pageMessage)") as? String
        try check(said == "false" && handler == "undefined" && supervisor.log.lines.contains(InAppUpdate.managedCapabilityLine),
                  "The page was told \(said), or has something to post to (\(handler ?? "?")), while a profile manages updates")
        let item = try menuItem(titled: "Check for Updates…"), daily = try menuItem(titled: "Check for Updates Daily")
        try check(delegate.validateMenuItem(item) && !delegate.validateMenuItem(daily) && daily.state == .off,
                  "Check for Updates… is dimmed, or Check for Updates Daily is not dimmed and off, while a profile manages updates")
        NSApp.sendAction(item.action!, to: delegate, from: item)
        try await eventually("Check for Updates… says who updates the app") { shown(window).contains(managedSheet.message) }
        try check(shown(window).contains(managedSheet.title) && updater.checks == 0 && updater.starts == 0,
                  "Check for Updates… read the feed or started the updater while a profile manages updates")
        try await close(window)
        print("PASS: with a profile's UpdateAuthority MDM at launch, the updater is never started, the backend is told UPDATE_AUTHORITY=mdm and UPDATE_CHECK=false, the page is told false, Check for Updates Daily is dimmed and off, and Check for Updates… says who updates the app and reads no feed")

        // The profile removed while LoonInspect runs, as KVO reports it: the backend restarts told Check for Updates Daily
        // again, the item is on again, and Check for Updates… says to reopen: the updater was not started at this launch.
        supervisor.managed = none
        try await eventually("the server restarts without the profile") {
            supervisor.restartCount == 1 && !web.isLoading && !web.isHidden && status.isHidden
        }
        try check(supervisor.told == [:] && supervisor.log.lines.contains(InAppUpdate.unmanagedNowLine(updaterStarted: false)),
                  "The backend was not told the profile is gone, or shell.log did not say it: \(supervisor.told)")
        try check(delegate.validateMenuItem(daily) && daily.state == .on && delegate.validateMenuItem(item),
                  "Check for Updates Daily did not come back on once the profile was removed")
        NSApp.sendAction(item.action!, to: delegate, from: item)
        try await eventually("Check for Updates… says to reopen") { shown(window).contains(noLonger.message) }
        try check(updater.starts == 0 && updater.checks == 0, "The updater was started or asked after the profile went")
        try await close(window)
        print("PASS: a profile removed while LoonInspect runs restarts the backend told Check for Updates Daily, which is the person's own again, and Check for Updates… says to reopen")

        // Not managed at launch, with an update downloaded and waiting at Ready to Install, unanswered. A profile arrives,
        // reported: the update is cancelled before any quit could install it, the person reads why, the backend restarts
        // told the profile, the page is told false, and Check for Updates… and the page say who updates the app.
        supervisor = Supervisor(port: port, directory: directory)
        updater = available()
        updater.waitingToInstall = .init(build: next, relaunches: false)
        (delegate, web, status, window) = try await launched(supervisor, updater)
        said = try await capability(web)
        try check(said == "true" && updater.starts == 1, "A launch without the profile did not start the updater, or told the page \(said)")
        supervisor.managed = mdm
        try await eventually("the waiting update is cancelled, and the sheet says why") { shown(window).contains(managedSheet.message) }
        try check(updater.drops == 1 && updater.waitingToInstall == nil
                  && supervisor.log.lines.contains(InAppUpdate.droppedLine(.cancelled(next), this: this))
                  && supervisor.log.lines.contains(InAppUpdate.managedNowLine), "The waiting update was not cancelled, or shell.log did not say it")
        try await close(window)
        try await eventually("the server restarts told the profile") {
            supervisor.restartCount == 1 && !web.isLoading && !web.isHidden && status.isHidden
        }
        said = try await capability(web)
        try check(supervisor.told == told && said == "false", "The backend was told \(supervisor.told), or the page \(said), after the profile came")
        let current = try menuItem(titled: "Check for Updates…"), currentDaily = try menuItem(titled: "Check for Updates Daily")
        try check(delegate.validateMenuItem(current) && !delegate.validateMenuItem(currentDaily) && currentDaily.state == .off,
                  "The menu did not follow the profile that came")
        NSApp.sendAction(current.action!, to: delegate, from: current)
        try await eventually("Check for Updates… says who updates the app") { shown(window).contains(managedSheet.message) }
        try await close(window)
        _ = try await web.evaluateJavaScript("window.webkit.messageHandlers.\(InAppUpdate.pageMessage).postMessage(null); true")
        try await eventually("the page's request is said, and answered with the sheet") {
            supervisor.log.lines.contains(InAppUpdate.pageAsked(notPassedOn: InAppUpdate.managedReason)) && shown(window).contains(managedSheet.message)
        }
        try await close(window)
        try check(updater.checks == 0, "The updater was asked while a profile manages updates")
        // The quit: nothing waits any more, so nothing is asked, even with a run in progress, and nothing is installed.
        supervisor.runsAnswer = .runs([sweep])
        try check(delegate.applicationShouldTerminate(NSApp) == .terminateLater && supervisor.runsAsked == 0 && window.attachedSheet == nil,
                  "The quit after a cancelled update asked, or was held")
        try await eventually("the quit stops the server") { supervisor.stopCount == 1 }
        print("PASS: a profile that arrives while an update waits at Ready to Install cancels it with its sheet and line, restarts the backend told it, tells the page false, and the quit then installs nothing and asks nothing")

        // A profile macOS does not report to the running app is read at the quit. Ready to Install unanswered: cancelled,
        // with no sheet and no question. Install and Relaunch answered: under way, so it goes in, and shell.log says why.
        supervisor = Supervisor(port: port, directory: directory)
        updater = available()
        updater.waitingToInstall = .init(build: next, relaunches: false)
        (delegate, web, status, window) = try await launched(supervisor, updater)
        supervisor.unreported(mdm)
        supervisor.runsAnswer = .runs([sweep])
        try check(delegate.applicationShouldTerminate(NSApp) == .terminateLater && supervisor.runsAsked == 0 && window.attachedSheet == nil
                  && updater.waitingToInstall == nil && supervisor.log.lines.contains(InAppUpdate.droppedLine(.cancelled(next), this: this)),
                  "An unreported profile did not cancel the unanswered update at the quit: \(supervisor.log.lines.suffix(3))")
        try await eventually("the quit stops the server") { supervisor.stopCount == 1 }
        try check(supervisor.restartCount == 0, "The quit restarted the backend for the profile")
        supervisor = Supervisor(port: port, directory: directory)
        updater = available()
        updater.waitingToInstall = .init(build: next, relaunches: true)
        (delegate, web, status, window) = try await launched(supervisor, updater)
        supervisor.unreported(mdm)
        try check(delegate.applicationShouldTerminate(NSApp) == .terminateLater && supervisor.runsAsked == 1
                  && updater.waitingToInstall != nil && supervisor.log.lines.contains(InAppUpdate.droppedLine(.underway(next), this: this)),
                  "An update under way was stopped, or shell.log did not say why it went ahead: \(supervisor.log.lines.suffix(3))")
        try await eventually("the quit stops the server") { supervisor.stopCount == 1 }
        print("PASS: a profile macOS did not report is read at the quit: an unanswered update is cancelled without a question, and one whose Install and Relaunch was answered goes ahead, said in shell.log")
    }

    /// The window's page asks (#1088): what the shell tells it this window can do, who may ask, and that a message is a
    /// person asking and nothing more. The page here is the harness's fixture; the frontend's side is its component tests.
    private func exercisePageAsks() async throws {
        let capability = """
            (() => { const d = Object.getOwnPropertyDescriptor(window, "\(InAppUpdate.pageCapability)");
                     return d ? JSON.stringify([d.value, d.writable, d.configurable]) : "not defined"; })()
            """
        func read(_ web: WKWebView, _ script: String) async throws -> String { try await web.evaluateJavaScript(script) as? String ?? "?" }
        func ask(_ web: WKWebView, _ body: String) async throws {
            _ = try await web.evaluateJavaScript("window.webkit.messageHandlers.\(InAppUpdate.pageMessage).postMessage(\(body)); true")
        }
        func loaded(_ web: WKWebView, _ status: StatusView) async throws {
            try await eventually("the page loads") { web.url != nil && !web.isLoading && !web.isHidden && status.isHidden }
        }
        let forged = "{version: 'v9.9.9', url: 'https://example.invalid/evil.zip'}"

        // A build whose updater is off, as every build with update-feed.conf's empty key: false, and nothing to post to.
        let off = Supervisor(port: port, directory: directory)
        var (delegate, web, status) = try launch(off)
        try await loaded(web, status)
        var said = try await read(web, capability)
        try check(said == "[false,false,false]", "A build whose updater is off told its page \(said)")
        said = try await read(web, "typeof window.webkit?.messageHandlers?.\(InAppUpdate.pageMessage)")
        try check(said == "undefined", "The page of a build whose updater is off has something to post to: \(said)")
        try check(off.log.lines.contains(InAppUpdate.capabilityLine(canUpdate: false)), "shell.log did not say the page was told false, and why")

        // One that updates itself: true and read-only; a message from its main frame is Check for Updates…, the same entry.
        let supervisor = Supervisor(port: port, directory: directory)
        let updater = available()
        (delegate, web, status) = try launch(supervisor, updater: updater)
        try await loaded(web, status)
        said = try await read(web, capability)
        try check(said == "[true,false,false]", "A build that updates itself told its page \(said)")
        try check(supervisor.log.lines.contains(InAppUpdate.capabilityLine(canUpdate: true)), "shell.log did not say the page was told true")
        try await ask(web, "null")
        try await eventually("the page's message reaches Check for Updates…") { updater.checks == 1 }
        // A version and an address in it change nothing: the same line, one more check, and neither is printed.
        try await ask(web, forged)
        try await eventually("a message with a version and an address in it is a person asking") { updater.checks == 2 }
        try check(supervisor.log.lines.filter { $0 == InAppUpdate.pageAsked(notPassedOn: nil) }.count == 2, "shell.log did not say twice that the page asked")
        // Behind the menu item's own test: while the updater is busy, as when the item is dimmed, nothing more is asked.
        updater.canCheck = false
        try await ask(web, "null")
        let busy = InAppUpdate.pageAsked(notPassedOn: "a check, a download or an install is already under way, as when "
            + "LoonInspect › Check for Updates… is dimmed")
        try await eventually("a message while the updater is busy is said") { supervisor.log.lines.contains(busy) }
        try check(updater.checks == 2, "A message while the updater was busy asked it")
        updater.canCheck = true
        print("PASS: the page is told false where the updater is off and true where it started, read-only; a message from its main frame is Check for Updates…, the same entry and the same test, whatever it carries")

        // A frame inside the page: not given the value, and refused with its line.
        let base = web.url!, fixture = URL(string: "/navigation/one", relativeTo: web.url!)!.absoluteURL
        web.load(URLRequest(url: fixture))
        try await eventually("the fixture with a frame loads") { web.url == fixture && !web.isLoading }
        _ = try await web.evaluateJavaScript("window.childUpdatePosted = false; "
            + "document.getElementById('child-theme').src = '/navigation/frame?update=1'; true")
        let deadline = Date().addingTimeInterval(8)
        while try await read(web, "String(window.childUpdatePosted)") != "true" {
            if Date() > deadline { throw HarnessFailure.failed("The frame inside the page did not post its message") }
            try await Task.sleep(for: .milliseconds(25))
        }
        let fromFrame = InAppUpdate.pageRefusal(mainFrame: false, scheme: "http", host: "127.0.0.1", port: port, instancePort: port)!
        try await eventually("the frame's message is refused") { supervisor.log.lines.contains(fromFrame) }
        said = try await read(web, "String(document.getElementById('child-theme').contentWindow.\(InAppUpdate.pageCapability))")
        try check(said == "undefined" && updater.checks == 2, "A frame inside the page was told \(said), or asked (\(updater.checks))")

        // Another origin. The window opens no other http page (Open in Browser's job), so a page with none of its own.
        web.loadHTMLString("<!doctype html><title>Not the instance</title><body>elsewhere</body>", baseURL: nil)
        try await eventually("the page off the instance's origin loads") { web.url?.absoluteString == "about:blank" && !web.isLoading }
        said = try await read(web, InAppUpdate.capabilityScript(canUpdate: true, port: port) + "; typeof window.\(InAppUpdate.pageCapability)")
        try check(said == "undefined", "The value was defined off the instance's origin: \(said)")
        try await ask(web, forged)
        try await eventually("a message from another origin is refused") {
            supervisor.log.lines.contains { $0.hasPrefix("in-app update: refused a request to check for updates from a page ") }
        }
        try check(updater.checks == 2 && !supervisor.log.lines.contains { $0.contains("9.9.9") || $0.contains("example.invalid") },
                  "A message from another origin asked, or what a message carried was printed")
        // Another host, port or scheme is refused alike, and the main frame of this instance's own page is not.
        try check(InAppUpdate.pageRefusal(mainFrame: true, scheme: "http", host: "localhost", port: port, instancePort: port)?
                    .contains("from a page on http://localhost:\(port): only the window's own page, in its main frame on http://127.0.0.1:\(port), may ask") == true
                  && InAppUpdate.pageRefusal(mainFrame: true, scheme: "http", host: "127.0.0.1", port: port + 1, instancePort: port) != nil
                  && InAppUpdate.pageRefusal(mainFrame: true, scheme: "https", host: "127.0.0.1", port: port, instancePort: port) != nil
                  && InAppUpdate.pageRefusal(mainFrame: true, scheme: "http", host: "127.0.0.1", port: port, instancePort: nil) != nil
                  && InAppUpdate.pageRefusal(mainFrame: true, scheme: "http", host: "127.0.0.1", port: port, instancePort: port) == nil,
                  "Another host, port or scheme is not told from this instance's own page")
        print("PASS: a frame inside the page and a page off the instance's origin get no value, and their messages are refused, each with its line and never what it carried")

        // What a check found, told to the page: nothing newer in the feed; a newer one this Mac cannot run is not that.
        web.load(URLRequest(url: base))
        try await eventually("the page loads again") { web.url == base && !web.isLoading }
        _ = try await web.evaluateJavaScript("window.told = []; for (const e of [\"\(InAppUpdate.pageAskedEvent)\", "
            + "\"\(InAppUpdate.pageNotOfferedEvent)\"]) addEventListener(e, () => told.push(e)); true")
        guard let ui = updater.ui, let window = web.window else { throw HarnessFailure.failed("The updater was not handed the window") }
        let this = InAppUpdate.Build.of(Bundle.main.infoDictionary ?? [:]), newer = InAppUpdate.Build(version: "9.9.0", build: "90900.1.1")
        for (reason, latest) in [(1, this), (3, newer)] {
            ui.showUpdateSheet(InAppUpdate.nothingToInstall(reason: reason, latest: latest, this: this, feed: nil)) {}
            try await eventually("the sheet is on the window") { window.attachedSheet != nil }
            views(window.attachedSheet!.contentView!).compactMap { $0 as? NSButton }.first { $0.title == "OK" }?.performClick(nil)
            try await eventually("the sheet closes") { window.attachedSheet == nil }
        }
        let item = try menuItem(titled: "Check for Updates…")
        NSApp.sendAction(item.action!, to: delegate, from: item)
        let both = "[\"\(InAppUpdate.pageNotOfferedEvent)\",\"\(InAppUpdate.pageAskedEvent)\"]"
        let told = Date().addingTimeInterval(8)
        while case let events = try await read(web, "JSON.stringify(told)"), events != both {
            if Date() > told { throw HarnessFailure.failed("The page was told \(events), not \(both)") }
            try await Task.sleep(for: .milliseconds(25))
        }
        try check(supervisor.log.lines.filter { $0 == InAppUpdate.notOfferedLine }.count == 1 && updater.checks == 3,
                  "shell.log did not say once that the page was told the feed offers nothing newer")
        print("PASS: the page is told when a person's check finds nothing newer in the feed, not when the newer one cannot run here, and when a check begins; shell.log says it")
    }

    private func exerciseCheckForUpdatesItem() async throws {
        let supervisor = Supervisor(port: port, directory: directory, delayedStart: true)
        let updater = available()
        let (delegate, web, status) = try launch(supervisor, updater: updater)
        let item = try menuItem(titled: "Check for Updates…"), daily = try menuItem(titled: "Check for Updates Daily")
        // The updater started before the server: a person can ask while it is still starting.
        try await eventually("the server is starting") { supervisor.startEntered && !supervisor.startReturned }
        try check(delegate.validateMenuItem(item), "Check for Updates… is dimmed while the server starts")
        NSApp.sendAction(item.action!, to: delegate, from: item)
        try check(updater.checks == 1, "Check for Updates… did not ask the updater while the server started")
        supervisor.releaseStart.signal()
        try await eventually("the page loads") { web.url != nil && !web.isLoading && !web.isHidden && status.isHidden }

        // Off means the app asks nothing on its own; a click is a person asking (ruled on #1074, 2026-12-05).
        NSApp.sendAction(daily.action!, to: delegate, from: daily)
        try await eventually("Check for Updates Daily off restarts the server") {
            supervisor.restartCount == 1 && !web.isLoading && !web.isHidden && status.isHidden
        }
        supervisor.updateCheckSetByEnvironment = true
        try check(!supervisor.checksForUpdatesDaily && !delegate.validateMenuItem(daily) && delegate.validateMenuItem(item),
                  "Check for Updates… should work with Check for Updates Daily off and UPDATE_CHECK in the app's environment")
        NSApp.sendAction(item.action!, to: delegate, from: item)
        try check(updater.checks == 2, "Check for Updates… did not ask with the daily check off")

        // Dimmed while the updater is busy with a check, a download or an install of its own.
        updater.canCheck = false
        try check(!delegate.validateMenuItem(item), "Check for Updates… is not dimmed while the updater is busy")
        NSApp.sendAction(item.action!, to: delegate, from: item)
        try check(updater.checks == 2, "A dimmed Check for Updates… asked the updater")
        updater.canCheck = true

        // A release whose server stopped can still be replaced: the updater does not need it.
        supervisor.onUnexpectedExit?("Fixture service stopped.")
        try await eventually("the service failure is shown") { supervisor.stopCount == 1 && !status.isHidden }
        let failure = views(status).compactMap { ($0 as? NSTextView)?.string ?? ($0 as? NSTextField)?.stringValue }.joined(separator: "\n")
        try check(failure.contains("quit and reopen LoonInspect, or choose LoonInspect › Check for Updates… for a newer release."),
                  "The failure does not point at Check for Updates…: \(failure)")
        try check(delegate.validateMenuItem(item), "Check for Updates… is dimmed after the local service stopped")
        NSApp.sendAction(item.action!, to: delegate, from: item)
        try check(updater.checks == 3, "Check for Updates… did not ask after the local service stopped")
        print("PASS: Check for Updates… asks while the server starts, with the daily check off or UPDATE_CHECK set, and after a failure; dimmed only while the updater is busy")
    }

    private func exerciseUpdateSheets() async throws {
        let supervisor = Supervisor(port: port, directory: directory)
        let updater = available()
        let (_, web, status) = try launch(supervisor, updater: updater)
        try await eventually("the page loads") { web.url != nil && !web.isLoading && !web.isHidden && status.isHidden }
        guard let ui = updater.ui, let window = web.window else { throw HarnessFailure.failed("The updater was not handed the window") }
        let this = InAppUpdate.Build(version: "1.6.0", build: "10600.72.1"), next = InAppUpdate.Build(version: "1.6.1", build: "10601.80.1")
        let feed = InAppUpdate.feed(info: [InAppUpdate.feedKey: "https://github.com/LoonSecIO/LoonInspect/releases/latest/download/appcast.xml"],
                                    environment: [:])
        func failed(_ code: Int, _ stage: InAppUpdate.Stage, _ said: String = "The network connection was lost.") -> InAppUpdate.Sheet {
            InAppUpdate.failure(code: code, stage: stage, said: said, sparkleSaid: "Sparkle's own sentence.", feed: feed, this: this,
                                approval: .folder("/Applications"))
        }
        let sheets: [(String, InAppUpdate.Sheet, String)] = [
            ("an unanswered feed", failed(1002, .checking, "Could not connect to the server."),
             "could not read its update feed at github.com (Could not connect to the server). Nothing was changed. Check this Mac's connection and that github.com and release-assets.githubusercontent.com are allowed"),
            ("an unsigned feed", failed(3001, .checking), "did not carry LoonSec's signature, so LoonInspect did not read it. Nothing was downloaded."),
            ("a changed archive", failed(3001, .unpacking(next)), "was thrown away before it was unpacked. 1.6.0 (10600.72.1) is still installed and running."),
            ("a cut download", failed(2001, .downloading(next)), "The download of 1.6.1 (10601.80.1) stopped: The network connection was lost. Nothing was changed."),
            ("a cancelled permission prompt", failed(4007, .unpacking(next)), "macOS's permission prompt was cancelled. An administrator has to approve it because this account cannot change the folder it is in (/Applications)."),
            ("an installer that did not start", failed(4005, .installing(next), "Operation not permitted"), "macOS did not let LoonInspect start its installer (Operation not permitted). Nothing was changed."),
            ("the disk image", failed(1003, .checking), "Sparkle's own sentence."),
            ("any other failure", failed(4006, .installing(next)), "Check for Updates… stopped (Sparkle error 4006): Sparkle's own sentence. Nothing was changed: 1.6.0 (10600.72.1) is still installed and running."),
            ("nothing to install", InAppUpdate.nothingToInstall(reason: 1, latest: this, this: this, feed: feed),
             "1.6.0 (10600.72.1) is the newest version LoonInspect's signed update feed offers, so there is nothing to install."),
            ("an update waiting for the quit", InAppUpdate.installsAtQuit(next), "1.6.1 (10601.80.1) is downloaded and will be installed when LoonInspect quits: now, with Install and Relaunch, or at the next quit."),
        ]
        for (what, sheet, words) in sheets {
            try check(sheet.message.contains(words), "\(what): the sheet does not say \"\(words)\": \(sheet.message)")
            var answered = 0
            ui.showUpdateSheet(sheet) { answered += 1 }
            try await eventually("\(what): its sheet is on the window") { window.attachedSheet != nil }
            guard let content = window.attachedSheet?.contentView else { throw HarnessFailure.failed("\(what): the sheet has no content") }
            let texts = views(content).compactMap { ($0 as? NSTextField)?.stringValue }
            try check(texts.contains(sheet.title) && texts.contains(sheet.message), "\(what): the sheet shows \(texts)")
            // On the window and not an app-modal alert, which would hold every other event, Quit included.
            try check(NSApp.modalWindow == nil, "\(what): the sheet runs an app-modal session")
            try check(supervisor.log.lines.contains(sheet.logLine), "\(what): shell.log did not get the sheet's line")
            guard let ok = views(content).compactMap({ $0 as? NSButton }).first(where: { $0.title == "OK" }) else {
                throw HarnessFailure.failed("\(what): the sheet has no OK button")
            }
            ok.performClick(nil)
            try await eventually("\(what): the sheet closes, answered once") { window.attachedSheet == nil && answered == 1 }
        }
        print("PASS: each failure, nothing to install and an update waiting for the quit are LoonInspect's own sheets, with their words, in shell.log, answered once")
    }

    private func exerciseLaunchAfterAnUpdate() async throws {
        let support = directory.appendingPathComponent("after-an-update", isDirectory: true)
        try FileManager.default.createDirectory(at: support, withIntermediateDirectories: true)
        let record = support.appendingPathComponent(InAppUpdate.attemptFileName)
        // The harness's own Info.plist says what "this build" is (run.py): 9.8.7 (90807.1.1).
        let this = InAppUpdate.Build.of(Bundle.main.infoDictionary ?? [:])
        let asked = InAppUpdate.Build(version: "9.8.8", build: "90808.1.1")
        try check(this == InAppUpdate.Build(version: "9.8.7", build: "90807.1.1"), "The harness bundle is \(this), not 9.8.7 (90807.1.1)")

        // The answer Install writes the attempt beside the data, with what the app's environment would lose.
        let asking = Supervisor(port: port, directory: support)
        asking.environment = ["UPDATE_CHECK": "false", "UPDATE_CHECK_URL": "http://127.0.0.1:9/v1/update", "PATH": "/usr/bin"]
        let updater = available()
        _ = try launch(asking, updater: updater)
        updater.ui?.personAnsweredInstall(asked)
        let written = try JSONDecoder().decode(InAppUpdate.Attempt.self, from: Data(contentsOf: record))
        try check(written.from == this && written.asked == asked
                  && written.carried == ["UPDATE_CHECK": "false", "UPDATE_CHECK_URL": "http://127.0.0.1:9/v1/update"],
                  "The record of the attempt reads \(written)")
        let mode = (try FileManager.default.attributesOfItem(atPath: record.path)[.posixPermissions] as? NSNumber)?.intValue
        try check(mode == 0o600, "The record of the attempt is mode \(String(mode ?? 0, radix: 8)), not 600")

        // The next launch is not the version asked for: shell.log and the page say so, and the environment is carried.
        let notIt = try await launchAfter(support)
        try check(notIt.line == "in-app update: the update of \(written.at) set out to replace \(this) with \(asked), and this is \(this). "
                  + "Nothing outside the app was changed. Choose LoonInspect › Check for Updates… to ask again, or take the release's "
                  + "disk image by hand (docs/troubleshooting.md §51).", "A launch that is not the version asked for said: \(notIt.line ?? "nothing")")
        try check(notIt.page?["installed"] as? Bool == false && notIt.page?["asked"] as? String == "9.8.8"
                  && notIt.page?["askedBuild"] as? String == "90808.1.1" && notIt.page?["nowBuild"] as? String == "90807.1.1"
                  && notIt.page?["at"] as? String == written.at && notIt.readOnly, "The page was told \(String(describing: notIt.page))")
        try check(notIt.carried == written.carried, "The launch after the update did not carry \(written.carried)")
        try check(!FileManager.default.fileExists(atPath: record.path), "The launch after the update left the record to be read again")

        // An attempt that asked for this very build: it is the version asked for.
        let earlier = InAppUpdate.Build(version: "9.8.6", build: "90806.1.1")
        let installed = try InAppUpdate.recordAttempt(asked: this, from: earlier, environment: [:], in: support)
        let isIt = try await launchAfter(support)
        try check(isIt.line == "in-app update: this is \(this), the version the update of \(installed.at) asked for, in place of \(earlier).",
                  "A launch that is the version asked for said: \(isIt.line ?? "nothing")")
        try check(isIt.page?["installed"] as? Bool == true && isIt.page?["from"] as? String == "9.8.6" && isIt.carried.isEmpty,
                  "The page was told \(String(describing: isIt.page))")

        // No attempt: nothing is said and nothing handed to the page. One that does not read as one is removed, and said so.
        let none = try await launchAfter(support)
        try check(none.line == nil && none.page == nil, "A launch with no attempt said \(none.line ?? "nothing") and told the page \(String(describing: none.page))")
        try Data(#"{"at": "never", "from": {"version": "1", "build": "1"}, "asked": {"version": "2", "build": "2"}, "carried": {"PATH": "/x"}}"#.utf8).write(to: record)
        let unreadable = try await launchAfter(support)
        try check(unreadable.line?.hasPrefix("in-app update: \(InAppUpdate.attemptFileName) beside the data does not read as an update's record") == true
                  && unreadable.page == nil && unreadable.carried.isEmpty && !FileManager.default.fileExists(atPath: record.path),
                  "A record that does not read as one gave \(unreadable.line ?? "nothing")")

        // Install answered, then the attempt ended with nothing installed, as SparkleUpdater ends it for a failure, for
        // Skip and for the Cancel of Sparkle's download window: the next launch is an ordinary one, with nothing to say.
        let cancelling = Supervisor(port: port, directory: support)
        cancelling.environment = ["UPDATE_CHECK": "false", "UPDATE_CHECK_URL": "http://127.0.0.1:9/v1/update"]
        let cancelled = available()
        _ = try launch(cancelling, updater: cancelled)
        cancelled.ui?.personAnsweredInstall(asked)
        try check(FileManager.default.fileExists(atPath: record.path), "Install did not write the record of the attempt")
        cancelled.ui?.updateAttemptEnded()
        let ordinary = try await launchAfter(support)
        try check(!FileManager.default.fileExists(atPath: record.path) && ordinary.line == nil && ordinary.page == nil && ordinary.carried.isEmpty,
                  "A launch after an attempt that ended with nothing installed said \(ordinary.line ?? "nothing"), told the page "
                  + "\(String(describing: ordinary.page)) and carried \(ordinary.carried)")
        print("PASS: Install writes the attempt beside the data; the next launch says, in shell.log and to the page, that it is the version asked for or that it is not, and carries UPDATE_CHECK and UPDATE_CHECK_URL once; an attempt that ended with nothing installed leaves the next launch nothing to say or carry")
    }

    /// An update asks first (#1089): at the quit that installs it, the real delegate asks the fake server whether a
    /// collection run is in progress. AppKit's own quit is used once, with the delegate under test as the app's, to
    /// show the quit called off for the question; otherwise a test asks the delegate as AppKit would, and a quit the
    /// delegate makes reaches this runner, which counts it and calls it off.
    private func exerciseUpdateAsksFirst() async throws {
        let next = InAppUpdate.Build(version: "9.8.8", build: "90808.1.1")
        let sweep = InAppUpdate.RunInProgress(jobId: "0193f1c2-7a10-7000-8000-00000000a001", connection: "Jamf Production",
                                              lockClass: "device_sweep", startedAt: "2026-12-10T04:00:00.000000Z")
        let catalog = InAppUpdate.RunInProgress(jobId: "0193f1c2-7a10-7000-8000-00000000a002", connection: "Jamf Test",
                                                lockClass: "catalog", startedAt: "2026-12-10T04:00:30.000000Z")
        let ruled = "A collection run is in progress on Jamf Production. Updating now stops it. What it has already written "
            + "is kept, and it runs again on its schedule."
        func waiting(_ answer: InAppUpdate.RunsAnswer, relaunches: Bool = true) async throws -> (AppDelegate, Supervisor, NSWindow) {
            let supervisor = Supervisor(port: port, directory: directory)
            supervisor.runsAnswer = answer
            let updater = available()
            updater.waitingToInstall = .init(build: next, relaunches: relaunches)
            let (delegate, web, status) = try launch(supervisor, updater: updater)
            try await eventually("the page loads") { web.url != nil && !web.isLoading && !web.isHidden && status.isHidden }
            delegate.afterThisRunPoll = 0.05
            guard let window = web.window else { throw HarnessFailure.failed("the web view has no window") }
            return (delegate, supervisor, window)
        }
        func question(_ window: NSWindow) throws -> (texts: [String], buttons: [NSButton]) {
            guard let content = window.attachedSheet?.contentView else { throw HarnessFailure.failed("no sheet is on the window") }
            return (views(content).compactMap { ($0 as? NSTextField)?.stringValue }, views(content).compactMap { $0 as? NSButton })
        }
        func choose(_ title: String, on window: NSWindow) throws {
            guard let button = try question(window).buttons.first(where: { $0.title == title }) else {
                throw HarnessFailure.failed("the question has no \(title)")
            }
            button.performClick(nil)
        }

        // No run in progress: nothing new is shown, and the quit goes ahead.
        var (delegate, supervisor, window) = try await waiting(.runs([]))
        try check(delegate.applicationShouldTerminate(NSApp) == .terminateLater && window.attachedSheet == nil && supervisor.runsAsked == 1,
                  "With no run in progress the quit did not go ahead without a sheet")
        try check(supervisor.log.lines.contains("in-app update: no collection run is in progress, so nothing was asked; 9.8.8 (90808.1.1) "
                  + "goes in at this quit, and LoonInspect reopens"), "shell.log did not say that nothing was asked: \(supervisor.log.lines)")
        try await eventually("the quit stops the server") { supervisor.stopCount == 1 }

        // A server that does not answer: no sheet, and shell.log says it did not ask and why.
        (delegate, supervisor, window) = try await waiting(.noAnswer("the local server did not answer (The request timed out.)"), relaunches: false)
        try check(delegate.applicationShouldTerminate(NSApp) == .terminateLater && window.attachedSheet == nil,
                  "A server that did not answer held the quit")
        try check(supervisor.log.lines.contains("in-app update: 9.8.8 (90808.1.1) goes in at this quit without asking whether a collection "
                  + "run is in progress: the local server did not answer (The request timed out.). A run in progress ends interrupted "
                  + "(docs/runs.md §2)"), "shell.log did not say why nothing was asked: \(supervisor.log.lines)")

        // A run in progress, through AppKit's own quit (Install and Relaunch's): called off, and the question is asked.
        (delegate, supervisor, window) = try await waiting(.runs([sweep]))
        NSApp.delegate = delegate
        CFRunLoopPerformBlock(CFRunLoopGetMain(), CFRunLoopMode.commonModes.rawValue) { MainActor.assumeIsolated { NSApp.terminate(nil) } }
        CFRunLoopWakeUp(CFRunLoopGetMain())
        try await eventually("AppKit's quit is called off for the question") { window.attachedSheet != nil }
        NSApp.delegate = self
        let sheet = InAppUpdate.runQuestion([sweep], waiting: .init(build: next, relaunches: true))
        var asked = try question(window)
        try check(sheet.message == ruled + " After This Run waits until no collection run is in progress; then LoonInspect installs "
                  + "9.8.8 (90808.1.1) and reopens.", "The question does not say the finding's sentence and the promise: \(sheet.message)")
        try check(asked.texts.contains("A collection run is in progress") && asked.texts.contains(sheet.message)
                  && asked.buttons.map(\.title) == ["Update Now", "After This Run"], "The question shows \(asked.texts), \(asked.buttons.map(\.title))")
        try check(NSApp.modalWindow == nil, "The question runs an app-modal session")
        try check(supervisor.log.lines.contains(sheet.logLine), "shell.log did not get the question as shown")
        // Update Now goes on: the delegate quits, and the quit that follows asks nothing again and stops the server.
        var quits = quitsAsked
        try choose("Update Now", on: window)
        try await eventually("Update Now quits") { self.quitsAsked == quits + 1 && window.attachedSheet == nil }
        try check(supervisor.log.lines.contains("in-app update: Update Now was chosen; the device sweep on Jamf Production (job "
                  + "\(sweep.jobId), since \(sweep.startedAt)) ends interrupted (docs/runs.md §2), and 9.8.8 (90808.1.1) goes in at the "
                  + "quit that follows, and LoonInspect reopens"), "shell.log did not say Update Now")
        try check(delegate.applicationShouldTerminate(NSApp) == .terminateLater && supervisor.runsAsked == 1, "Update Now's quit asked again")
        try await eventually("Update Now's quit stops the server") { supervisor.stopCount == 1 }
        print("PASS: an update asks first at the quit: no run, nothing shown; no answer, shell.log says why; a run, AppKit's quit called off for LoonInspect's own sheet with the finding's sentence and the connection's name; Update Now goes on")

        // After This Run holds the update, through another run that starts meanwhile, then does what it said.
        (delegate, supervisor, window) = try await waiting(.runs([sweep]), relaunches: false)
        try check(delegate.applicationShouldTerminate(NSApp) == .terminateCancel, "A person's quit with a run in progress was not called off")
        try await eventually("the question is on the window") { window.attachedSheet != nil }
        asked = try question(window)
        let promise = "LoonInspect quits, and 9.8.8 (90808.1.1) is installed as it quits"
        try check(asked.texts.contains(ruled + " After This Run waits until no collection run is in progress; then \(promise)."),
                  "The question at a person's quit does not promise the quit: \(asked.texts)")
        quits = quitsAsked
        try choose("After This Run", on: window)
        try await eventually("the wait asks again") { supervisor.runsAsked >= 4 }
        try check(quitsAsked == quits && supervisor.stopCount == 0 && window.attachedSheet == nil, "After This Run did not hold the update")
        try check(supervisor.log.lines.contains { $0.hasPrefix("in-app update: After This Run was chosen; waiting from ")
                  && $0.contains("(now the device sweep on Jamf Production (job \(sweep.jobId), since \(sweep.startedAt))), asking every 1 s; "
                  + "then \(promise). A quit meanwhile installs it at once") }, "shell.log did not say when the wait began and what it promised")
        supervisor.runsAnswer = .runs([sweep, catalog])
        try await eventually("a run that starts while it waits is named") {
            supervisor.log.lines.contains { $0.hasPrefix("in-app update: still waiting (since ") && $0.hasSuffix(
                "another collection run started meanwhile, the catalog refresh on Jamf Test (job \(catalog.jobId), since \(catalog.startedAt))") }
        }
        supervisor.runsAnswer = .runs([catalog])
        try await Task.sleep(for: .milliseconds(200))
        try check(quitsAsked == quits, "After This Run went on while a run that started meanwhile was in progress")
        // An ask the server misses is not a server that stopped: two in a row, an answer, two more, and the wait goes on.
        let missed = InAppUpdate.RunsAnswer.noAnswer("the local server did not answer (The request timed out.)")
        supervisor.queueRunsAnswers([missed, missed, .runs([catalog]), missed, missed])
        try await eventually("the asks the server missed are said, and the wait goes on") {
            supervisor.log.lines.filter { $0.hasPrefix("in-app update: still waiting (since ") && $0.hasSuffix("no answer (the local server "
                + "did not answer (The request timed out.)), 2 in a row; the wait ends without an answer at 3") }.count == 2
        }
        try check(quitsAsked == quits, "After This Run went on after the server missed fewer than 3 asks in a row")
        supervisor.runsAnswer = .runs([])
        try await eventually("the wait ends once no run is in progress, and LoonInspect quits") { self.quitsAsked == quits + 1 }
        try check(supervisor.log.lines.contains { $0.hasPrefix("in-app update: the wait that began at ") && $0.hasSuffix(
                  ": no collection run is in progress. Now, as After This Run said: \(promise)") }, "shell.log did not keep the promise")
        let questions = supervisor.runsAsked
        try check(delegate.applicationShouldTerminate(NSApp) == .terminateLater && supervisor.runsAsked == questions,
                  "After This Run's quit asked again")
        try await eventually("After This Run's quit stops the server") { supervisor.stopCount == 1 }
        // Three asks in a row without an answer end the wait, as a quit the server does not answer: the update goes in.
        (delegate, supervisor, window) = try await waiting(.runs([sweep]))
        _ = delegate.applicationShouldTerminate(NSApp)
        try await eventually("the question is on the window") { window.attachedSheet != nil }
        supervisor.runsAnswer = missed
        quits = quitsAsked
        try choose("After This Run", on: window)
        try await eventually("three asks without an answer end the wait, and LoonInspect quits") { self.quitsAsked == quits + 1 }
        try check(supervisor.runsAsked == 4 && supervisor.log.lines.contains { $0.hasPrefix("in-app update: the wait that began at ")
                  && $0.contains(": without an answer 3 times in a row (the last: the local server did not answer (The request timed out.)), "
                  + "so 9.8.8 (90808.1.1) goes in now") }, "Three asks without an answer did not end the wait: \(supervisor.log.lines.suffix(3))")
        print("PASS: After This Run holds the update while any collection run is in progress, names one that starts meanwhile, goes on through asks the server misses, then quits as its sheet promised; three misses in a row end it; shell.log says when the wait began and ended")

        // A Quit while the question is up still quits; so does one while After This Run waits.
        (delegate, supervisor, window) = try await waiting(.runs([sweep]))
        try check(delegate.applicationShouldTerminate(NSApp) == .terminateCancel, "The question was not asked")
        try await eventually("the question is on the window") { window.attachedSheet != nil }
        try check(delegate.applicationShouldTerminate(NSApp) == .terminateLater && supervisor.runsAsked == 1, "A quit while the question was up did not quit")
        try await eventually("that quit answers the question and stops the server") { window.attachedSheet == nil && supervisor.stopCount == 1 }
        try check(supervisor.log.lines.contains(InAppUpdate.quitWhileAsked(.init(build: next, relaunches: true))), "shell.log did not say the quit came while it asked")
        (delegate, supervisor, window) = try await waiting(.runs([sweep]))
        _ = delegate.applicationShouldTerminate(NSApp)
        try await eventually("the question is on the window") { window.attachedSheet != nil }
        try choose("After This Run", on: window)
        try await eventually("the wait asks again") { supervisor.runsAsked >= 3 }
        quits = quitsAsked
        try check(delegate.applicationShouldTerminate(NSApp) == .terminateLater, "A quit while After This Run waited did not quit")
        try await eventually("that quit stops the server") { supervisor.stopCount == 1 }
        try await Task.sleep(for: .milliseconds(200))
        try check(quitsAsked == quits && supervisor.log.lines.contains { $0.hasPrefix("in-app update: the wait that began at ")
                  && $0.contains(": LoonInspect was quit, and the quit goes ahead: 9.8.8 (90808.1.1) goes in at it") },
                  "The wait did not end with the quit: \(supervisor.log.lines.suffix(3))")

        // Quits nobody at the window can answer go ahead unasked: a signal, and the Mac logging out or shutting down.
        (delegate, supervisor, window) = try await waiting(.runs([sweep]))
        quits = quitsAsked
        kill(getpid(), SIGTERM)  // every launched delegate's handler hears it, and each quit reaches this runner
        try await eventually("the signal's quit reaches AppKit") { self.quitsAsked > quits }
        try check(delegate.applicationShouldTerminate(NSApp) == .terminateLater && supervisor.runsAsked == 0 && window.attachedSheet == nil,
                  "A quit by SIGTERM asked")
        try check(supervisor.log.lines.contains(InAppUpdate.goesIn(.init(build: next, relaunches: true),
                  notAsked: "this quit came from SIGTERM, which cannot wait for an answer")), "shell.log did not say why SIGTERM was not asked")
        func quitEvent(_ reason: OSType?) -> NSAppleEventDescriptor {
            let event = NSAppleEventDescriptor(eventClass: AEEventClass(kCoreEventClass), eventID: AEEventID(kAEQuitApplication),
                                               targetDescriptor: nil, returnID: AEReturnID(kAutoGenerateReturnID),
                                               transactionID: AETransactionID(kAnyTransactionID))
            if let reason { event.setParam(NSAppleEventDescriptor(enumCode: reason), forKeyword: AEKeyword(kAEQuitReason)) }
            return event
        }
        try check(InAppUpdate.systemQuit(quitEvent(kAEReallyLogOut)) == "this quit came from the Mac logging out, which cannot wait for an answer"
                  && InAppUpdate.systemQuit(quitEvent(kAEShutDown))?.contains("shutting down") == true
                  && InAppUpdate.systemQuit(quitEvent(kAERestart))?.contains("restarting") == true
                  && InAppUpdate.systemQuit(quitEvent(nil)) == nil && InAppUpdate.systemQuit(nil) == nil,
                  "A logout, a restart or a shutdown is not told from a quit a person can answer")
        print("PASS: a quit while the question is up, or while After This Run waits, goes ahead and installs; a quit by signal, logout, restart or shutdown is not asked, and shell.log says why")
    }

    /// A launch on `support`: its first `in-app update:` line but the one saying what its page can do (#1088), what its
    /// page was told, and what it carried.
    private func launchAfter(_ support: URL) async throws -> (line: String?, page: [String: Any]?, readOnly: Bool, carried: [String: String]) {
        let supervisor = Supervisor(port: port, directory: support)
        let (_, web, status) = try launch(supervisor)
        try await eventually("the page loads") { web.url != nil && !web.isLoading && !web.isHidden && status.isHidden }
        let json = try await web.evaluateJavaScript("JSON.stringify(window.looninspectLastUpdate ?? null)") as? String ?? "null"
        let page = try JSONSerialization.jsonObject(with: Data(json.utf8), options: .fragmentsAllowed) as? [String: Any]
        let readOnly = try await web.evaluateJavaScript("""
            (() => { const d = Object.getOwnPropertyDescriptor(window, "looninspectLastUpdate");
                     return !!d && d.writable === false && Object.isFrozen(d.value); })()
            """) as? Bool ?? false
        let capability = [false, true].map(InAppUpdate.capabilityLine)
        return (supervisor.log.lines.first { $0.hasPrefix("in-app update:") && !capability.contains($0) }, page, readOnly,
                supervisor.carriedAcrossUpdate)
    }

    /// Last, because it ends this process: AppKit's own quit, with an update's sheet on the window, answers the
    /// sheet, stops the server once and exits. An app-modal alert, Sparkle's, would hold the quit (the spike).
    func exerciseQuitWithAnUpdateSheet() async throws {
        let supervisor = Supervisor(port: port, directory: directory)
        let updater = available()
        let (delegate, web, status) = try launch(supervisor, updater: updater)
        try await eventually("the page loads") { web.url != nil && !web.isLoading && !web.isHidden && status.isHidden }
        guard let ui = updater.ui, let window = web.window else { throw HarnessFailure.failed("The updater was not handed the window") }
        _ = try menuItem(titled: "Check for Updates…")
        var answered = 0
        ui.showUpdateSheet(InAppUpdate.installsAtQuit(.init(version: "9.8.8", build: "90808.1.1"))) { answered += 1 }
        try await eventually("the sheet is on the window") { window.attachedSheet != nil }
        try check(NSApp.modalWindow == nil, "The update's sheet runs an app-modal session")
        NotificationCenter.default.addObserver(forName: NSApplication.willTerminateNotification, object: nil, queue: nil) { _ in
            MainActor.assumeIsolated {
                let item = (try? self.menuItem(titled: "Check for Updates…")) ?? NSMenuItem()
                guard answered == 1, supervisor.stopCount == 1, window.attachedSheet == nil, !delegate.validateMenuItem(item) else {
                    fputs("FAIL: the quit ended the process with the sheet answered \(answered) times, the server stopped "
                        + "\(supervisor.stopCount) times, and Check for Updates… \(delegate.validateMenuItem(item) ? "enabled" : "dimmed")\n", stderr)
                    exit(1)
                }
                self.windows.forEach { $0.orderOut(nil) }
                print("PASS: a quit with an update's sheet up answers the sheet, dims Check for Updates…, stops the server once and ends the process")
                print(HarnessRunner.summary)
                fflush(stdout)
            }
        }
        // Off the main thread: a quit that is held would hold a timer on it too.
        DispatchQueue.global().asyncAfter(deadline: .now() + 20) {
            fputs("FAIL: Timed out: a quit with an update's sheet up did not end the process within 20 s\n", stderr)
            exit(1)
        }
        NSApp.delegate = delegate  // AppKit asks the app's own delegate, as it does in LoonInspect.app
        // As the app's SIGTERM handler calls it, and as a menu's Quit arrives: from the run loop. terminate() waits
        // for its reply in a nested run loop, and inside a main-queue job (this Task) the reply could never run.
        CFRunLoopPerformBlock(CFRunLoopGetMain(), CFRunLoopMode.commonModes.rawValue) {
            MainActor.assumeIsolated { NSApp.terminate(nil) }
        }
        CFRunLoopWakeUp(CFRunLoopGetMain())
        try await Task.sleep(for: .seconds(60))
        throw HarnessFailure.failed("The quit returned and the process did not end")
    }
}
