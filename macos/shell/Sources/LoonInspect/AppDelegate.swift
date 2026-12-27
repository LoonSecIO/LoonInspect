import AppKit
import WebKit

/// The window: one WKWebView on the backend's own UI, native startup and recovery views,
/// a readable failure with direct access to logs, and the app menu's Check for Updates… (in a build
/// that updates itself), Check for Updates Daily, Open in Browser, Show Logs in Finder and Quit. On a
/// first launch the window's page is handed this session's setup claim token, and on every launch whether
/// this window can install updates, which its page then asks for as the menu does (#1088). While a configuration
/// profile manages updates (#1115), the updater never starts, and the menu and the page say who updates the app. Quitting (the menu, ⌘Q,
/// `osascript -e 'quit app "LoonInspect"'`, logout, SIGTERM, an update's installer) stops the children first.
@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuItemValidation, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate,
                         WKScriptMessageHandler, InAppUpdateUI {
    private let supervisor: Supervisor
    private let updater: InAppUpdating
    private var window: NSWindow!
    private var privacy: WorkspacePrivacy!
    private var webView: WKWebView!
    private var statusView: StatusView!
    private var pageFind: PageFindController!
    private var windowNavigation: WindowNavigationController!
    private lazy var guide = MacGuideWindow()
    private var port: Int?
    private var lastLocalURL: URL?
    private var activity: NSObjectProtocol?
    private var quitting = false
    private var serviceFailed = false
    private var stoppingServices = false
    private var servicesStopped = false
    private var restarting = false
    private var crashRestarts = CrashRestarts()
    /// The page a restart owes a window nobody could see then (reload).
    private var loadOnReturn = false
    /// The workspace's page, while it loads, and how long it may take; the window harness shortens that.
    private var opening: WKNavigation?
    var openingLimit: TimeInterval = 30
    private var afterStop: [() -> Void] = []
    private var blanking: WKNavigation?
    private var afterBlank: [() -> Void] = []
    private var downloads: [ObjectIdentifier: ExportDestination] = [:]
    private var refusedAddresses = RefusedAddresses()
    private var reportedFirstPage = false
    private var signalSources: [DispatchSourceSignal] = []
    /// In-app update's sheets on the window now, which a quit ends rather than waits for.
    private var updateSheets: [NSAlert] = []
    /// The update an earlier session asked for, found at this launch, for the window's page.
    private var lastUpdate: InAppUpdate.Attempt?
    /// Where the question an update asks first stands (#1089): its sheet on the window, or After This Run's wait
    /// (since when, for what, and the runs it has seen).
    private enum RunQuestion { case none, shown(NSAlert, InAppUpdate.Waiting), waiting(Date, InAppUpdate.Waiting, [String]) }
    private var runQuestion = RunQuestion.none
    /// Update Now was chosen, or After This Run's wait ended: the quit that follows installs without asking again.
    private var installGoesAhead = false
    /// The signal a quit came from, through the handler below: nobody at the window can answer it.
    private var quitSignal: String?
    /// How often After This Run asks again; the window harness shortens it.
    var afterThisRunPoll = InAppUpdate.waitPollSeconds
    private var pageHadKeyboard = false
    /// How often the window reads when its session ends; the window harness shortens it.
    var sessionReread: TimeInterval {
        get { privacy.rereadEvery }
        set { privacy.rereadEvery = newValue }
    }
    /// After This Run's asks in a row that got no answer.
    private var unanswered = 0
    /// A configuration profile manages updates (#1115), or only an administrator can replace this copy, as last read: at
    /// launch, when the preferences change, when a person asks for an update, and at the quit.
    private var updatesManaged = false
    /// Why only an administrator can replace this copy while no profile manages updates: what the sheets and the lines
    /// then say, in place of the profile's words.
    private var updatesByAdministrator: String?
    /// The same at launch, when it kept the updater from starting.
    private var administratorAtLaunch: String?
    /// A profile manages updates: Check for Updates Daily is held off then, and the backend asks nothing.
    private var profileManagesUpdates: Bool { updatesManaged && updatesByAdministrator == nil }
    /// The updater was started at launch, which it is unless a profile managed updates then, or only an administrator
    /// could replace this copy.
    private var updaterStarted = false
    /// The updater started at launch and Sparkle took it: only then can this app read the feed (#1087).
    private var updaterRuns: Bool { updaterStarted && updater.isAvailable }
    private var thisBuild: InAppUpdate.Build { .of(Bundle.main.infoDictionary ?? [:]) }
    /// LoonInspect's own sheet in place of any check while updates are not the app's to install.
    private var whoUpdatesSheet: InAppUpdate.Sheet {
        updatesByAdministrator.map { InAppUpdate.administratorSheet(this: thisBuild, why: $0) }
            ?? InAppUpdate.managedSheet(this: thisBuild)
    }
    /// What Check for Updates… says once updates are the app's again, after a launch that did not start the updater.
    private var noLongerSheet: InAppUpdate.Sheet {
        administratorAtLaunch == nil ? InAppUpdate.noLongerManagedSheet(this: thisBuild)
            : InAppUpdate.noLongerAdministeredSheet(this: thisBuild)
    }

    init(supervisor: Supervisor, updater: InAppUpdating) {
        self.supervisor = supervisor
        self.updater = updater
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        // Before the services, so what shell.log says about updating does not wait on a server that will not
        // start, and a release whose server will not start can still be replaced from the menu; and before the
        // menu, which has Check for Updates… only for an updater that started. A configuration profile that manages
        // updates, and whether only an administrator can replace this copy, are read first (#1115): then the updater
        // never starts, and the menu item says who updates the app.
        reportLastUpdate()
        // self.supervisor, not supervisor: the local of that name is declared below, and a closure here that named it
        // would capture it before its declaration, which Swift 6.2 (the release build's Xcode 26.3) refuses.
        let managed = self.supervisor.managedSettings()
        managed.lines.forEach { self.supervisor.log.info($0) }
        updatesManaged = managed.updatesManaged
        updatesByAdministrator = managed.updatesByAdministrator
        administratorAtLaunch = updatesByAdministrator
        if updatesManaged {
            self.supervisor.log.info(updatesByAdministrator.map(InAppUpdate.administratorOffLine) ?? InAppUpdate.managedOffLine)
        } else {
            updater.start(ui: self)
            updaterStarted = true
        }
        buildMenu()
        buildWindow()
        show("Starting LoonInspect", "Preparing your local workspace on this Mac.", spinner: true)
        for (sig, name) in [(SIGTERM, "SIGTERM"), (SIGINT, "SIGINT"), (SIGHUP, "SIGHUP")] {
            signal(sig, SIG_IGN)
            let source = DispatchSource.makeSignalSource(signal: sig, queue: .main)
            source.setEventHandler { [weak self] in
                MainActor.assumeIsolated { self?.quitSignal = name }
                Self.quitFromRunLoop()
            }
            source.resume()
            signalSources.append(source)
        }
        let supervisor = self.supervisor
        supervisor.onProgress = { title, message in
            Task { @MainActor in
                guard !self.quitting, !self.serviceFailed, self.port == nil else { return }
                self.show(title, message, spinner: true)
            }
        }
        supervisor.onUnexpectedExit = { message in Task { @MainActor in self.failService(message) } }
        supervisor.onBackendCrash = { Task { @MainActor in self.serverCrashed() } }
        supervisor.observeUpdateCheckChoice { Task { @MainActor in self.applyUpdateCheckChoice() } }
        supervisor.observeManagedSettings { Task { @MainActor in self.manageUpdates() } }
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                let port = try supervisor.start()
                Task { @MainActor in self.started(port: port) }
            } catch {
                guard !supervisor.isStopping else { return }
                supervisor.log.error("\(error)")
                Task { @MainActor in self.failService("\(error)") }
            }
        }
    }

    func applicationSupportsSecureRestorableState(_ app: NSApplication) -> Bool { true }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag { window.makeKeyAndOrderFront(nil) }
        return true
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard !quitting else { return .terminateLater }
        // A profile that took updates over since it was last read (#1115): an update still waiting for its answer at
        // Ready to Install is cancelled before this quit could install it.
        manageUpdates(atQuit: true)
        // An update asks first (#1089): with a collection run in progress, this quit is called off for the question.
        if asksBeforeInstalling() { return .terminateCancel }
        quitting = true
        // An update's sheet is answered by the quit and never holds it (#1087).
        updateSheets.forEach { window.endSheet($0.window) }
        show("Stopping LoonInspect…", "Stopping the server, then the database.", spinner: true)
        stopServices { NSApp.reply(toApplicationShouldTerminate: true) }
        return .terminateLater
    }

    private func started(port: Int) {
        guard !quitting, !serviceFailed else { return }
        self.port = port
        // Keeps App Nap from throttling the scheduler while the window is hidden; sleep still wins.
        activity = ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep,
                                                         reason: "The LoonInspect server is running")
        showWorkspace(port: port)
    }

    /// Once the server has answered, at the launch and after each restart.
    private func showWorkspace(port: Int) {
        guard supervisor.backendExit == nil else { return serverCrashed() }  // it has ended since
        handClaimTokenToWindow(port: port)
        reload()
        applyUpdateCheckChoice()  // one changed while it started
    }

    /// A change to Check for Updates Daily, from the menu or a `defaults write`, restarts the backend at once,
    /// so off asks nothing from then on. One made while it starts waits for `started`; after a failure, for the next launch.
    private func applyUpdateCheckChoice() {
        guard port != nil, !quitting, !serviceFailed, !restarting, supervisor.updateCheckChanged else { return }
        restartServer((profileManagesUpdates ? "Your organization manages LoonInspect's updates on this Mac. "
            : "Check for Updates Daily is \(supervisor.checksForUpdatesDaily ? "on" : "off"). ")
            + "The local server restarts with it, then this page reloads.",
            failed: "Check for Updates Daily or a configuration profile's UpdateAuthority changed, and the local server did not come back")
    }

    /// The server ended by itself after it had answered: it is started again, as Docker starts the container again, until
    /// it has crashed too often (`CrashRestarts`). One that ends before it answers is a start that failed (failService).
    /// A crash heard of before the window has a port, or during a restart, is left to showWorkspace, which looks again.
    private func serverCrashed() {
        guard port != nil, !quitting, !serviceFailed, !restarting, let exit = supervisor.backendExit else { return }
        guard crashRestarts.allow() else {
            let gaveUp = "LoonInspect had already started it again \(CrashRestarts.limit) times in the last \(CrashRestarts.minutes) "
                + "minutes, so it stays stopped."
            supervisor.log.error("the backend is not started again: \(gaveUp)")
            return failService("\(exit) \(gaveUp)")
        }
        supervisor.log.info("starting the backend again after its crash: restart \(crashRestarts.count) of the "
            + "\(CrashRestarts.limit) allowed in \(CrashRestarts.minutes) minutes")
        restartServer("The local server stopped unexpectedly. It is starting again, then this page reloads.",
                      failed: "The local server stopped unexpectedly, and did not come back")
    }

    /// Starts the server again on its port behind the status view, which says `why`, then loads the page again. `failed`
    /// begins the failure screen's sentence when the server does not answer.
    private func restartServer(_ why: String, failed: String) {
        restarting = true
        show("Restarting LoonInspect", why, spinner: true)
        let supervisor = self.supervisor
        blankWindow {
            // A quit or a failure while the page was replaced stops the server instead.
            guard !self.quitting, !self.serviceFailed else { self.restarting = false; return }
            DispatchQueue.global(qos: .userInitiated).async {
                do {
                    try supervisor.restartBackend()
                    Task { @MainActor in
                        self.restarting = false
                        guard let port = self.port else { return }
                        self.showWorkspace(port: port)
                    }
                } catch {
                    guard !supervisor.isStopping else { return }
                    supervisor.log.error("\(error)")
                    Task { @MainActor in
                        self.restarting = false
                        self.failService("\(failed): \(error)")
                    }
                }
            }
        }
    }

    /// Replaces the window's page with an empty one, then calls `then`; before the backend stops, for a
    /// restart, a failure or Quit. A page keeps running behind the status view, and its own timers ask
    /// the server for data with its sign-in; once the shell lets go of the port (Supervisor.stop), any program
    /// on this Mac can bind it, so the page goes first. A window that never loaded a page has nothing to replace.
    /// After a restart, reload() loads the workspace again, as before. WebKit replaces a page with
    /// about:blank at once; if it has not within 2 s, `then` runs anyway and shell.log says so.
    private func blankWindow(then: @escaping () -> Void) {
        opening = nil
        afterBlank.append(then)
        guard blanking == nil else { return }
        webView.stopLoading()
        guard let url = webView.url, url.absoluteString != "about:blank",
              let navigation = webView.load(URLRequest(url: URL(string: "about:blank")!)) else { return finishBlanking() }
        blanking = navigation
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in
            guard let self, self.blanking === navigation else { return }
            self.supervisor.log.error("the window's page was not replaced with an empty one within 2 s; stopping or "
                + "restarting the server anyway")
            self.finishBlanking()
        }
    }

    private func finishBlanking() {
        blanking = nil
        let continuations = afterBlank
        afterBlank.removeAll()
        continuations.forEach { $0() }
    }

    /// The setup claim token, to this window's page and nowhere else. A container-era control, held
    /// by the shell for now and to be gutted before public release (Kyle, 2026-10-06;
    /// docs/macos-app.md). WebKit runs the script at document start, in the main frame only,
    /// and it defines a read-only `window.looninspectSetupClaimToken` only on this backend's origin;
    /// the setup page then draws no claim field. The shell puts the token in no URL, file, pasteboard
    /// or log line, and a browser opened with Open in Browser gets none: its setup page asks for it.
    private func handClaimTokenToWindow(port: Int) {
        // A restarted backend minted another token, if it minted one: the earlier script would define the stale one first.
        webView.configuration.userContentController.removeAllUserScripts()
        pageFind.installScript()
        windowNavigation.installScript(port: port)
        if let lastUpdate {
            webView.configuration.userContentController.addUserScript(WKUserScript(
                source: InAppUpdate.pageScript(lastUpdate, now: .of(Bundle.main.infoDictionary ?? [:]), port: port),
                injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }
        // What this window can do about an update (#1088), the same way: false in a build whose updater is off, and
        // while a configuration profile manages updates (#1115), which the server's update status then names.
        let canUpdate = updaterRuns && !updatesManaged
        webView.configuration.userContentController.addUserScript(WKUserScript(
            source: InAppUpdate.capabilityScript(canUpdate: canUpdate, port: port),
            injectionTime: .atDocumentStart, forMainFrameOnly: true))
        supervisor.log.info(!updatesManaged ? InAppUpdate.capabilityLine(canUpdate: canUpdate)
            : updatesByAdministrator.map(InAppUpdate.administratorCapabilityLine) ?? InAppUpdate.managedCapabilityLine)
        guard let token = supervisor.claimToken(),
              token.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-" || $0 == "_") }) else {
            supervisor.log.info("no usable setup claim token in this session's backend log; none handed to the window")
            return
        }
        let source = """
            if (location.origin === "http://127.0.0.1:\(port)") {
              Object.defineProperty(window, "looninspectSetupClaimToken", { value: "\(token)" });
            }
            """
        webView.configuration.userContentController.addUserScript(
            WKUserScript(source: source, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        supervisor.log.info("setup claim token from this session's backend log handed to the window")
    }

    private func failService(_ message: String) {
        guard !quitting, !serviceFailed else { return }
        let title = port == nil ? "LoonInspect could not start" : "The local service stopped"
        serviceFailed = true
        restarting = false  // one that this cuts short does not say so itself
        loadOnReturn = false
        port = nil
        if let activity { ProcessInfo.processInfo.endActivity(activity); self.activity = nil }
        // The updater started before the server and does not need it (#1087).
        let newer = updaterRuns && !updatesManaged ? ", or choose LoonInspect › Check for Updates… for a newer release" : ""
        show(title, message + "\n\nOpen the logs for details. After resolving the problem, quit and reopen LoonInspect\(newer).", spinner: false)
        stopServices {}  // replaces the page first
    }

    /// Startup failure and Quit can arrive together; run cleanup once and answer both callers.
    /// The window's page is replaced before the backend stops (blankWindow).
    private func stopServices(_ completion: @escaping () -> Void) {
        afterStop.append(completion)
        if servicesStopped {
            DispatchQueue.main.async { self.finishStopping() }
            return
        }
        guard !stoppingServices else { return }
        stoppingServices = true
        let supervisor = self.supervisor
        blankWindow {
            DispatchQueue.global(qos: .userInitiated).async {
                supervisor.stop()
                Task { @MainActor in
                    self.servicesStopped = true
                    self.finishStopping()
                }
            }
        }
    }

    private func finishStopping() {
        let completions = afterStop
        afterStop.removeAll()
        completions.forEach { $0() }
    }

    /// NSApp.terminate as AppKit's own quit arrives, from the run loop: never inside a main-queue job, where
    /// terminate() waits for its reply in a nested run loop and the main queue, where the reply comes, never runs.
    private nonisolated static func quitFromRunLoop() {
        CFRunLoopPerformBlock(CFRunLoopGetMain(), CFRunLoopMode.commonModes.rawValue) {
            MainActor.assumeIsolated { NSApp.terminate(nil) }
        }
        CFRunLoopWakeUp(CFRunLoopGetMain())
    }

    // MARK: - an update asks first (#1089)

    /// Before an update is installed: at the quit that installs it, which every route to an install passes. Install
    /// and Relaunch sends this app a quit event (Sparkle's installer replaces the bundle once the process is gone);
    /// otherwise the update goes in at the next quit; Check for Updates…, from the menu or the page, leads to one of
    /// the two. True when this quit is called off for the question; a quit while it is up or while After This Run
    /// waits goes ahead, as does one nobody at the window can answer, or one the server cannot be asked about.
    private func asksBeforeInstalling() -> Bool {
        guard let waiting = updater.waitingToInstall, !installGoesAhead else { return false }
        let log = supervisor.log
        switch runQuestion {
        case .shown:
            log.info(InAppUpdate.quitWhileAsked(waiting))  // the caller ends its sheet with the update's others
            runQuestion = .none
            return false
        case .waiting(let since, _, _):
            log.info(InAppUpdate.waitEnded(since: since, at: Date(), "LoonInspect was quit, and the quit goes ahead: "
                + "\(waiting.build) goes in at it, and a run still in progress ends interrupted (docs/runs.md §2)"))
            runQuestion = .none
            return false
        case .none:
            break
        }
        let unasked = quitSignal.map { "this quit came from \($0), which cannot wait for an answer" }
            ?? InAppUpdate.systemQuit(NSAppleEventManager.shared().currentAppleEvent)
            ?? (port == nil || serviceFailed ? "the local server is not running"
                : restarting ? "the local server is restarting" : nil)
        if let unasked {
            log.info(InAppUpdate.goesIn(waiting, notAsked: unasked))
            return false
        }
        // On the main thread, for 2 s at most: the server answers from memory and one small query.
        switch supervisor.collectionRunsInProgress(timeout: 2) {
        case .noAnswer(let why):
            log.info(InAppUpdate.goesIn(waiting, notAsked: why))
            return false
        case .runs(let runs) where runs.isEmpty:
            log.info(InAppUpdate.goesIn(waiting, notAsked: nil))
            return false
        case .runs(let runs):
            ask(runs, waiting)
            return true
        }
    }

    /// LoonInspect's own sheet on the window, never an app-modal alert: a quit while it is up still quits.
    private func ask(_ runs: [InAppUpdate.RunInProgress], _ waiting: InAppUpdate.Waiting) {
        let sheet = InAppUpdate.runQuestion(runs, waiting: waiting)
        supervisor.log.info(sheet.logLine)
        updateSheets.forEach { window.endSheet($0.window) }  // the update's own sheets: this quit answers them
        let alert = NSAlert()
        alert.messageText = sheet.title
        alert.informativeText = sheet.message
        alert.addButton(withTitle: InAppUpdate.updateNowButton)
        alert.addButton(withTitle: InAppUpdate.afterThisRunButton)
        updateSheets.append(alert)
        runQuestion = .shown(alert, waiting)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        alert.beginSheetModal(for: window) { [weak self, weak alert] response in
            guard let self else { return }
            self.updateSheets.removeAll { $0 === alert }
            // Ended by a quit, which said so and goes ahead.
            guard case .shown(let shown, let waiting) = self.runQuestion, shown === alert else { return }
            self.runQuestion = .none
            switch response {
            case .alertFirstButtonReturn:
                self.supervisor.log.info(InAppUpdate.choseUpdateNow(waiting, runs: runs))
                self.installGoesAhead = true
                Self.quitFromRunLoop()
            case .alertSecondButtonReturn:
                let since = Date()
                self.supervisor.log.info(InAppUpdate.choseAfterThisRun(waiting, runs: runs, since: since, every: self.afterThisRunPoll))
                self.runQuestion = .waiting(since, waiting, runs.map(\.jobId))
                self.unanswered = 0
                self.askAgainAfterThisRun()
            default:
                break
            }
        }
    }

    /// After This Run holds the update until no collection run is in progress, whichever runs those are, for as
    /// long as that takes: a limit would install over the run the person chose to keep. A quit ends the wait, and so do
    /// `InAppUpdate.waitUnansweredLimit` asks in a row that get no answer.
    private func askAgainAfterThisRun() {
        DispatchQueue.main.asyncAfter(deadline: .now() + afterThisRunPoll) { [weak self] in
            guard let self, case .waiting(let since, _, _) = self.runQuestion, !self.quitting else { return }
            guard self.updater.waitingToInstall != nil else {
                self.runQuestion = .none
                return self.supervisor.log.info(InAppUpdate.waitEnded(since: since, at: Date(),
                    "the update is no longer waiting to be installed, so nothing is installed"))
            }
            if self.restarting { return self.askAgainAfterThisRun() }  // asked once the server is back
            guard self.port != nil, !self.serviceFailed else { return self.waited(.noAnswer("the local server stopped")) }
            let supervisor = self.supervisor
            DispatchQueue.global(qos: .utility).async {
                let answer = supervisor.collectionRunsInProgress(timeout: 3)
                Task { @MainActor in self.waited(answer) }
            }
        }
    }

    private func waited(_ answer: InAppUpdate.RunsAnswer) {
        guard case .waiting(let since, let waiting, let seen) = runQuestion, !quitting else { return }
        switch answer {
        case .runs(let runs) where !runs.isEmpty:
            unanswered = 0
            let started = runs.filter { !seen.contains($0.jobId) }
            if !started.isEmpty { supervisor.log.info(InAppUpdate.stillWaiting(since: since, started: started)) }
            runQuestion = .waiting(since, waiting, seen + started.map(\.jobId))
            return askAgainAfterThisRun()
        case .runs:
            supervisor.log.info(InAppUpdate.waitEnded(since: since, at: Date(), "no collection run is in progress. Now, as "
                + "\(InAppUpdate.afterThisRunButton) said: \(InAppUpdate.promise(waiting))"))
        // A server busy with the run the person chose to keep can miss an ask; that does not install over the run.
        case .noAnswer(let why) where unanswered + 1 < InAppUpdate.waitUnansweredLimit:
            unanswered += 1
            supervisor.log.info(InAppUpdate.waitUnanswered(since: since, why, inARow: unanswered))
            return askAgainAfterThisRun()
        case .noAnswer(let why):
            supervisor.log.info(InAppUpdate.waitEnded(since: since, at: Date(), "without an answer "
                + "\(InAppUpdate.waitUnansweredLimit) times in a row (the last: \(why)), so \(waiting.build) goes in now, as at a "
                + "quit the server does not answer, and a run still in progress ends interrupted (docs/runs.md §2)"))
        }
        runQuestion = .none
        installGoesAhead = true
        Self.quitFromRunLoop()
    }

    // MARK: - in-app update (#1087)

    /// The update a person answered Install for in an earlier session, read once: `shell.log` says whether this
    /// is the version it asked for, the window's page is told (`handClaimTokenToWindow`), and what it carried
    /// from that session's environment (UPDATE_CHECK, UPDATE_CHECK_URL) is this launch's.
    private func reportLastUpdate() {
        switch InAppUpdate.takeAttempt(in: supervisor.support) {
        case nil:
            return
        case .unreadable?:
            supervisor.log.error("in-app update: \(InAppUpdate.attemptFileName) beside the data does not read as an update's "
                + "record, so whether this is the version an update asked for is not known; it was removed. LoonInspect › "
                + "About LoonInspect names the version running (docs/troubleshooting.md §51)")
        case .attempt(let attempt)?:
            let now = InAppUpdate.Build.of(Bundle.main.infoDictionary ?? [:])
            let line = InAppUpdate.afterwardsLine(attempt, now: now)
            if now.build == attempt.asked.build { supervisor.log.info(line) } else { supervisor.log.error(line) }
            lastUpdate = attempt
            supervisor.carriedAcrossUpdate = attempt.carried
        }
    }

    func showUpdateSheet(_ sheet: InAppUpdate.Sheet, answered: @escaping () -> Void) {
        if sheet.failure { supervisor.log.error(sheet.logLine) } else { supervisor.log.info(sheet.logLine) }
        guard !quitting else { return answered() }
        if sheet.feedOffersNothingNewer, tellPage(InAppUpdate.pageNotOfferedEvent) { supervisor.log.info(InAppUpdate.notOfferedLine) }
        let alert = NSAlert()
        alert.alertStyle = sheet.failure ? .warning : .informational
        alert.messageText = sheet.title
        alert.informativeText = sheet.message
        alert.addButton(withTitle: "OK")
        updateSheets.append(alert)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        alert.beginSheetModal(for: window) { [weak self, weak alert] _ in
            self?.updateSheets.removeAll { $0 === alert }
            answered()
        }
    }

    func personAnsweredInstall(_ asked: InAppUpdate.Build) {
        do {
            let attempt = try InAppUpdate.recordAttempt(asked: asked, from: .of(Bundle.main.infoDictionary ?? [:]),
                                                        environment: supervisor.appEnvironment, in: supervisor.support)
            supervisor.log.info("in-app update: \(asked) is to replace this version, at the next quit at the latest; written "
                + "beside the data as \(InAppUpdate.attemptFileName), so the next launch can say whether it is that version"
                + (attempt.carried.isEmpty ? "" : ", with \(attempt.carried.keys.sorted().joined(separator: " and ")) from "
                    + "this app's environment carried across the relaunch"))
            InAppUpdate.notCarriedLines(supervisor.appEnvironment).forEach { supervisor.log.error($0) }
        } catch {
            supervisor.log.error("in-app update: could not write \(InAppUpdate.attemptFileName) beside the data "
                + "(\(error.localizedDescription)), so the next launch cannot say whether it is \(asked); the update goes ahead, "
                + "and after it LoonInspect › About LoonInspect names the version running (docs/troubleshooting.md §51)")
        }
    }

    func updateAttemptEnded() { InAppUpdate.removeAttempt(in: supervisor.support) }

    // MARK: - updates an organization manages (#1115)

    /// What a configuration profile manages now, and whether only an administrator can replace this copy, read again;
    /// true while either keeps updates out of the app's hands. A change since the last reading is applied here:
    /// shell.log says it, an update waiting at Ready to Install is cancelled, and (but at the quit) the backend restarts
    /// told what changed for it, then the page reloads with it. Called when the preferences change, when a person asks
    /// for an update, and at the quit, so a profile macOS does not report to a running app still counts, and so does a
    /// copy that changed hands while it ran.
    @discardableResult
    private func manageUpdates(atQuit: Bool = false) -> Bool {
        let managed = supervisor.managedSettings()
        let administratorBefore = updatesByAdministrator, profileBefore = profileManagesUpdates
        updatesByAdministrator = managed.updatesByAdministrator
        guard managed.updatesManaged != updatesManaged else {
            // Updates stay out of the app's hands, now by a profile where only an administrator could replace this copy,
            // or the other way round: the backend is told what changed for it.
            if profileManagesUpdates != profileBefore {
                managed.lines.forEach { supervisor.log.info($0) }
                if !atQuit { applyUpdateCheckChoice() }
            }
            return updatesManaged
        }
        updatesManaged = managed.updatesManaged
        managed.lines.forEach { supervisor.log.info($0) }
        supervisor.log.info(updatesManaged
            ? updatesByAdministrator.map(InAppUpdate.administratorNowLine) ?? InAppUpdate.managedNowLine
            : administratorBefore == nil ? InAppUpdate.unmanagedNowLine(updaterStarted: updaterStarted)
            : InAppUpdate.administratorGoneLine(updaterStarted: updaterStarted))
        if updatesManaged, updaterStarted, let dropped = updater.dropWaitingInstall() {
            supervisor.log.info(InAppUpdate.droppedLine(dropped, this: thisBuild, why: updatesByAdministrator))
            if case .cancelled = dropped, !atQuit { showUpdateSheet(whoUpdatesSheet, answered: {}) }
        }
        if !atQuit { applyUpdateCheckChoice() }
        return updatesManaged
    }

    // MARK: - the window's page asks (#1088)

    /// The update icon, the update notice and Settings › Support › Updates post one message: a person asked. Who sent
    /// it is read as WebKit reports the frame, never what it carries; then it is LoonInspect › Check for Updates…, the
    /// same function, so the same sheets and the same question about a run in progress follow, and what installs is
    /// what the signed feed offers. Registered only for an updater that started (`buildWindow`), as the menu's item is.
    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == InAppUpdate.pageMessage else { return }
        let frame = message.frameInfo, origin = frame.securityOrigin
        if let refused = InAppUpdate.pageRefusal(mainFrame: frame.isMainFrame, scheme: origin.protocol, host: origin.host,
                                                 port: origin.port, instancePort: port) {
            return supervisor.log.error(refused)
        }
        // The profile and this copy are read again first (#1115), so the line says what Check for Updates… then does.
        let managed = !quitting && manageUpdates()
        supervisor.log.info(InAppUpdate.pageAsked(notPassedOn: quitting ? "LoonInspect is quitting"
            : managed ? updatesByAdministrator.map(InAppUpdate.administratorReason) ?? InAppUpdate.managedReason
            : updater.canCheck ? nil
            : "a check, a download or an install is already under way, as when LoonInspect › Check for Updates… is dimmed"))
        checkForUpdates()
    }

    /// An event on the window's page, in its own world, when the window shows this instance's page; true when it did.
    @discardableResult
    private func tellPage(_ event: String) -> Bool {
        guard !restarting, let url = webView.url, isOurs(url) else { return false }
        webView.evaluateJavaScript("window.dispatchEvent(new Event(\"\(event)\"))", in: nil, in: .page) { _ in }
        return true
    }

    // MARK: - window and menu

    private func buildWindow() {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .default()
        // No page opens a window by itself. A clicked link that asks for one still reaches createWebViewWith.
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = false
        webView = WKWebView(frame: .zero, configuration: configuration)
        // The page's one way to ask (#1088), in its own world, only where the menu has Check for Updates… that reads the feed.
        if updaterRuns {
            webView.configuration.userContentController.add(self, contentWorld: .page, name: InAppUpdate.pageMessage)
        }
        pageFind = PageFindController(webView: webView)
        webView.navigationDelegate = self
        webView.uiDelegate = self
        let visible = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: min(1280, visible.width - 48), height: min(860, visible.height - 72)),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "LoonInspect"
        windowNavigation = WindowNavigationController(webView: webView, window: window) { [weak self] url in
            self?.isOurs(url) == true
        }
        windowNavigation.onLocalURLChange = { [weak self] url in
            self?.lastLocalURL = url
            self?.pageFind.navigationChanged()
            self?.privacy?.routeChanged()
        }
        window.contentMinSize = NSSize(width: min(760, visible.width - 48), height: min(560, visible.height - 72))
        let content = NSView()
        statusView = StatusView(frame: .zero)
        statusView.onReload = { [weak self] in self?.reload() }
        statusView.onShowLogs = { [weak self] in self?.showLogs() }
        statusView.onQuit = { NSApp.terminate(nil) }
        for view in [webView!, statusView!] as [NSView] {
            view.translatesAutoresizingMaskIntoConstraints = false
            content.addSubview(view)
            NSLayoutConstraint.activate([
                view.leadingAnchor.constraint(equalTo: content.leadingAnchor),
                view.trailingAnchor.constraint(equalTo: content.trailingAnchor),
                view.topAnchor.constraint(equalTo: content.topAnchor),
                view.bottomAnchor.constraint(equalTo: content.bottomAnchor),
            ])
        }
        let layout = NSStackView(views: [pageFind.view, content])
        layout.orientation = .vertical
        layout.spacing = 0
        layout.alignment = .leading
        pageFind.view.setContentHuggingPriority(.required, for: .vertical)
        pageFind.view.widthAnchor.constraint(equalTo: layout.widthAnchor).isActive = true
        content.widthAnchor.constraint(equalTo: layout.widthAnchor).isActive = true
        window.contentView = layout
        window.isReleasedWhenClosed = false
        window.center()
        window.setFrameAutosaveName("LoonInspectMain")
        privacy = WorkspacePrivacy(webView: webView, window: window)
        privacy.cover = { [weak self] in
            if let self, let focused = self.window.firstResponder as? NSView { self.pageHadKeyboard = focused.isDescendant(of: self.webView) }
            self?.show("Workspace hidden", "Checking your session before showing this workspace.", spinner: true)
        }
        privacy.reveal = { [weak self] in self?.presentWorkspace() }
        privacy.expired = { [weak self] in self?.reload() }
        privacy.left = { [weak self] in
            guard let self, self.opening != nil else { return }
            self.waitForReturn()
            self.blankWindow {}  // the page that was loading
        }
        privacy.returned = { [weak self] in if self?.loadOnReturn == true { self?.reload() } }
        privacy.failed = { [weak self] in
            self?.show("Session check failed", "Your workspace stays hidden. Check the local service, then choose Reload Window.",
                       spinner: false, canReload: true)
        }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func presentWorkspace() {
        guard !quitting, !serviceFailed, !restarting, let url = webView.url, isOurs(url) else { return }
        webView.isHidden = false
        statusView.isHidden = true
        windowNavigation.setAvailable(true)
        // A cover takes the keyboard from the page, and somebody may be in the middle of a field.
        if pageHadKeyboard { window.makeFirstResponder(webView) }
        pageHadKeyboard = false
    }

    private func buildMenu() {
        let main = NSMenu()
        func submenu(_ title: String, _ items: [NSMenuItem]) -> NSMenu {
            let menu = NSMenu(title: title)
            items.forEach(menu.addItem)
            let holder = NSMenuItem()
            holder.submenu = menu
            main.addItem(holder)
            return menu
        }
        func item(_ title: String, _ action: Selector, _ key: String = "", _ mask: NSEvent.ModifierFlags = .command) -> NSMenuItem {
            let item = NSMenuItem(title: title, action: action, keyEquivalent: key)
            item.keyEquivalentModifierMask = mask
            return item
        }
        // A build that cannot update itself, or whose updater Sparkle refused, keeps the menu it had, with no item for it.
        // While a profile manages updates (#1115), the item is there and says who updates the app.
        let updates = updatesManaged || updaterRuns ? [item("Check for Updates…", #selector(AppDelegate.checkForUpdates))] : []
        _ = submenu("LoonInspect", [
            item("About LoonInspect", #selector(NSApplication.orderFrontStandardAboutPanel(_:))),
        ] + updates + [
            .separator(),
            item("Check for Updates Daily", #selector(toggleUpdateCheck)),
            .separator(),
            item("Open in Browser", #selector(openInBrowser), "b"),
            item("Show Logs in Finder", #selector(showLogs)),
            .separator(),
            item("Hide LoonInspect", #selector(NSApplication.hide(_:)), "h"),
            item("Quit LoonInspect", #selector(NSApplication.terminate(_:)), "q"),
        ])
        let findMenu = NSMenu(title: "Find")
        [item("Find in Page…", #selector(openFind), "f"),
         item("Find Next", #selector(findNext), "g"),
         item("Find Previous", #selector(findPrevious), "g", [.command, .shift]),
         item("Use Selection for Find", #selector(findSelection), "e"),
         item("Close Find", #selector(closeFind), "\u{1b}", [])].forEach(findMenu.addItem)
        let findItem = NSMenuItem(title: "Find", action: nil, keyEquivalent: "")
        findItem.submenu = findMenu
        // Without an Edit menu, ⌘C, ⌘V and ⌘A do nothing in the page's fields.
        _ = submenu("Edit", [
            item("Undo", Selector(("undo:")), "z"),
            item("Redo", Selector(("redo:")), "z", [.command, .shift]),
            .separator(),
            item("Cut", #selector(NSText.cut(_:)), "x"),
            item("Copy", #selector(NSText.copy(_:)), "c"),
            item("Paste", #selector(NSText.paste(_:)), "v"),
            item("Select All", #selector(NSText.selectAll(_:)), "a"),
            .separator(),
            findItem,
        ])
        _ = submenu("View", [item("Back", #selector(goBack), "["),
            item("Forward", #selector(goForward), "]"), .separator(),
            item("Reload Window", #selector(reload), "r"),
            item("Enter Full Screen", #selector(NSWindow.toggleFullScreen(_:)), "f", [.command, .control])])
        NSApp.windowsMenu = submenu("Window", [
            item("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"),
            item("Zoom", #selector(NSWindow.performZoom(_:))),
            item("Close", #selector(NSWindow.performClose(_:)), "w"),
            item("Show LoonInspect", #selector(showWindow), "1"),
            .separator(),
            item("Bring All to Front", #selector(NSApplication.arrangeInFront(_:))),
        ])
        NSApp.helpMenu = submenu("Help", [
            item("Using LoonInspect on This Mac", #selector(showGuide)),
            item("Show Local Data in Finder", #selector(showData)),
        ])
        NSApp.mainMenu = main
    }

    func validateMenuItem(_ menuItem: NSMenuItem) -> Bool {
        switch menuItem.action {
        case #selector(goBack): return windowNavigation?.canGoBack == true
        case #selector(goForward): return windowNavigation?.canGoForward == true
        case #selector(openFind), #selector(findNext), #selector(findPrevious), #selector(findSelection):
            return port != nil && !quitting && !restarting && webView != nil && !webView.isHidden && !webView.isLoading
        case #selector(closeFind): return pageFind?.isVisible == true
        case #selector(openInBrowser), #selector(reload): return port != nil && !quitting && !restarting
        // Dimmed and off while a configuration profile manages updates (#1115): the backend asks nothing then, and the
        // choice kept in the preferences is the one that applies again once the profile is removed. A copy only an
        // administrator can replace keeps it: the backend's daily question installs nothing.
        case #selector(toggleUpdateCheck):
            menuItem.state = !profileManagesUpdates && supervisor.checksForUpdatesDaily ? .on : .off
            return !quitting && !restarting && !profileManagesUpdates && !supervisor.updateCheckSetByEnvironment
        // A person asking, whatever the backend is doing and whatever Check for Updates Daily or UPDATE_CHECK
        // say: off means the app asks nothing on its own, and a click is a person asking (ruled on #1074). While a
        // profile manages updates, or after one that did at launch is removed, it says so.
        case #selector(checkForUpdates): return !quitting && (updatesManaged || !updaterStarted || updater.canCheck)
        default: return true
        }
    }

    /// The choice goes to the app's preferences; the observer set at launch applies it.
    @objc private func toggleUpdateCheck() { supervisor.checksForUpdatesDaily.toggle() }

    @objc private func checkForUpdates() {
        guard !quitting else { return }
        // The profile and this copy are read again at each request (#1115): a profile that manages updates, or a copy only
        // an administrator can replace, answers here, before any feed is read.
        if manageUpdates() { return showUpdateSheet(whoUpdatesSheet, answered: {}) }
        if !updaterStarted { return showUpdateSheet(noLongerSheet, answered: {}) }
        guard updater.canCheck else { return }
        tellPage(InAppUpdate.pageAskedEvent)  // what the page learned from an earlier check is no longer known
        updater.checkForUpdates()
    }

    @objc private func openInBrowser() {
        if let port { NSWorkspace.shared.open(URL(string: "http://127.0.0.1:\(port)/")!) }
    }

    @objc private func showLogs() { NSWorkspace.shared.open(supervisor.logDir) }
    @objc private func showData() { NSWorkspace.shared.open(supervisor.support) }
    @objc private func showGuide() { guide.show() }
    @objc private func reload() {
        guard let port, !quitting, !serviceFailed, !restarting else { return }
        if privacy.away { return waitForReturn() }
        loadOnReturn = false
        let url = lastLocalURL ?? URL(string: "http://127.0.0.1:\(port)/")!
        show("Opening your workspace", "Connecting to LoonInspect on this Mac.", spinner: true)
        opening = webView.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData))
        guard let navigation = opening else { return pageDidNotOpen("WebKit did not begin to load the window's page") }
        DispatchQueue.main.asyncAfter(deadline: .now() + openingLimit) { [weak self] in
            guard let self, self.opening === navigation else { return }  // blankWindow and the load's own end clear it
            self.pageDidNotOpen("the window's page did not load within \(Int(self.openingLimit)) s")
        }
    }
    private func pageDidNotOpen(_ why: String) {
        supervisor.log.error(why)
        show("The window could not load", "The local service is running, but its page did not open. Try Reload Window. If "
            + "that does not help, quit and reopen LoonInspect.", spinner: false, canReload: true)
    }
    /// A page that loads asks the server with its sign-in, which lengthens the session: not while nobody is there.
    private func waitForReturn() {
        opening = nil
        loadOnReturn = true
        show("Workspace hidden", "Your workspace opens when you are back.", spinner: true)
    }
    @objc private func goBack() { windowNavigation.back() }
    @objc private func goForward() { windowNavigation.forward() }
    @objc private func showWindow() { window.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true) }
    @objc private func openFind() { pageFind.show() }
    @objc private func findNext() { pageFind.findNext() }
    @objc private func findPrevious() { pageFind.findPrevious() }
    @objc private func findSelection() { pageFind.useSelection() }
    @objc private func closeFind() { pageFind.close() }

    private func show(_ title: String, _ body: String, spinner: Bool, canReload: Bool = false) {
        privacy?.cancelCheck()
        pageFind?.suspend()
        windowNavigation?.setAvailable(false)
        webView.isHidden = true
        statusView.isHidden = false
        statusView.update(title: title, message: body, busy: spinner, canReload: canReload)
    }

    // MARK: - web view

    private func isOurs(_ url: URL) -> Bool {
        url.scheme == "http" && url.host == "127.0.0.1" && url.port == port && port != nil
    }

    /// The one way an address a page asked for leaves the window.
    private func openOutside(_ url: URL, clicked: Bool) {
        if clicked, let web = ExternalLink.web(url) {
            NSWorkspace.shared.open(web)
        } else if let line = refusedAddresses.line(for: url) {
            supervisor.log.error(line)
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
        // History/gestures stay within this instance even if a non-app document entered WebKit's list.
        if action.navigationType == .backForward, let url = action.request.url, !isOurs(url) {
            return decisionHandler(.cancel)
        }
        // While the server restarts or stops, the window loads nothing from its port (blankWindow).
        if let url = action.request.url, isOurs(url), restarting || quitting { return decisionHandler(.cancel) }
        if action.shouldPerformDownload { return decisionHandler(.download) }
        if let url = action.request.url, isOurs(url), action.targetFrame?.isMainFrame == true { lastLocalURL = url }
        guard let url = action.request.url, !isOurs(url), !["about", "blob", "data"].contains(url.scheme ?? "") else {
            return decisionHandler(.allow)
        }
        // A link off this instance (documentation, GitHub, a Jamf console) opens in the browser. A page that would move
        // there by itself, by script, refresh or redirect, stays where it is.
        openOutside(url, clicked: action.navigationType == .linkActivated)
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping @MainActor (WKNavigationResponsePolicy) -> Void) {
        let disposition = (response.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition") ?? ""
        decisionHandler(disposition.lowercased().hasPrefix("attachment") || !response.canShowMIMEType ? .download : .allow)
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String,
                  completionHandler: @escaping @MainActor (URL?) -> Void) {
        guard !quitting else { completionHandler(nil); return }
        let panel = NSSavePanel()
        panel.title = "Save LoonInspect Export"
        panel.nameFieldStringValue = ExportDestination.suggestedName(suggestedFilename)
        panel.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
        panel.canCreateDirectories = true
        panel.beginSheetModal(for: window) { [weak self] response in
            guard let self, !self.quitting, response == .OK, let url = panel.url else {
                completionHandler(nil)
                return
            }
            let destination = ExportDestination(url: url)
            self.downloads[ObjectIdentifier(download)] = destination
            completionHandler(destination.stagingURL)
        }
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard let destination = downloads.removeValue(forKey: ObjectIdentifier(download)) else { return }
        do {
            try destination.commit()
            supervisor.log.info("export saved to \(destination.url.path)")
            guard !quitting else { return }
            let alert = NSAlert()
            alert.messageText = "Export saved"
            alert.informativeText = destination.url.lastPathComponent
            alert.addButton(withTitle: "Show in Finder")
            alert.addButton(withTitle: "Done")
            alert.beginSheetModal(for: window) { response in
                if response == .alertFirstButtonReturn { NSWorkspace.shared.activateFileViewerSelecting([destination.url]) }
            }
        } catch {
            // Keep the completed staging file if a destination changed or became unavailable.
            reportExportFailure("The download completed, but could not be saved to the chosen location: \(error.localizedDescription). "
                + "The completed file is at \(destination.stagingURL.path).")
        }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        downloads.removeValue(forKey: ObjectIdentifier(download))?.discard()
        guard (error as NSError).code != NSURLErrorCancelled else { return }
        reportExportFailure("\(error.localizedDescription)\n\nRetry the export. If it fails again, use LoonInspect → Open in Browser.")
    }

    private func reportExportFailure(_ message: String) {
        supervisor.log.error("export failed: \(message)")
        guard !quitting else { return }
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = "The export could not be saved"
        alert.informativeText = message
        alert.addButton(withTitle: "OK")
        alert.beginSheetModal(for: window)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url {
            // Not only .linkActivated: Open Link in New Window comes as .other, and no page gets here unasked (buildWindow).
            if isOurs(url) { webView.load(action.request) } else { openOutside(url, clicked: true) }
        }
        return nil
    }

    // A local page's explicit confirmation (for example Discard draft) needs a native sheet.
    // This public delegate does not replace the browser's separate beforeunload behavior.
    // The async form, because Swift 6.2.4, the release's, read the other form's handler in the app's build as
    // anyone's to call where Swift 6.4 reads it as the main actor's. In the Swift 6 language mode a method written for one reading is
    // never called in an app built with the other (#1165).
    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo) async -> Bool {
        guard !quitting, !restarting, !serviceFailed, let port, frame.isMainFrame,
              frame.securityOrigin.protocol == "http", frame.securityOrigin.host == "127.0.0.1",
              frame.securityOrigin.port == port, window.attachedSheet == nil else { return false }
        let alert = NSAlert()
        alert.messageText = "Confirm action in LoonInspect"
        alert.informativeText = message
        let cancel = alert.addButton(withTitle: "Cancel")
        let proceed = alert.addButton(withTitle: "Continue")
        // NSWindow ties its default button to Return, so handle Escape only while this sheet owns focus.
        cancel.keyEquivalent = "\r"
        proceed.keyEquivalent = ""
        alert.window.defaultButtonCell = cancel.cell as? NSButtonCell
        let keyboard = ConfirmationEscapeHandler(sheet: alert.window, cancel: cancel)
        let response = await alert.beginSheetModal(for: window)
        keyboard.stop()
        return response == .alertSecondButtonReturn
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        // A page being replaced is gone with its process.
        if blanking != nil { return finishBlanking() }
        supervisor.log.error("the web view's content process ended; reloading")
        reload()
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if let blanking, navigation === blanking { return finishBlanking() }
        reportNavigationFailure(error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        if let blanking, navigation === blanking { return finishBlanking() }
        reportNavigationFailure(error)
    }

    private func reportNavigationFailure(_ error: Error) {
        let failure = error as NSError
        guard !quitting, !serviceFailed, !restarting, port != nil,
              !(failure.domain == NSURLErrorDomain && failure.code == NSURLErrorCancelled),
              let url = failure.userInfo[NSURLErrorFailingURLErrorKey] as? URL, isOurs(url) else { return }
        opening = nil
        supervisor.log.error("window could not load local page: \(error.localizedDescription)")
        show("The window could not load", "The local service is running, but its page could not be displayed. "
            + "Try Reload Window, or open LoonInspect in your browser.\n\n\(error.localizedDescription)", spinner: false, canReload: true)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if let blanking, navigation === blanking { return finishBlanking() }
        guard !quitting, !serviceFailed, !restarting, let url = webView.url, isOurs(url) else { return }
        opening = nil
        privacy.pageLoaded()
        guard !reportedFirstPage else { return }
        reportedFirstPage = true
        // What the window shows, in the log: proof for a --headless-less test that the SPA rendered.
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [self] in
            let probe = "JSON.stringify({title: document.title, path: location.pathname, "
                + "passwordField: !!document.querySelector('input[type=password]'), "
                + "claimField: !!document.getElementById('claimToken'), "
                + "tokenHanded: typeof window.looninspectSetupClaimToken === 'string'})"
            webView.evaluateJavaScript(probe) { result, error in
                self.supervisor.log.info("window shows \(result.map { "\($0)" } ?? "nothing: \(String(describing: error))")")
            }
        }
    }
}

/// Cancels only this local-page sheet; all unrelated keys and windows retain normal AppKit handling.
@MainActor
private final class ConfirmationEscapeHandler {
    private var monitor: Any?
    private var closeObserver: NSObjectProtocol?

    init(sheet: NSWindow, cancel: NSButton) {
        monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak sheet, weak cancel] event in
            let consumed = MainActor.assumeIsolated {
                guard let sheet, NSApp.keyWindow === sheet, event.window === sheet,
                      event.keyCode == 53,
                      event.modifierFlags.intersection([.command, .option, .control, .shift]).isEmpty else { return false }
                cancel?.performClick(nil)
                return true
            }
            return consumed ? nil : event
        }
        closeObserver = NotificationCenter.default.addObserver(
            forName: NSWindow.willCloseNotification, object: sheet, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.stop() }
        }
    }

    func stop() {
        if let monitor { NSEvent.removeMonitor(monitor); self.monitor = nil }
        if let closeObserver { NotificationCenter.default.removeObserver(closeObserver); self.closeObserver = nil }
    }
}
