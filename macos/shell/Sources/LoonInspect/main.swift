import AppKit

// MCP attaches to an existing app; this must run before constructing its supervisor.
MCPCommand.handleIfRequested()

// LoonInspect.app's entry point. `--headless` does everything the app does except the window
// (start, health, the same stop on SIGTERM or SIGINT), for testing from a terminal.
let supervisor = Supervisor()
// A closed stderr pipe must not kill the shell and orphan its children; the write just fails.
signal(SIGPIPE, SIG_IGN)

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
    atexit { unlink(InventorySocket.path(getpid())) }
}

if CommandLine.arguments.contains("--headless") {
    var signalSources: [DispatchSourceSignal] = []
    for sig in [SIGTERM, SIGINT, SIGHUP] {
        signal(sig, SIG_IGN)
        let source = DispatchSource.makeSignalSource(signal: sig, queue: .global())
        source.setEventHandler {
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
