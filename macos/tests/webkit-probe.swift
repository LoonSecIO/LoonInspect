import AppKit
import WebKit

// How WebKit reports changes in a page's own store, by the route a value arrives and by who keeps the store alive.
@MainActor final class Notices: NSObject, WKHTTPCookieStoreObserver {
    var count = 0
    nonisolated func cookiesDidChange(in store: WKHTTPCookieStore) { MainActor.assumeIsolated { count += 1 } }
}
@MainActor func wait(_ seconds: Double) async { try? await Task.sleep(for: .milliseconds(Int(seconds * 1000))) }

@MainActor func run(_ base: URL) async {
    var kinds: [(String, WKWebsiteDataStore)] = [("ephemeral", .nonPersistent())]
    let id = UUID()
    if CommandLine.arguments.contains("--persistent") { kinds.append(("persistent", WKWebsiteDataStore(forIdentifier: id))) }
    for (kind, store) in kinds {
        for held in [false, true] {
            let configuration = WKWebViewConfiguration()
            configuration.websiteDataStore = store
            let web = WKWebView(frame: NSRect(x: 0, y: 0, width: 400, height: 300), configuration: configuration)
            let notices = Notices()
            var keep: WKHTTPCookieStore?
            if held { keep = web.configuration.websiteDataStore.httpCookieStore }
            (keep ?? web.configuration.websiteDataStore.httpCookieStore).add(notices)
            web.load(URLRequest(url: base))
            await wait(3)
            var line = "\(kind) held=\(held) after-first-load=\(notices.count)"
            for (route, script) in [("script", "document.cookie='v\(held ? 1 : 0)_script=1; Max-Age=600; path=/'; true"),
                                    ("reply", "fetch('/set?v\(held ? 1 : 0)_reply').then(() => 1); true"),
                                    ("again", "fetch('/set?v\(held ? 1 : 0)_reply').then(() => 1); true")] {
                let before = notices.count
                _ = try? await web.evaluateJavaScript(script)
                await wait(3)
                let names = await web.configuration.websiteDataStore.httpCookieStore.allCookies().map(\.name)
                line += " \(route)=\(notices.count - before)/\(names.contains { $0.hasSuffix(route == "again" ? "_reply" : "_" + route) } ? "stored" : "absent")"
            }
            let before = notices.count
            web.load(URLRequest(url: base.appendingPathComponent("set").appending(queryItems: [URLQueryItem(name: "v\(held ? 1 : 0)_load", value: nil)])))
            await wait(3)
            line += " load=\(notices.count - before)"
            print(line); fflush(stdout)
            withExtendedLifetime((keep, notices, web)) {}
        }
    }
    kinds.removeAll()
    if CommandLine.arguments.contains("--persistent") { try? await WKWebsiteDataStore.remove(forIdentifier: id) }
    exit(0)
}

MainActor.assumeIsolated {
    let app = NSApplication.shared
    app.setActivationPolicy(.prohibited)
    Task { await run(URL(string: CommandLine.arguments[1])!) }
    DispatchQueue.global().asyncAfter(deadline: .now() + 120) { print("probe timed out"); exit(2) }
    app.run()
}
