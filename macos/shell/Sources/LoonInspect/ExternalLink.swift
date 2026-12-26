import Foundation

/// What a page may send out of the window: a web address, to the default browser. Any other kind of address belongs to
/// a file, a share or another app on this Mac, which macOS would open without asking first, so none is passed on.
enum ExternalLink {
    static func web(_ url: URL) -> URL? {
        guard ["http", "https"].contains(url.scheme?.lowercased()), url.host?.isEmpty == false else { return nil }
        return url
    }
}

/// What shell.log says of the addresses this launch did not open: each scheme once, and no more than `limit` of them, so
/// a page that keeps asking cannot fill the log. The scheme only, since the rest of the address is the page's text.
struct RefusedAddresses {
    static let limit = 20
    private var named: Set<String> = []

    mutating func line(for url: URL) -> String? {
        let scheme = (url.scheme ?? "").lowercased().prefix(32)
        guard named.count < Self.limit, named.insert(String(scheme)).inserted else { return nil }
        return "the page asked to open an address that begins \(scheme):, and it was not opened. Only a link to a web address "
            + "(http or https, with a host name) leaves the window, and only when it is clicked. Note the page you were on; "
            + "docs/troubleshooting.md §25 step 12 says what to do with it"
    }
}
