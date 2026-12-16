import Foundation

/// What the shell asks of its updater (#1074, #1087). `AppDelegate` holds this and never imports Sparkle,
/// so `macos/tests/window` compiles the real delegate with a fake behind it; the Sparkle-backed
/// one is `SparkleUpdater`, the only file in the shell that imports the framework.
@MainActor
protocol InAppUpdating: AnyObject {
    /// The updater started: the bundle carries a feed address and an update key, and Sparkle took them. Only
    /// then has the app menu LoonInspect › Check for Updates…, so it is read after `start(ui:)`.
    var isAvailable: Bool { get }
    /// A person may ask now: the updater started, and no check, download or install of its own is under way.
    var canCheck: Bool { get }
    /// Once, at launch, before the menu is built and before the services start, so a release whose server will
    /// not start can still be replaced. `shell.log` says whether in-app update is ready, and from which feed, or
    /// off, and why.
    func start(ui: InAppUpdateUI)
    /// A person chose LoonInspect › Check for Updates…: the one thing that reads the feed.
    func checkForUpdates()
    /// The update that goes in when this app quits, from Ready to Install until the attempt ends. Nil before it: a quit
    /// then installs nothing, or, in the moments Sparkle prepares the checked copy, installs it with nothing telling this
    /// app it will. The quit reads it, and asks first (#1089).
    var waitingToInstall: InAppUpdate.Waiting? { get }
    /// A configuration profile took updates over (#1115) while an update waited for the quit. One whose Ready to Install
    /// is still unanswered is cancelled, and nothing is installed. One whose Install and Relaunch was answered is already
    /// under way, and goes ahead. Nil when nothing waits.
    func dropWaitingInstall() -> InAppUpdate.Dropped?
}

/// What the updater asks of the window.
@MainActor
protocol InAppUpdateUI: AnyObject {
    /// One of LoonInspect's own sheets: a failure, nothing to install, or an update that goes in at the quit.
    /// A sheet on the window and never an app-modal alert, which would hold a quit until it was answered.
    func showUpdateSheet(_ sheet: InAppUpdate.Sheet, answered: @escaping () -> Void)
    /// The person answered Install for `asked`: Sparkle downloads it, and from Ready to Install it goes in at the next quit.
    func personAnsweredInstall(_ asked: InAppUpdate.Build)
    /// The attempt ended with nothing installed, and the app is still running to say so.
    func updateAttemptEnded()
}

/// In-app update's decisions and words, with no Sparkle in them, so the shell's tests read them.
enum InAppUpdate {
    /// The two keys of the bundle's own Info.plist that turn the updater on, stamped by build-app.sh from
    /// macos/update-feed.conf and sealed by the signature: where the feed is, and the key an update is signed with.
    static let feedKey = "SUFeedURL"
    static let publicKeyKey = "SUPublicEDKey"
    /// In the app's own environment, another feed: a candidate's, on its prerelease (ruled on #1074, 2026-12-05).
    static let feedVariable = "UPDATE_FEED_URL"
    /// The channel macos/scripts/make-appcast.sh puts a candidate's item in; read only with UPDATE_FEED_URL set.
    static let candidateChannel = "candidate"
    /// What a feed on GitHub's releases reaches: GitHub, which hands the file over from its release-assets host.
    static let feedHosts = "github.com and release-assets.githubusercontent.com"

    /// A version and its build number (CFBundleShortVersionString, CFBundleVersion). Sparkle orders by the build.
    struct Build: Codable, Equatable, CustomStringConvertible {
        let version: String
        let build: String
        var description: String { "\(version) (\(build))" }

        static func of(_ info: [String: Any]) -> Build {
            Build(version: info["CFBundleShortVersionString"] as? String ?? "0.0.0",
                  build: info["CFBundleVersion"] as? String ?? "unstamped")
        }

        /// What a version and a build number can be: read back from a file any process of this user can write.
        var isPlausible: Bool {
            func fits(_ value: String, _ allowed: String) -> Bool {
                (1...40).contains(value.count) && value.unicodeScalars.allSatisfy {
                    ($0.isASCII && CharacterSet.alphanumerics.contains($0)) || allowed.unicodeScalars.contains($0)
                }
            }
            return fits(version, ".-+") && fits(build, ".")
        }
    }

    // MARK: - on, or off and why

    private static func carries(_ info: [String: Any], _ key: String) -> Bool {
        !((info[key] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ?? true)
    }

    /// The line `shell.log` gets each time a build that cannot update itself is opened: that in-app update is
    /// off, why, and which Sparkle the bundle carries without running it. Nil for a build that carries both keys.
    static func offLine(_ info: [String: Any], sparkle: String?) -> String? {
        let feed = carries(info, feedKey), key = carries(info, publicKeyKey)
        guard !(feed && key) else { return nil }
        let why: String
        if !feed && !key {
            why = "This build carries no update feed address (\(feedKey)) and no update signing key (\(publicKeyKey)), "
                + "so the updater was not started and the menu has no item for it."
        } else {
            let (present, missing) = feed ? (feedKey, publicKeyKey) : (publicKeyKey, feedKey)
            why = "This build's Info.plist carries \(present) and not \(missing), and the updater needs both, "
                + "so it was not started. That is a fault in how this app was built, not a setting on this Mac: "
                + "report it with LoonInspect › About LoonInspect's version and build."
        }
        return "in-app update: off. \(why) Take an update by hand from the release's disk image "
            + "(Help › Using LoonInspect on This Mac). Sparkle \(sparkle ?? "(version not readable)") is in the bundle and is not running."
    }

    // MARK: - the feed, and who asks

    /// The feed a check reads, where that answer came from (for `shell.log`), and the channels it accepts.
    struct Feed: Equatable {
        let address: String
        let from: String
        let namedByEnvironment: Bool
        var channels: Set<String> { namedByEnvironment ? [candidateChannel] : [] }
        var host: String { URL(string: address)?.host ?? address }
    }

    /// The delegate's answer to Sparkle's `feedURLString(for:)`, and so the only feed this app reads (#1087).
    /// Sparkle would otherwise read `SUFeedURL` from the app's preferences before its Info.plist, and any
    /// process of this user can write there. The answer is the address this build's Info.plist carries, sealed
    /// by its signature; or the one `UPDATE_FEED_URL` in the app's own environment names, and only then are
    /// items in the candidate channel accepted. The key is the bundle's either way, so the signature decides.
    static func feed(info: [String: Any], environment: [String: String]) -> Feed? {
        let sealed = (info[feedKey] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        var from = "from this build's Info.plist"
        if let named = environment[feedVariable]?.trimmingCharacters(in: .whitespacesAndNewlines), !named.isEmpty {
            if let url = URL(string: named), ["https", "http"].contains(url.scheme?.lowercased() ?? ""), url.host?.isEmpty == false {
                return Feed(address: named, from: "named by \(feedVariable) in the app's environment", namedByEnvironment: true)
            }
            from += ", because \(feedVariable) in the app's environment is not an address (\(printable(named)))"
        }
        return sealed.isEmpty ? nil : Feed(address: sealed, from: from, namedByEnvironment: false)
    }

    /// The line `shell.log` gets each time a build that updates itself is opened.
    static func readyLine(feed: Feed, sparkle: String?) -> String {
        "in-app update: ready, Sparkle \(sparkle ?? "(version not readable)"). The feed is \(feed.address), \(feed.from)"
            + (feed.namedByEnvironment ? ", and its items in the channel \(candidateChannel) are accepted" : "")
            + ". What is installed is what this build's update key (\(publicKeyKey)) verifies. The feed is read only when "
            + "a person chooses LoonInspect › Check for Updates…; Sparkle's own schedule is off."
    }

    /// The kinds of check Sparkle asks to make: a person's, its schedule's in the background, and a probe.
    enum Check { case updates, inBackground, information }

    /// Only a person asks (#1087). Sparkle's schedule is off in Info.plist and in the preferences at every start,
    /// and this is the third place: any check Sparkle wants on its own is refused, and so is a person's kind of
    /// check that LoonInspect › Check for Updates… did not start. Nil when the check may go ahead.
    static func refusal(_ check: Check, personAsked: Bool) -> String? {
        let only = "only a person's request, LoonInspect › Check for Updates…, reads the feed. Nothing was sent."
        switch check {
        case .updates where personAsked: return nil
        case .updates: return "in-app update: refused a check that no Check for Updates… started; " + only
        case .inBackground: return "in-app update: refused a check Sparkle's own schedule wanted, which is off in this build; " + only
        case .information: return "in-app update: refused a check for update information nobody asked for; " + only
        }
    }

    // MARK: - the sheets

    /// One of LoonInspect's own sheets, and the line `shell.log` gets with it.
    struct Sheet: Equatable {
        let title: String
        let message: String
        let failure: Bool
        /// A person's check found nothing in the feed newer than this build. The window's page is told (#1088), so
        /// Settings › Support › Updates can say the feed does not offer a release LoonSec's update service names.
        var feedOffersNothingNewer = false
        var logLine: String { "in-app update: \(title). \(message)" }
    }

    /// Sparkle's error codes this maps, as `SUErrors.h` of the pinned release numbers them.
    enum SparkleCode {
        static let appcastParse = 1000, noUpdate = 1001, appcast = 1002, runningFromDiskImage = 1003
        static let resumeAppcast = 1004, translocated = 1005
        static let temporaryDirectory = 2000, download = 2001
        static let signature = 3001, validation = 3002
        static let authentication = 4001, missingInstallerTool = 4003, installation = 4005
        static let installationCanceled = 4007, agentInvalidation = 4010
    }

    /// How far a check had got when it failed, which tells the feed's signature from the archive's.
    enum Stage: Equatable, CustomStringConvertible {
        case checking, downloading(Build), unpacking(Build), installing(Build)
        var description: String {
            switch self {
            case .checking: return "while reading the feed"
            case .downloading(let build): return "while downloading \(build)"
            case .unpacking(let build): return "while checking and unpacking \(build)"
            case .installing(let build): return "while installing \(build)"
            }
        }
    }

    /// Why an administrator's approval was asked for, when macOS asked for one.
    enum Approval: Equatable { case anotherAccount, folder(String) }

    /// The sheet for a check that failed (the spike's table, docs/spikes/macos-in-app-update.md). `said` is what
    /// the system or Sparkle said under its own sentence, and `sparkleSaid` its own sentence.
    static func failure(code: Int, stage: Stage, said: String, sparkleSaid: String, feed: Feed?, this: Build,
                        approval: Approval) -> Sheet {
        // What was said goes inside a sentence of LoonInspect's: without its own closing stop.
        let said = String(said.trimmingCharacters(in: .whitespacesAndNewlines).reversed().drop { $0 == "." }.reversed())
        let sparkleSaid = sparkleSaid.trimmingCharacters(in: .whitespacesAndNewlines)
        let host = feed?.host ?? "its feed's address"
        let allow = feed?.host == "github.com" ? feedHosts + " are" : host + " is"
        let report = "report it privately (Settings › Support, Report a vulnerability privately)"
        var asked: Build? {
            switch stage {
            case .checking: return nil
            case .downloading(let build), .unpacking(let build), .installing(let build): return build
            }
        }
        switch code {
        // A feed that answers 404, or nothing that answers, reaches here as Sparkle's download error while the feed
        // is read (walked for #1087), and a feed Sparkle cannot read as one as its appcast errors.
        case SparkleCode.appcast, SparkleCode.appcastParse, SparkleCode.resumeAppcast,
             SparkleCode.download where stage == .checking, SparkleCode.temporaryDirectory where stage == .checking:
            return Sheet(title: "LoonInspect could not read its update feed", message:
                "LoonInspect could not read its update feed at \(host) (\(said)). Nothing was changed. Check this Mac's "
                + "connection and that \(allow) allowed, then choose Check for Updates… again, or take the disk image "
                + "from the release page.", failure: true)
        case SparkleCode.signature where stage == .checking, SparkleCode.validation where stage == .checking:
            return Sheet(title: "The update feed was refused", message:
                "The update feed did not carry LoonSec's signature, so LoonInspect did not read it. Nothing was "
                + "downloaded. Do not install this release from anywhere else until the release page says why; \(report).",
                failure: true)
        case SparkleCode.signature, SparkleCode.validation:
            return Sheet(title: "The download was refused", message:
                "The download of \(asked?.description ?? "the update") did not match LoonSec's signature and was thrown "
                + "away before it was unpacked. \(this) is still installed and running. A damaged download and a changed "
                + "one look the same from here: ask again, and if it repeats, \(report).", failure: true)
        case SparkleCode.download, SparkleCode.temporaryDirectory:
            return Sheet(title: "The download stopped", message:
                "The download of \(asked?.description ?? "the update") stopped: \(said). Nothing was changed. Ask again "
                + "with Check for Updates…; it starts over.", failure: true)
        case SparkleCode.installationCanceled:
            let because: String
            switch approval {
            case .anotherAccount: because = "the app belongs to another account"
            case .folder(let folder): because = "this account cannot change the folder it is in (\(folder))"
            }
            return Sheet(title: "The update was not installed", message:
                "The update was not installed: macOS's permission prompt was cancelled. An administrator has to approve "
                + "it because \(because). Ask again, or move LoonInspect to the Applications folder in your home folder, "
                + "where no approval is needed.", failure: true)
        case SparkleCode.authentication, SparkleCode.missingInstallerTool, SparkleCode.installation, SparkleCode.agentInvalidation:
            return Sheet(title: "The update was not installed", message:
                "macOS did not let LoonInspect start its installer (\(said)). Nothing was changed. An administrator can "
                + "install the disk image from the release page by hand.", failure: true)
        case SparkleCode.runningFromDiskImage, SparkleCode.translocated:
            // Sparkle's own sentence says what to do, and is kept.
            return Sheet(title: "LoonInspect cannot update itself from here", message: sparkleSaid, failure: true)
        default:
            return Sheet(title: "The update was not installed", message:
                "Check for Updates… stopped (Sparkle error \(code)): \(sparkleSaid)\(sparkleSaid.hasSuffix(".") ? "" : ".") "
                + "Nothing was changed: \(this) is still installed and running. Choose Check for Updates… again; if it says "
                + "the same, take the disk image from the release page, and report this sentence with logs/shell.log.", failure: true)
        }
    }

    /// The sheet for a check that found nothing to install. `reason` is Sparkle's SPUNoUpdateFoundReason.
    static func nothingToInstall(reason: Int, latest: Build?, this: Build, feed: Feed?) -> Sheet {
        var offers = "LoonInspect's signed update feed"
        if let feed, feed.namedByEnvironment { offers = "the feed \(feedVariable) names (\(feed.host))" }
        let message: String
        switch (reason, latest) {
        case (1, _): message = "\(this) is the newest version \(offers) offers, so there is nothing to install."
        case (2, let latest?): message = "This is \(this), newer than \(latest), the newest version \(offers) offers, so there is nothing to install."
        case (3, let latest?): message = "The newest version \(offers) offers, \(latest), needs a newer macOS than this Mac has, so there is nothing to install here. \(this) stays installed."
        case (4, let latest?): message = "The newest version \(offers) offers, \(latest), does not run on a macOS as new as this Mac's, so there is nothing to install here. \(this) stays installed."
        case (5, let latest?): message = "The newest version \(offers) offers, \(latest), needs an Apple silicon Mac, so there is nothing to install here. \(this) stays installed."
        default: message = "\(offers.prefix(1).uppercased() + offers.dropFirst()) offers nothing newer than \(this), so there is nothing to install."
        }
        // 3 to 5 with a version named: the feed offers a newer one, which this Mac cannot run.
        return Sheet(title: "No update to install", message: message, failure: false,
                     feedOffersNothingNewer: !((3...5).contains(reason) && latest != nil))
    }

    /// From Ready to Install, the update goes in at the next quit whether or not Install and Relaunch is pressed.
    static func installsAtQuit(_ asked: Build) -> Sheet {
        Sheet(title: "The update is ready", message: "\(asked) is downloaded and will be installed when LoonInspect quits: now, "
            + "with Install and Relaunch, or at the next quit.", failure: false)
    }

    // MARK: - an update asks first (#1089)

    /// An update waiting for the quit: what goes in, and whether LoonInspect then reopens (Install and Relaunch was
    /// pressed, and Sparkle's installer was told so) or not (it goes in at the next quit, whatever ends the app).
    struct Waiting: Equatable {
        let build: Build
        var relaunches: Bool
    }

    /// A collection run the server is performing, as the shell is told it (backend/app/api/shell.py).
    struct RunInProgress: Equatable {
        let jobId: String
        let connection: String
        let lockClass: String
        let startedAt: String
        var described: String {
            "the \(lockClass == "catalog" ? "catalog refresh" : "device sweep")\(connection.isEmpty ? "" : " on \(connection)") "
                + "(job \(jobId), since \(startedAt))"
        }
    }

    /// The server's answer: the runs in progress, none included, or no answer and why, for shell.log.
    enum RunsAnswer: Equatable { case runs([RunInProgress]), noAnswer(String) }

    /// The one question the shell asks its backend, with the token it gave this start of it (Supervisor).
    static let runsPath = "/api/shell/runs-in-progress"
    static let shellTokenHeader = "X-LoonInspect-Shell-Token"
    static let updateNowButton = "Update Now", afterThisRunButton = "After This Run"
    /// How often After This Run asks again while it waits.
    static let waitPollSeconds: TimeInterval = 15
    /// After This Run's asks in a row that get no answer before its wait ends without one, as a quit does at the first.
    static let waitUnansweredLimit = 3

    static func runsAnswer(status: Int?, body: Data?, failure: String?) -> RunsAnswer {
        let fields = body.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
        guard let status else { return .noAnswer("the local server did not answer (\(printable(failure ?? "no response")))") }
        guard status == 200 else {
            let detail = (fields?["detail"] as? String).map { ": \(printable($0))" } ?? ""
            return .noAnswer("the local server answered \(status)\(detail); backend.log says why")
        }
        let runs = (fields?["runs"] as? [[String: Any]])?.compactMap { run -> RunInProgress? in
            guard let job = run["jobId"] as? String, let lock = run["lockClass"] as? String,
                  let since = run["startedAt"] as? String else { return nil }
            return RunInProgress(jobId: printable(job), connection: printable(run["connectionName"] as? String ?? ""),
                                 lockClass: printable(lock), startedAt: printable(since))
        }
        guard let runs, runs.count == (fields?["runs"] as? [Any])?.count else {
            return .noAnswer("the local server's answer is not the list of runs this version of the shell reads")
        }
        return .runs(runs)
    }

    /// Why a quit cannot wait for a person's answer: the quit event says the Mac is logging out, restarting or
    /// shutting down. Nil for any other quit: the menu's, ⌘Q, the Dock's, Sparkle's Install and Relaunch, a script's.
    static func systemQuit(_ event: NSAppleEventDescriptor?) -> String? {
        guard let event, event.eventClass == AEEventClass(kCoreEventClass), event.eventID == AEEventID(kAEQuitApplication),
              let reason = event.attributeDescriptor(forKeyword: AEKeyword(kAEQuitReason))
                ?? event.paramDescriptor(forKeyword: AEKeyword(kAEQuitReason)) else { return nil }
        let code = reason.enumCodeValue != 0 ? reason.enumCodeValue : reason.typeCodeValue
        guard code != 0 else { return nil }
        let doing = [OSType(kAEShutDown): "shutting down", OSType(kAEShowShutdownDialog): "shutting down",
                     OSType(kAERestart): "restarting", OSType(kAEShowRestartDialog): "restarting"][code] ?? "logging out"
        return "this quit came from the Mac \(doing), which cannot wait for an answer"
    }

    /// What After This Run promises: word for word in the sheet, in the line that starts the wait and in the one
    /// that ends it, so shell.log shows whether it was kept.
    static func promise(_ waiting: Waiting) -> String {
        waiting.relaunches ? "LoonInspect installs \(waiting.build) and reopens"
            : "LoonInspect quits, and \(waiting.build) is installed as it quits"
    }

    /// The question, on LoonInspect's own sheet: the finding's sentence for one run (ruled on #1074), the same in
    /// the plural for more, the connections by name (a few, then how many more), and what After This Run does.
    static func runQuestion(_ runs: [RunInProgress], waiting: Waiting) -> Sheet {
        var names: [String] = []
        for run in runs where !run.connection.isEmpty && !names.contains(run.connection) { names.append(run.connection) }
        let shown = names.prefix(3), more = names.count - shown.count
        let listed = more > 0 ? shown.joined(separator: ", ") + " and \(more) more"
            : shown.count < 2 ? shown.joined() : shown.dropLast().joined(separator: ", ") + " and " + shown.last!
        let on = names.isEmpty ? "" : " on \(listed)"
        let said = runs.count == 1
            ? "A collection run is in progress\(on). Updating now stops it. What it has already written is kept, and it "
                + "runs again on its schedule."
            : "\(runs.count) collection runs are in progress\(on). Updating now stops them. What they have already written "
                + "is kept, and they run again on their schedules."
        return Sheet(title: runs.count == 1 ? "A collection run is in progress" : "\(runs.count) collection runs are in progress",
                     message: "\(said) After This Run waits until no collection run is in progress; then \(promise(waiting)).",
                     failure: false)
    }

    private static func stamp(_ date: Date) -> String { ISO8601DateFormatter().string(from: date) }

    /// The quit that installs an update, when it shows nothing: no run is in progress, or nobody could be asked.
    static func goesIn(_ waiting: Waiting, notAsked why: String?) -> String {
        let reopens = waiting.relaunches ? ", and LoonInspect reopens" : ""
        guard let why else {
            return "in-app update: no collection run is in progress, so nothing was asked; \(waiting.build) goes in at this quit\(reopens)"
        }
        return "in-app update: \(waiting.build) goes in at this quit\(reopens) without asking whether a collection run is in "
            + "progress: \(why). A run in progress ends interrupted (docs/runs.md §2)"
    }

    static func choseUpdateNow(_ waiting: Waiting, runs: [RunInProgress]) -> String {
        "in-app update: \(updateNowButton) was chosen; \(runs.map(\.described).joined(separator: "; ")) ends interrupted "
            + "(docs/runs.md §2), and \(waiting.build) goes in at the quit that follows"
            + (waiting.relaunches ? ", and LoonInspect reopens" : "")
    }

    static func choseAfterThisRun(_ waiting: Waiting, runs: [RunInProgress], since: Date, every: TimeInterval) -> String {
        "in-app update: \(afterThisRunButton) was chosen; waiting from \(stamp(since)) until no collection run is in progress "
            + "(now \(runs.map(\.described).joined(separator: "; "))), asking every \(Int(every.rounded(.up))) s; then "
            + "\(promise(waiting)). A quit meanwhile installs it at once"
    }

    static func stillWaiting(since: Date, started: [RunInProgress]) -> String {
        "in-app update: still waiting (since \(stamp(since))): another collection run started meanwhile, "
            + started.map(\.described).joined(separator: "; ")
    }

    static func waitUnanswered(since: Date, _ why: String, inARow: Int) -> String {
        "in-app update: still waiting (since \(stamp(since))): no answer (\(why)), \(inARow) in a row; the wait ends without "
            + "an answer at \(waitUnansweredLimit)"
    }

    /// The end of a wait: when it began, when it ended, and how.
    static func waitEnded(since: Date, at end: Date, _ how: String) -> String {
        "in-app update: the wait that began at \(stamp(since)) ended at \(stamp(end)): \(how)"
    }

    static func quitWhileAsked(_ waiting: Waiting) -> String {
        "in-app update: LoonInspect was quit while it asked about the collection run in progress; the quit goes ahead, "
            + "\(waiting.build) goes in at it, and the run ends interrupted (docs/runs.md §2)"
    }

    // MARK: - the attempt, across the relaunch

    /// An update a person answered Install for, written beside the data so the next launch can say whether it
    /// is the version asked for: Sparkle's windows end with the process that showed them.
    struct Attempt: Codable, Equatable {
        let at: String
        let from: Build
        let asked: Build
        /// UPDATE_CHECK and UPDATE_CHECK_URL from the app's environment. Sparkle reopens the app through Launch
        /// Services, which drops `open --env`, and a build started to be counted nowhere would then be counted.
        let carried: [String: String]
    }

    static let attemptFileName = "update-attempt.json"
    static let carriedNames = ["UPDATE_CHECK", "UPDATE_CHECK_URL"]

    private static func printable(_ value: String) -> String {
        String(String.UnicodeScalarView(value.unicodeScalars.prefix(200).map { CharacterSet.controlCharacters.contains($0) ? "?" : $0 }))
    }

    /// Why a value is not carried, or nil for one that is. Judged over the whole value, and in bytes, so that two
    /// values at the bound make a record `takeAttempt` still reads; `printable` keeps the first 200 scalars only.
    private static func notCarriable(_ value: String) -> String? {
        let bytes = value.utf8.count
        if bytes > 2048 { return "its value is \(bytes) bytes long, and at most 2048 are carried" }
        if value.unicodeScalars.contains(where: CharacterSet.controlCharacters.contains) {
            return "its value has a character in it that does not print, such as a line break, a tab or a zero-width space"
        }
        return nil
    }

    private static func isCarriable(_ name: String, _ value: String) -> Bool {
        carriedNames.contains(name) && notCarriable(value) == nil
    }

    /// The lines `shell.log` gets when Install is answered, one for each of UPDATE_CHECK and UPDATE_CHECK_URL that
    /// the app's environment holds and the record leaves out: which, why, and the next check. Never the value.
    static func notCarriedLines(_ environment: [String: String]) -> [String] {
        carriedNames.compactMap { name in
            guard let why = environment[name].flatMap(notCarriable) else { return nil }
            return "in-app update: \(name) from this app's environment is not carried across the relaunch: \(why). The launch "
                + "after the update gets no \(name) from this one, and its \"update check: the backend is told\" line here says "
                + "what the backend was told then. To have \(name) again, quit that launch and open the app with it in its "
                + "environment (docs/troubleshooting.md §51)."
        }
    }

    @discardableResult
    static func recordAttempt(asked: Build, from: Build, environment: [String: String], in support: URL,
                              now: Date = Date()) throws -> Attempt {
        let at = ISO8601DateFormatter().string(from: now)
        let attempt = Attempt(at: at, from: from, asked: asked, carried: environment.filter { isCarriable($0.key, $0.value) })
        let encoder = JSONEncoder()
        encoder.outputFormatting = .sortedKeys
        let file = support.appendingPathComponent(attemptFileName)
        try encoder.encode(attempt).write(to: file, options: .atomic)
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path)
        return attempt
    }

    static func removeAttempt(in support: URL) {
        try? FileManager.default.removeItem(at: support.appendingPathComponent(attemptFileName))
    }

    enum Found: Equatable { case attempt(Attempt), unreadable }

    /// The record a launch finds, taken by a rename so no other launch reads it too; nil when there is none.
    static func takeAttempt(in support: URL) -> Found? {
        let file = support.appendingPathComponent(attemptFileName)
        let taken = support.appendingPathComponent("\(attemptFileName).\(getpid())")
        guard rename(file.path, taken.path) == 0 else { return nil }
        defer { try? FileManager.default.removeItem(at: taken) }
        guard let data = try? Data(contentsOf: taken), data.count < 16_384,
              let attempt = try? JSONDecoder().decode(Attempt.self, from: data),
              attempt.from.isPlausible, attempt.asked.isPlausible, ISO8601DateFormatter().date(from: attempt.at) != nil,
              attempt.carried.allSatisfy({ isCarriable($0.key, $0.value) }) else { return .unreadable }
        return .attempt(attempt)
    }

    /// What the first launch after an attempt says in `shell.log`: the version asked for, or not it.
    static func afterwardsLine(_ attempt: Attempt, now: Build) -> String {
        if now.build == attempt.asked.build {
            return "in-app update: this is \(now), the version the update of \(attempt.at) asked for, in place of \(attempt.from)."
        }
        return "in-app update: the update of \(attempt.at) set out to replace \(attempt.from) with \(attempt.asked), and this is "
            + "\(now). Nothing outside the app was changed. Choose LoonInspect › Check for Updates… to ask again, or take "
            + "the release's disk image by hand (docs/troubleshooting.md §51)."
    }

    /// The same, for the window's page: a read-only `window.looninspectLastUpdate`, defined at document start on
    /// this backend's origin only, in the session that first launched after the attempt (#1088 reads it).
    static func pageScript(_ attempt: Attempt, now: Build, port: Int) -> String {
        let fields: [String: Any] = [
            "at": attempt.at, "from": attempt.from.version, "fromBuild": attempt.from.build,
            "asked": attempt.asked.version, "askedBuild": attempt.asked.build,
            "now": now.version, "nowBuild": now.build, "installed": now.build == attempt.asked.build,
        ]
        let json = (try? JSONSerialization.data(withJSONObject: fields, options: .sortedKeys)).map { String(decoding: $0, as: UTF8.self) } ?? "{}"
        return """
            if (location.origin === "http://127.0.0.1:\(port)") {
              Object.defineProperty(window, "looninspectLastUpdate", { value: Object.freeze(\(json)) });
            }
            """
    }

    // MARK: - the window's page asks (#1088)

    /// The one message the window's page posts, in its own world: a person asked. Its body is never read.
    static let pageMessage = "looninspectUpdate"
    /// What this window can do, for its page: true, this build's updater started; false, it did not. A browser has none.
    static let pageCapability = "looninspectCanUpdate"
    /// Events on the page's window: a person's check began; one found nothing in the feed newer than this build.
    static let pageAskedEvent = "looninspectupdateasked", pageNotOfferedEvent = "looninspectupdatenotoffered"

    /// Read-only, defined at document start, in the main frame (the user script's own setting) on this origin only.
    static func capabilityScript(canUpdate: Bool, port: Int) -> String {
        """
        if (location.origin === "http://127.0.0.1:\(port)") {
          Object.defineProperty(window, "\(pageCapability)", { value: \(canUpdate) });
        }
        """
    }

    /// The line `shell.log` gets each time the value is handed to the window: which answer, and why for false.
    static func capabilityLine(canUpdate: Bool) -> String {
        canUpdate
            ? "in-app update: the window's page is told it can install updates (\(pageCapability) true): its update icon, "
                + "the update notice and Settings › Support › Updates ask as LoonInspect › Check for Updates… does"
            : "in-app update: the window's page is told it cannot install updates (\(pageCapability) false), because this "
                + "build's updater is off, as the in-app update: off line at this launch says; the page shows the steps by "
                + "hand, with the release's disk image"
    }

    /// Who may ask: this window's main frame on this instance's origin, as WebKit reports the frame, whatever the message
    /// says. Nil when it may; otherwise the line `shell.log` gets, which names who was refused and never what it sent.
    static func pageRefusal(mainFrame: Bool, scheme: String, host: String, port: Int, instancePort: Int?) -> String? {
        let origin = host.isEmpty ? "a page with no address of its own (\(scheme.isEmpty ? "an opaque origin" : "\(scheme):"))"
            : "\(scheme)://\(host)\(port > 0 ? ":\(port)" : "")"
        let ours = instancePort.map { "http://127.0.0.1:\($0)" }
        let from: String
        if !mainFrame {
            from = "a frame inside the window's page, on \(origin)"
        } else if "\(scheme)://\(host):\(port)" != ours {
            from = host.isEmpty ? origin : "a page on \(origin)"
        } else {
            return nil
        }
        return "in-app update: refused a request to check for updates from \(printable(from)): only the window's own page, "
            + "in its main frame on \(ours ?? "this instance's address while its server runs"), may ask, and what a request "
            + "carries is never read. Nothing was asked. LoonInspect's own page sends none from there; if this repeats, note "
            + "what the window showed and report this line (docs/troubleshooting.md §51 step 8)"
    }

    /// The line for a request the shell took from the window's page; when nothing more was asked, why.
    static func pageAsked(notPassedOn why: String?) -> String {
        "in-app update: the window's page asked (its update icon, the update notice or Settings › Support › Updates); what "
            + "it sent is not read. " + (why.map { "Nothing more was asked: \($0)" } ?? "It does what LoonInspect › Check for Updates… does")
    }

    static let notOfferedLine = "in-app update: the window's page is told the feed offers nothing newer than this build, so "
        + "Settings › Support › Updates says the signed feed does not offer a newer release LoonSec's update service names"

    // MARK: - updates an organization manages (#1115)

    /// A person's answer in Sparkle's windows (SPUUserUpdateChoice), without Sparkle.
    enum Choice: Equatable { case install, skip, dismiss }

    /// The answer Sparkle gets for an update it found. While a configuration profile manages updates, Install
    /// downloads nothing: the update is put aside, as Not Now does, and the person reads why.
    static func foundAnswer(_ choice: Choice, managed: Bool) -> Choice { managed && choice == .install ? .dismiss : choice }

    /// The answer Sparkle gets at Ready to Install. While a profile manages updates, every answer cancels the update
    /// that has begun installing, which Sparkle 2.10.1 does for Skip here (SPUUserDriver.h), and the version is not
    /// skipped later. Not Now would leave it to go in at the quit.
    static func readyAnswer(_ choice: Choice, managed: Bool) -> Choice { managed ? .skip : choice }

    /// What became of an update waiting for the quit when a profile took updates over.
    enum Dropped: Equatable { case cancelled(Build), underway(Build) }

    /// `answerOpen`: Ready to Install has not been answered, so Sparkle can still be told to cancel.
    static func dropped(_ waiting: Waiting?, answerOpen: Bool) -> Dropped? {
        waiting.map { answerOpen ? .cancelled($0.build) : .underway($0.build) }
    }

    /// `why`: only an administrator can replace this copy now (`ManagedSettings.Settings.updatesByAdministrator`), in
    /// place of a profile.
    static func droppedLine(_ dropped: Dropped, this: Build, why: String? = nil) -> String {
        if let why {
            switch dropped {
            case .cancelled(let build):
                return "in-app update: \(why), so \(build), downloaded and waiting for the quit, was cancelled before it "
                    + "was installed; \(this) stays installed, and an administrator installs updates"
            case .underway(let build):
                return "in-app update: \(why), and \(build) is installed at the quit all the same: Install and Relaunch "
                    + "was answered before that changed, and an installer stopped midway could leave the app half replaced"
            }
        }
        switch dropped {
        case .cancelled(let build):
            return "in-app update: a configuration profile sets UpdateAuthority to MDM, so \(build), downloaded and waiting "
                + "for the quit, was cancelled before it was installed; \(this) stays installed"
        case .underway(let build):
            return "in-app update: a configuration profile sets UpdateAuthority to MDM, and \(build) is installed at the quit "
                + "all the same: Install and Relaunch was answered before the profile arrived, and an installer stopped midway "
                + "could leave the app half replaced. The profile is in force from the launch after it"
        }
    }

    /// LoonInspect's own sheet, in place of any check, while a profile manages updates: the version installed, who
    /// updates it, and the next step. It sends nobody to the release page: a copy installed by hand is what the
    /// profile is there to prevent.
    static func managedSheet(this: Build) -> Sheet {
        Sheet(title: "Your organization manages updates", message: "Your organization manages LoonInspect's updates on this "
            + "Mac with a configuration profile, so LoonInspect does not check for, download or install updates itself. This "
            + "is \(this). For a newer version, ask your IT team, or look for LoonInspect in your organization's Self Service "
            + "app.", failure: false)
    }

    /// The sheet once a profile that managed updates at launch is gone: the updater was not started at this launch.
    static func noLongerManagedSheet(this: Build) -> Sheet {
        Sheet(title: "Updates are no longer managed", message: "A configuration profile managed LoonInspect's updates on "
            + "this Mac when LoonInspect opened, and it no longer does. Quit and reopen LoonInspect, then choose Check for "
            + "Updates… again. This is \(this).", failure: false)
    }

    /// The line a launch gets in place of the updater's ready line while a profile manages updates.
    static let managedOffLine = "in-app update: off. A configuration profile sets UpdateAuthority to MDM: the organization "
        + "installs LoonInspect's updates on this Mac, so the updater was not started, its feed is not read, and nothing is "
        + "downloaded or installed. Check for Updates… says so, and the backend is told UPDATE_AUTHORITY=mdm and "
        + "UPDATE_CHECK=false (docs/macos-app.md, Updates)"

    /// The lines for a profile that arrives, or goes, while LoonInspect runs.
    static let managedNowLine = "in-app update: a configuration profile now sets UpdateAuthority to MDM, while LoonInspect "
        + "runs. Check for Updates… and the window's page say the organization manages updates, nothing is downloaded or "
        + "installed from here, and the backend restarts told UPDATE_AUTHORITY=mdm and UPDATE_CHECK=false"

    static func unmanagedNowLine(updaterStarted: Bool) -> String {
        "in-app update: no configuration profile sets UpdateAuthority to MDM any more. The backend restarts told what Check "
            + "for Updates Daily says, and "
            + (updaterStarted ? "Check for Updates… reads the signed feed again"
                : "Check for Updates… reads the signed feed from the next launch: the updater was not started at this one")
    }

    /// The capability line while a profile manages updates: the page is told false, and the server's status says why.
    static let managedCapabilityLine = "in-app update: the window's page is told it cannot install updates (\(pageCapability) "
        + "false), because a configuration profile sets UpdateAuthority to MDM; the page says the organization manages "
        + "updates, as the server's update status does"

    /// Why a request from the window's page, or Install in Sparkle's window, asked nothing more.
    static let managedReason = "a configuration profile sets UpdateAuthority to MDM, so the organization manages updates and "
        + "LoonInspect's own sheet says so"

    // MARK: - a copy only an administrator can replace (#1115)

    // `why` is `ManagedSettings.Settings.updatesByAdministrator`: the copy belongs to another account, cannot be changed
    // by the account running it, or came from the package for managed Macs. Each of these stands in for the profile's
    // words above while no profile manages updates.

    /// LoonInspect's own sheet, in place of any check: why, the version installed, and how an administrator installs a
    /// newer one.
    static func administratorSheet(this: Build, why: String) -> Sheet {
        Sheet(title: "An administrator updates LoonInspect", message: "\(sentence(why)), so LoonInspect does not check for, "
            + "download or install updates itself: an administrator installs them. This is \(this). For a newer version, "
            + "ask whoever manages this Mac to install it, with the release's disk image or through your organization's "
            + "device management.", failure: false)
    }

    /// The sheet once the account running LoonInspect can replace a copy that only an administrator could replace at
    /// launch: the updater was not started at this launch.
    static func noLongerAdministeredSheet(this: Build) -> Sheet {
        Sheet(title: "LoonInspect can update itself again", message: "When LoonInspect opened, only an administrator could "
            + "replace it on this Mac, and the account running it now can. Quit and reopen LoonInspect, then choose Check "
            + "for Updates… again. This is \(this).", failure: false)
    }

    /// The line a launch gets in place of the updater's ready line.
    static func administratorOffLine(_ why: String) -> String {
        "in-app update: off. \(sentence(why)), so an administrator installs LoonInspect's updates on this Mac: the updater "
            + "was not started, its feed is not read, and nothing is downloaded or installed. Check for Updates… says so, "
            + "and Check for Updates Daily still tells the backend what it says (docs/macos-app.md, Updates)"
    }

    /// The lines for a copy that comes to need an administrator, or stops needing one, while LoonInspect runs.
    static func administratorNowLine(_ why: String) -> String {
        "in-app update: while LoonInspect runs, \(why). Check for Updates…, from the menu or the window's page, now says an "
            + "administrator installs updates, and nothing is downloaded or installed from here"
    }

    static func administratorGoneLine(updaterStarted: Bool) -> String {
        "in-app update: the account running LoonInspect can replace it again, and "
            + (updaterStarted ? "Check for Updates… reads the signed feed again"
                : "Check for Updates… reads the signed feed from the next launch: the updater was not started at this one")
    }

    /// The capability line: the page is told false.
    static func administratorCapabilityLine(_ why: String) -> String {
        "in-app update: the window's page is told it cannot install updates (\(pageCapability) false), because \(why); "
            + "an administrator installs them"
    }

    /// Why a request from the window's page, or Install in Sparkle's window, asked nothing more.
    static func administratorReason(_ why: String) -> String {
        "\(why), so an administrator installs updates and LoonInspect's own sheet says so"
    }

    /// A reason at the start of a sentence.
    private static func sentence(_ why: String) -> String { why.prefix(1).uppercased() + why.dropFirst() }
}
