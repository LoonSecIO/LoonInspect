import Foundation

final class ShellLog: @unchecked Sendable {
    private let lock = NSLock()
    private var entries: [String] = []
    func info(_ message: String) { record(message) }
    func error(_ message: String) { record(message) }
    var lines: [String] { lock.lock(); defer { lock.unlock() }; return entries }
    private func record(_ message: String) {
        lock.lock(); defer { lock.unlock() }
        entries.append(message)
    }
}

/// No Keychain, database, process launch, or file logging occurs in this fake.
final class Supervisor: @unchecked Sendable {
    let log = ShellLog()
    let support: URL
    let logDir: URL
    var onProgress: (@Sendable (String, String) -> Void)?
    var onUnexpectedExit: (@Sendable (String) -> Void)?
    let releaseStart: DispatchSemaphore
    private let lock = NSLock()
    private let testPort: Int
    private var stopping = false
    private var stops = 0
    private var entered = false
    private var returned = false

    init(port: Int, directory: URL, delayedStart: Bool = false) {
        testPort = port
        support = directory
        logDir = directory.appendingPathComponent("logs")
        releaseStart = DispatchSemaphore(value: delayedStart ? 0 : 1)
    }
    var isStopping: Bool { locked { stopping } }
    var stopCount: Int { locked { stops } }
    var startEntered: Bool { locked { entered } }
    var startReturned: Bool { locked { returned } }
    private func locked<T>(_ operation: () -> T) -> T {
        lock.lock(); defer { lock.unlock() }; return operation()
    }
    func start() throws -> Int {
        locked { entered = true }
        releaseStart.wait()
        locked { returned = true }
        return testPort
    }
    /// Run as the real supervisor would begin stopping or restarting the backend, on its own thread:
    /// the harness reads there what the window showed when the port was about to be let go.
    var onStop: (@Sendable () -> Void)?
    var onRestart: (@Sendable () -> Void)?
    func stop() { onStop?(); locked { stops += 1; stopping = true } }
    func claimToken() -> String? { nil }

    // Check for Updates Daily, held in memory: no preferences are read or written.
    var updateCheckSetByEnvironment = false
    private var choice = true, toldBackend = true, restarts = 0
    private var choiceChanged: (@Sendable () -> Void)?
    var checksForUpdatesDaily: Bool {
        get { locked { choice } }
        set { locked { choice = newValue }; choiceChanged?() }
    }
    var updateCheckChanged: Bool { locked { choice != toldBackend } }
    var restartCount: Int { locked { restarts } }
    func observeUpdateCheckChoice(_ changed: @escaping @Sendable () -> Void) { choiceChanged = changed }
    func restartBackend() throws { onRestart?(); locked { restarts += 1; toldBackend = choice } }

    // The app's own environment, held in memory, and what an update carried across its relaunch (#1087).
    var environment: [String: String] = [:]
    var carriedAcrossUpdate: [String: String] = [:]
    var appEnvironment: [String: String] { carriedAcrossUpdate.merging(environment) { $1 } }

    // What the server says about collection runs in progress, set by a test: no server is asked (#1089).
    private var answer = InAppUpdate.RunsAnswer.runs([]), asked = 0, queued: [InAppUpdate.RunsAnswer] = []
    var runsAnswer: InAppUpdate.RunsAnswer {
        get { locked { answer } }
        set { locked { answer = newValue } }
    }
    var runsAsked: Int { locked { asked } }
    /// Answers given once each, in order, before `runsAnswer` again.
    func queueRunsAnswers(_ answers: [InAppUpdate.RunsAnswer]) { locked { queued += answers } }
    func collectionRunsInProgress(timeout: TimeInterval) -> InAppUpdate.RunsAnswer {
        locked { asked += 1; return queued.isEmpty ? answer : queued.removeFirst() }
    }
}

/// Stands where SparkleUpdater stands in the app, so the harness never links Sparkle. It reads no feed:
/// a test speaks for Sparkle through the window it was handed (`ui`).
@MainActor
final class FakeInAppUpdater: InAppUpdating {
    private(set) var starts = 0
    private(set) var checks = 0
    /// Whether the updater "starts": what `isAvailable` answers once it has been started, and only then.
    var startsWell = false
    private(set) var askedBeforeStart = false
    var isAvailable: Bool {
        if starts == 0 { askedBeforeStart = true }
        return startsWell && starts > 0
    }
    var canCheck = true
    /// What a quit would install, as Sparkle's Ready to Install leaves it (#1089).
    var waitingToInstall: InAppUpdate.Waiting?
    private(set) weak var ui: InAppUpdateUI?
    func start(ui: InAppUpdateUI) { starts += 1; self.ui = ui }
    func checkForUpdates() { checks += 1 }
}
