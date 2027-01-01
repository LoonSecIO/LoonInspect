import AppKit

/// Minutes since an installation that never finished reserved maintenance, when this app may open past it (#1116):
/// after half an hour without a sleep, which no installation needs, and only if every file of this app is as it
/// was signed. Both are the rule of macos/mgmt/main.swift. Anything that cannot be told is a reservation that holds.
func strandedMinutes(_ gate: stat) -> Int? {
    var woke = timeval(), size = MemoryLayout<timeval>.size
    guard sysctlbyname("kern.waketime", &woke, &size, nil, 0) == 0 else { return nil }
    let now = Date().timeIntervalSince1970, made = TimeInterval(gate.st_mtimespec.tv_sec)
    let age = now - max(made, TimeInterval(woke.tv_sec))
    guard gate.st_uid == 0, gate.st_mode & S_IFMT == S_IFDIR, gate.st_mode & 0o022 == 0, age >= 30 * 60 else { return nil }
    var running: SecCode?, onDisk: SecStaticCode?
    guard SecCodeCopySelf([], &running) == errSecSuccess, let running,
          SecCodeCopyStaticCode(running, [], &onDisk) == errSecSuccess, let onDisk,
          SecStaticCodeCheckValidity(onDisk, SecCSFlags(rawValue: kSecCSStrictValidate | kSecCSCheckNestedCode
              | kSecCSCheckAllArchitectures), nil) == errSecSuccess else { return nil }
    return Int((now - made) / 60)
}

// The installer places this gate before checking every session. A new process either
// sees the gate here or is already visible to the check. Never start services under it,
// unless the installation that placed it is long gone.
var maintenance = stat()
let looked = lstat("/private/var/run/io.loonsec.looninspect.maintenance", &maintenance), reason = errno
let openedPast = looked == 0 ? strandedMinutes(maintenance) : nil
if looked == 0 ? openedPast == nil : reason != ENOENT {
    let message = "LoonInspect is waiting for Mac maintenance to finish. Retry after installation or removal. If this persists, ask IT to check the installer log."
    if CommandLine.arguments.count == 1 {
        let alert = NSAlert()
        alert.messageText = "LoonInspect cannot open during maintenance"
        alert.informativeText = message
        alert.runModal()
    }
    fputs(message + "\n", stderr)
    exit(75)
}

// MCP attaches to an existing app; this must run before constructing its supervisor.
MCPCommand.handleIfRequested()

// LoonInspect.app's entry point. `--headless` does everything the app does except the window
// (start, health, the same stop on SIGTERM or SIGINT), for testing from a terminal.
let supervisor = Supervisor()
// A closed stderr pipe must not kill the shell and orphan its children; the write just fails.
signal(SIGPIPE, SIG_IGN)
if let openedPast {
    supervisor.log.info("opened past a maintenance reservation \(openedPast) minutes old: an installation or removal "
        + "of LoonInspect began and did not finish. Every file of this app is as it was signed. The next "
        + "managed installation releases the reservation, and so does a restart (docs/troubleshooting.md §53)")
}

// Start only in an app session. The CLI reads an activity summary, never the shell token or run list.
let inventoryListener = InventorySocket.serve {
    switch supervisor.collectionRunsInProgress(timeout: 1.2) {
    case .runs(let runs): return .reply(for: runs.map(\.lockClass))
    case .noAnswer: return .unknown
    }
}
if inventoryListener == nil {
    supervisor.log.error("Collection status is unavailable to looninspectctl. Quit and reopen the app to retry.")
} else {
    // @Sendable: --headless quits from another thread than the main one, and so runs this there.
    atexit { @Sendable in unlink(InventorySocket.path(getpid())) }
}

if CommandLine.arguments.contains("--headless") {
    var signalSources: [DispatchSourceSignal] = []
    for sig in [SIGTERM, SIGINT, SIGHUP] {
        signal(sig, SIG_IGN)
        let source = DispatchSource.makeSignalSource(signal: sig, queue: .global())
        // @Sendable: this runs off the main thread. Without it the Swift 6 language mode takes a closure made here
        // for the main actor's, and ends the process at the signal with the services still running (#1165).
        source.setEventHandler { @Sendable in
            supervisor.log.info("signal \(sig): stopping")
            supervisor.stop()
            exit(0)
        }
        source.resume()
        signalSources.append(source)
    }
    supervisor.onUnexpectedExit = { _ in
        supervisor.stop()
        exit(1)
    }
    DispatchQueue.global(qos: .userInitiated).async {
        do {
            let port = try supervisor.start()
            print("LoonInspect is up at http://127.0.0.1:\(port)/ (SIGTERM or Ctrl-C stops it)")
            fflush(stdout)
        } catch {
            guard !supervisor.isStopping else { return }
            supervisor.log.error("\(error)")
            supervisor.stop()
            exit(1)
        }
    }
    withExtendedLifetime(signalSources) { dispatchMain() }
} else {
    // Top-level code runs on the main thread; say so, since the delegate is main-actor isolated.
    MainActor.assumeIsolated {
        let app = NSApplication.shared
        // --headless has no updater: it has no window to ask from or to show what happened.
        let delegate = AppDelegate(supervisor: supervisor, updater: SparkleUpdater(log: supervisor.log))
        app.delegate = delegate
        app.setActivationPolicy(.regular)
        app.run()
    }
}
