import AppKit
import Sparkle

/// Sparkle 2 behind `InAppUpdating` (#1074, #1087), and the only file in the shell that imports it.
///
/// Sparkle reads the feed, checks the EdDSA signature, shows its standard windows for the path that works
/// (the update found, the download, Ready to Install) and installs at the quit. What it does by default that
/// must not ship (docs/spikes/macos-in-app-update.md) is answered here: the feed is this delegate's answer
/// and never the preferences' (`InAppUpdate.feed`); only a person's request reads it (Sparkle's schedule is
/// reset in the preferences at every start, and `InAppUpdate.refusal` turns away any other check); and a
/// failure or "nothing to install" is LoonInspect's own sheet, not Sparkle's app-modal alert, which holds a
/// quit until it is answered. The stop is the quit's: Sparkle sends an ordinary quit and waits for the
/// process, and `applicationShouldTerminate` stops the backend, then PostgreSQL. No second stop path; the
/// quit asks first while a collection run is in progress (#1089), and this updater says what it waits to install.
/// While a configuration profile manages updates (#1115), or only an administrator can replace this copy of the app,
/// the window never starts it; either one that comes while it runs turns Install into nothing downloaded, and cancels an
/// update waiting at Ready to Install.
@MainActor
final class SparkleUpdater: NSObject, InAppUpdating, SPUUpdaterDelegate {
    private let log: ShellLog
    private let info: [String: Any]
    private let environment: [String: String]
    /// Whether a configuration profile manages updates now (#1115), or only an administrator can replace this copy, read
    /// again at each question.
    private let managed: () -> Bool
    /// Why only an administrator can replace this copy, while no profile manages updates: what the sheet then says.
    private let administrator: () -> String?
    private var updater: SPUUpdater?
    private var driver: UserDriver?
    private var feed: InAppUpdate.Feed?
    private var personAsked = false
    private var sheetShown = false
    /// From Ready to Install until the attempt ends: the update the next quit installs (#1089), and whether Install and
    /// Relaunch was pressed, whichever of the two Sparkle says first. Not from the unpacking: Sparkle 2.10.1's installer
    /// exits, installing nothing, if this app goes away before it has unpacked and checked the download
    /// (Autoupdate/AppInstaller.m, `_willCompleteInstallation`), and Ready to Install is the next thing this app is told.
    var waitingToInstall: InAppUpdate.Waiting? { ready.map { .init(build: $0, relaunches: relaunchAsked) } }
    private var ready: InAppUpdate.Build?
    private var relaunchAsked = false
    private weak var ui: InAppUpdateUI?

    init(log: ShellLog, info: [String: Any] = Bundle.main.infoDictionary ?? [:],
         environment: [String: String] = ProcessInfo.processInfo.environment,
         managed: @escaping () -> Bool = { ManagedSettings.system().updatesManaged },
         administrator: @escaping () -> String? = { ManagedSettings.system().updatesByAdministrator }) {
        self.log = log
        self.info = info
        self.environment = environment
        self.managed = managed
        self.administrator = administrator
    }

    /// Sparkle started: a build without both keys, or one whose settings Sparkle refused, has no menu item.
    var isAvailable: Bool { updater != nil }
    var canCheck: Bool { updater?.canCheckForUpdates == true }
    private var this: InAppUpdate.Build { .of(info) }
    private var sparkle: String? { Bundle(for: SPUUpdater.self).object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String }

    func start(ui: InAppUpdateUI) {
        self.ui = ui
        if let off = InAppUpdate.offLine(info, sparkle: sparkle) { return log.info(off) }
        guard let feed = InAppUpdate.feed(info: info, environment: environment) else { return }
        let driver = UserDriver(owner: self)
        let updater = SPUUpdater(hostBundle: .main, applicationBundle: .main, userDriver: driver, delegate: self)
        // Written to the preferences before start() reads them: a SUEnableAutomaticChecks someone wrote there
        // would otherwise turn Sparkle's schedule on over the Info.plist's NO. mayPerform refuses it as well.
        updater.automaticallyChecksForUpdates = false
        updater.automaticallyDownloadsUpdates = false
        updater.sendsSystemProfile = false
        // The delegate's answer is in place before Sparkle asks for it, which it does while it starts.
        (self.driver, self.feed) = (driver, feed)
        do {
            try updater.start()
        } catch {
            (self.driver, self.feed) = (nil, nil)
            return log.error("in-app update: off. Sparkle refused to start with this build's settings: \(Self.words(error as NSError)) "
                + "Take an update by hand from the release's disk image (Help › Using LoonInspect on This Mac), and report "
                + "this line with LoonInspect › About LoonInspect's version and build.")
        }
        if let planted = updater.clearFeedURLFromUserDefaults() {
            log.info("in-app update: this app's preferences named another feed (SUFeedURL \(planted.absoluteString)); "
                + "it was removed, and it was never read")
        }
        self.updater = updater
        log.info(InAppUpdate.readyLine(feed: feed, sparkle: sparkle))
    }

    func checkForUpdates() {
        guard let updater, let feed, updater.canCheckForUpdates else { return }
        personAsked = true
        sheetShown = false
        log.info("in-app update: a person asked (LoonInspect › Check for Updates…); reading \(feed.address)")
        updater.checkForUpdates()
    }

    /// A profile took updates over while an update waited for the quit (#1115): Sparkle is told to cancel one whose
    /// Ready to Install is unanswered; one answered Install and Relaunch is under way and goes ahead.
    func dropWaitingInstall() -> InAppUpdate.Dropped? {
        let dropped = InAppUpdate.dropped(waitingToInstall, answerOpen: driver?.readyAnswerOpen == true)
        if case .cancelled? = dropped { driver?.cancelReady() }
        return dropped
    }

    // MARK: - for the user driver

    fileprivate func installsAtTheQuit(_ build: InAppUpdate.Build) { ready = build }

    fileprivate var updatesManaged: Bool { managed() }

    /// Sparkle was told to cancel the update at Ready to Install: nothing waits for the quit any more.
    fileprivate func readyCancelled() {
        (ready, relaunchAsked) = (nil, false)
        ui?.updateAttemptEnded()
    }

    /// LoonInspect's sheet for an organization that manages updates, or for a copy only an administrator can replace, in
    /// place of what Sparkle would have shown.
    fileprivate func showManaged(_ what: String) {
        let why = administrator()
        log.info("in-app update: \(what) asked nothing more: \(why.map(InAppUpdate.administratorReason) ?? InAppUpdate.managedReason)")
        show(why.map { InAppUpdate.administratorSheet(this: this, why: $0) } ?? InAppUpdate.managedSheet(this: this), answered: {})
    }

    fileprivate func show(_ sheet: InAppUpdate.Sheet, answered: @escaping () -> Void) {
        sheetShown = true
        guard let ui else { return answered() }
        ui.showUpdateSheet(sheet, answered: answered)
    }

    fileprivate func failure(_ error: NSError, stage: InAppUpdate.Stage) -> InAppUpdate.Sheet {
        log.error("in-app update: Sparkle stopped \(stage): \(Self.words(error))")
        let bundle = Bundle.main.bundleURL
        let owner = (try? FileManager.default.attributesOfItem(atPath: bundle.path))?[.ownerAccountID] as? NSNumber
        let approval: InAppUpdate.Approval = owner.map { $0.uint32Value != getuid() } == true
            ? .anotherAccount : .folder(bundle.deletingLastPathComponent().path)
        var code = error.domain == SUSparkleErrorDomain ? error.code : -1
        // Sparkle 2.10.1 reports a changed archive as an installation error (4005), as it reports an installer that
        // did not start, and tells them apart only by its sentence (walked for #1087). The same sentence from
        // Sparkle's own table, in this Mac's language, tells them apart here.
        if [Self.feedImproperlySigned, Self.archiveImproperlySigned].contains(error.localizedDescription) {
            code = InAppUpdate.SparkleCode.signature
        }
        return InAppUpdate.failure(code: code, stage: stage, said: Self.said(error), sparkleSaid: Self.sparkleSaid(error),
                                   feed: feed, this: this, approval: approval)
    }

    private static func sparkleSentence(_ key: String) -> String {
        Bundle(for: SPUUpdater.self).localizedString(forKey: key, value: key, table: "Sparkle")
    }
    private static let feedImproperlySigned = sparkleSentence(
        "The update feed is improperly signed and could not be validated. Please try again later or contact the app developer.")
    private static let archiveImproperlySigned = sparkleSentence(
        "The update is improperly signed and could not be validated. Please try again later or contact the app developer.")

    fileprivate func nothingToInstall(_ error: NSError) -> InAppUpdate.Sheet {
        log.info("in-app update: nothing to install: \(Self.words(error))")
        let latest = (error.userInfo[SPULatestAppcastItemFoundKey] as? SUAppcastItem).map { Self.build($0) }
        let reason = (error.userInfo[SPUNoUpdateFoundReasonKey] as? NSNumber)?.intValue ?? 0
        return InAppUpdate.nothingToInstall(reason: reason, latest: latest, this: this, feed: feed)
    }

    fileprivate static func build(_ item: SUAppcastItem) -> InAppUpdate.Build {
        InAppUpdate.Build(version: item.displayVersionString, build: item.versionString)
    }

    fileprivate static func choice(_ choice: SPUUserUpdateChoice) -> InAppUpdate.Choice {
        switch choice {
        case .install: return .install
        case .skip: return .skip
        default: return .dismiss
        }
    }

    fileprivate static func sparkle(_ choice: InAppUpdate.Choice) -> SPUUserUpdateChoice {
        switch choice {
        case .install: return .install
        case .skip: return .skip
        case .dismiss: return .dismiss
        }
    }

    /// The error and the ones under it, outermost first.
    private static func chain(_ error: NSError) -> [NSError] {
        var errors = [error]
        while errors.count < 8, let under = errors.last?.userInfo[NSUnderlyingErrorKey] as? NSError { errors.append(under) }
        return errors
    }

    /// What the system said under Sparkle's own sentence (the network, the file system), or else Sparkle's innermost words.
    private static func said(_ error: NSError) -> String {
        let errors = chain(error)
        return (errors.first { $0.domain != SUSparkleErrorDomain } ?? errors.last ?? error).localizedDescription
    }

    private static func sparkleSaid(_ error: NSError) -> String {
        [error.localizedDescription, error.localizedRecoverySuggestion].compactMap { $0 }.joined(separator: " ")
    }

    /// The error whole, for shell.log.
    private static func words(_ error: NSError) -> String {
        chain(error).map { "\($0.localizedDescription) [\($0.domain) \($0.code)]" }.joined(separator: " Under it: ")
    }

    // MARK: - SPUUpdaterDelegate: where the feed is, and who may ask

    func feedURLString(for updater: SPUUpdater) -> String? { feed?.address }

    func allowedChannels(for updater: SPUUpdater) -> Set<String> { feed?.channels ?? [] }

    func updater(_ updater: SPUUpdater, mayPerform updateCheck: SPUUpdateCheck) throws {
        let check: InAppUpdate.Check
        switch updateCheck {
        case .updates: check = .updates
        case .updatesInBackground: check = .inBackground
        default: check = .information
        }
        guard let refusal = InAppUpdate.refusal(check, personAsked: personAsked) else { return }
        log.info(refusal)
        throw NSError(domain: "io.loonsec.looninspect.update", code: 1, userInfo: [
            NSLocalizedDescriptionKey: "LoonInspect reads its update feed only when a person chooses Check for Updates…."])
    }

    func updaterShouldPromptForPermissionToCheck(forUpdates updater: SPUUpdater) -> Bool { false }

    func updater(_ updater: SPUUpdater, willScheduleUpdateCheckAfterDelay delay: TimeInterval) {
        log.error("in-app update: Sparkle scheduled a check of its own in \(Int(delay)) s, which this build never asks for; "
            + "it is refused when it comes. Report this line with LoonInspect › About LoonInspect's version and build.")
    }

    // MARK: - SPUUpdaterDelegate: each step, in shell.log

    func updater(_ updater: SPUUpdater, didFinishLoading appcast: SUAppcast) {
        let offers = appcast.items.map { Self.build($0).description + ($0.channel.map { " in the channel \($0)" } ?? "") }
        log.info("in-app update: the feed answered and offers \(offers.isEmpty ? "nothing" : offers.joined(separator: ", "))")
    }

    func updater(_ updater: SPUUpdater, didFindValidUpdate item: SUAppcastItem) {
        log.info("in-app update: \(Self.build(item)) is newer than this \(this); its archive is \(item.fileURL?.absoluteString ?? "not named")")
    }

    func updater(_ updater: SPUUpdater, userDidMake choice: SPUUserUpdateChoice, forUpdate updateItem: SUAppcastItem,
                 state: SPUUserUpdateState) {
        let said = [SPUUserUpdateChoice.install: "install", .skip: "skip this version", .dismiss: "not now"][choice] ?? "\(choice.rawValue)"
        let why = choice != .dismiss || !updatesManaged ? ""
            : administrator().map { ", because \($0) (#1115)" } ?? ", because a configuration profile manages updates (#1115)"
        log.info("in-app update: the answer for \(Self.build(updateItem)) was: \(said)\(why)")
        switch choice {
        case .install: ui?.personAnsweredInstall(Self.build(updateItem))
        case .skip: ui?.updateAttemptEnded()
        default: break
        }
    }

    func updater(_ updater: SPUUpdater, failedToDownloadUpdate item: SUAppcastItem, error: Error) {
        log.error("in-app update: the download of \(Self.build(item)) failed: \(Self.words(error as NSError))")
    }

    // The Cancel of Sparkle's download window. Sparkle 2.10.1 then ends the request with no error, so
    // didAbortWithError never comes, and the attempt ends here, with nothing installed.
    func userDidCancelDownload(_ updater: SPUUpdater) {
        log.info("in-app update: Cancel was pressed \(driver.map { "\($0.stage)" } ?? "during the download"); nothing was "
            + "installed, and \(this) is still installed and running")
        ui?.updateAttemptEnded()
    }

    func updater(_ updater: SPUUpdater, willInstallUpdate item: SUAppcastItem) {
        log.info("in-app update: installing \(Self.build(item)) over \(this) at \(Bundle.main.bundlePath); the installer waits "
            + "for this app to quit, and the quit asks first while a collection run is in progress, then stops the server, "
            + "then the database")
    }

    // Install and Relaunch: Sparkle told its installer to reopen the app once it has replaced it, at whatever quit.
    func updaterWillRelaunchApplication(_ updater: SPUUpdater) { relaunchAsked = true }

    // Ready to Install, as Sparkle tells it when it downloaded on its own (off in this build; showReady otherwise).
    func updater(_ updater: SPUUpdater, willInstallUpdateOnQuit item: SUAppcastItem,
                 immediateInstallationBlock immediateInstallHandler: @escaping () -> Void) -> Bool {
        log.info("in-app update: \(Self.build(item)) is downloaded and will be installed when LoonInspect quits")
        installsAtTheQuit(Self.build(item))
        return false
    }

    func updater(_ updater: SPUUpdater, didAbortWithError error: Error) {
        let error = error as NSError
        guard error.code != InAppUpdate.SparkleCode.noUpdate else { return }
        (ready, relaunchAsked) = (nil, false)
        ui?.updateAttemptEnded()
        // Sparkle shows nothing when its permission prompt is cancelled; the person still reads why.
        if error.code == InAppUpdate.SparkleCode.installationCanceled, !sheetShown, let driver {
            show(failure(error, stage: driver.stage), answered: {})
        }
    }

    func updater(_ updater: SPUUpdater, didFinishUpdateCycleFor updateCheck: SPUUpdateCheck, error: Error?) {
        personAsked = false
        log.info("in-app update: this request is over" + (error.map { " (\(Self.words($0 as NSError)))" } ?? ", with no error"))
    }
}

/// Sparkle's standard windows for the path that works, and LoonInspect's own sheets for the two ends that
/// are not (#1087): a failure, and nothing to install. Everything else goes to the standard driver.
@MainActor
private final class UserDriver: NSObject, SPUUserDriver {
    private let standard = SPUStandardUserDriver(hostBundle: .main, delegate: nil)
    private unowned let owner: SparkleUpdater
    private(set) var stage = InAppUpdate.Stage.checking
    private var found: InAppUpdate.Build?
    /// Ready to Install's answer while nobody has given it. One answer reaches Sparkle, whichever comes first: the
    /// person's in Sparkle's window, or the cancel a configuration profile asks for (#1115).
    private var readyReply: ((SPUUserUpdateChoice) -> Void)?
    var readyAnswerOpen: Bool { readyReply != nil }

    init(owner: SparkleUpdater) { self.owner = owner }

    // Whether Sparkle may check on its own: it may not, and nobody is asked.
    func show(_ request: SPUUpdatePermissionRequest, reply: @escaping (SUUpdatePermissionResponse) -> Void) {
        reply(SUUpdatePermissionResponse(automaticUpdateChecks: false, sendSystemProfile: false))
    }

    func showUserInitiatedUpdateCheck(cancellation: @escaping () -> Void) {
        (stage, found) = (.checking, nil)
        standard.showUserInitiatedUpdateCheck(cancellation: cancellation)
    }

    func showUpdateFound(with appcastItem: SUAppcastItem, state: SPUUserUpdateState, reply: @escaping (SPUUserUpdateChoice) -> Void) {
        found = SparkleUpdater.build(appcastItem)
        // A profile, or a copy only an administrator can replace, that took updates over during the check (#1115):
        // nothing is offered, and the person reads why.
        if owner.updatesManaged {
            standard.dismissUpdateInstallation()
            reply(.dismiss)
            return owner.showManaged("the update the feed offered")
        }
        // And one that arrives while Sparkle's window is open: Install then downloads nothing.
        standard.showUpdateFound(with: appcastItem, state: state) { [weak self] choice in
            guard let self else { return reply(choice) }
            let answer = InAppUpdate.foundAnswer(SparkleUpdater.choice(choice), managed: self.owner.updatesManaged)
            reply(SparkleUpdater.sparkle(answer))
            if answer != SparkleUpdater.choice(choice) { self.owner.showManaged("Install") }
        }
    }

    func showUpdateReleaseNotes(with downloadData: SPUDownloadData) { standard.showUpdateReleaseNotes(with: downloadData) }

    func showUpdateReleaseNotesFailedToDownloadWithError(_ error: Error) { standard.showUpdateReleaseNotesFailedToDownloadWithError(error) }

    func showUpdateNotFoundWithError(_ error: Error, acknowledgement: @escaping () -> Void) {
        standard.dismissUpdateInstallation()  // its "Checking for updates" window, which the sheet replaces
        owner.show(owner.nothingToInstall(error as NSError), answered: acknowledgement)
    }

    func showUpdaterError(_ error: Error, acknowledgement: @escaping () -> Void) {
        standard.dismissUpdateInstallation()
        owner.show(owner.failure(error as NSError, stage: stage), answered: acknowledgement)
    }

    func showDownloadInitiated(cancellation: @escaping () -> Void) {
        if let found { stage = .downloading(found) }
        standard.showDownloadInitiated(cancellation: cancellation)
    }

    func showDownloadDidReceiveExpectedContentLength(_ expectedContentLength: UInt64) {
        standard.showDownloadDidReceiveExpectedContentLength(expectedContentLength)
    }

    func showDownloadDidReceiveData(ofLength length: UInt64) { standard.showDownloadDidReceiveData(ofLength: length) }

    func showDownloadDidStartExtractingUpdate() {
        if let found { stage = .unpacking(found) }
        standard.showDownloadDidStartExtractingUpdate()
    }

    func showExtractionReceivedProgress(_ progress: Double) { standard.showExtractionReceivedProgress(progress) }

    // From Ready to Install on, the update goes in at the next quit whether or not Install and Relaunch is pressed,
    // and Sparkle's Ready to Install window cannot be closed (walked for #1087). LoonInspect's window says so, and
    // Sparkle's window, with its Install and Relaunch, is brought back in front of it.
    func showReady(toInstallAndRelaunch reply: @escaping (SPUUserUpdateChoice) -> Void) {
        readyReply = reply
        // Updates taken out of the app's hands while the update downloaded (#1115): Sparkle cancels it, and nothing waits.
        if owner.updatesManaged {
            answerReady(.skip)
            return owner.showManaged("the downloaded update")
        }
        standard.showReady(toInstallAndRelaunch: { [weak self] choice in self?.answerReady(choice) })
        guard let found else { return }
        owner.installsAtTheQuit(found)
        owner.show(InAppUpdate.installsAtQuit(found), answered: {})
        standard.showUpdateInFocus()
    }

    /// The one answer Sparkle gets at Ready to Install. While updates are out of the app's hands, any answer cancels it.
    private func answerReady(_ choice: SPUUserUpdateChoice) {
        guard let reply = readyReply else { return }
        readyReply = nil
        let answer = InAppUpdate.readyAnswer(SparkleUpdater.choice(choice), managed: owner.updatesManaged)
        reply(SparkleUpdater.sparkle(answer))
        if answer == .skip { owner.readyCancelled() }
        if answer != SparkleUpdater.choice(choice) { owner.showManaged("Install and Relaunch") }
    }

    /// A profile took updates over while this update waited for the quit: Sparkle is told to cancel it, and its
    /// Ready to Install window goes.
    func cancelReady() {
        guard readyReply != nil else { return }
        answerReady(.skip)
        standard.dismissUpdateInstallation()
    }

    func showInstallingUpdate(withApplicationTerminated applicationTerminated: Bool, retryTerminatingApplication: @escaping () -> Void) {
        if let found { stage = .installing(found) }
        standard.showInstallingUpdate(withApplicationTerminated: applicationTerminated, retryTerminatingApplication: retryTerminatingApplication)
    }

    func showUpdateInstalledAndRelaunched(_ relaunched: Bool, acknowledgement: @escaping () -> Void) {
        standard.showUpdateInstalledAndRelaunched(relaunched, acknowledgement: acknowledgement)
    }

    func showUpdateInFocus() { standard.showUpdateInFocus() }

    func dismissUpdateInstallation() { standard.dismissUpdateInstallation() }
}
