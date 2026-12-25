import Foundation

@main struct ExternalLinkTests {
    static func main() {
        for web in ["https://github.com/LoonSecIO", "http://jamf.example.invalid/computers.html?id=7", "HTTPS://example.invalid/"] {
            precondition(ExternalLink.web(URL(string: web)!)?.absoluteString == web, web)
        }
        let others = ["file:///Applications/Example.app", "FILE:///Applications/Example.app", "smb://files.example.invalid/share",
                      "afp://files.example.invalid/share", "ssh://host.example.invalid", "vnc://host.example.invalid", "x-example://payload",
                      "mailto:a@example.invalid", "javascript:void(0)", "data:text/html,x", "about:blank", "blob:http://127.0.0.1:1/7",
                      "http:///no-host", "https:x", "//files.example.invalid/share", "devices"]
        for other in others {
            let url = URL(string: other)!
            precondition(ExternalLink.web(url) == nil, other)
            var refused = RefusedAddresses()
            let line = refused.line(for: url)!
            for part in ["example.invalid", "payload", "Applications", "text/html", "void", "127.0.0.1", "devices"] {
                precondition(!line.contains(part), "the log line carries the address: \(other)")
            }
        }
        // One line for each scheme, whatever its case and address, and a bound on them all.
        var refused = RefusedAddresses()
        precondition(refused.line(for: URL(string: "smb://a.example.invalid")!)?.contains("begins smb:, and it was not opened") == true)
        precondition(refused.line(for: URL(string: "SMB://b.example.invalid")!) == nil, "a scheme is named once")
        let lines = (0..<1000).compactMap { refused.line(for: URL(string: "x\($0)://a")!) }
        precondition(lines.count == RefusedAddresses.limit - 1, "\(lines.count) lines for made-up schemes")
        precondition(!lines.contains { $0.count > 400 })
        var long = RefusedAddresses()
        precondition(long.line(for: URL(string: String(repeating: "x", count: 5000) + "://a")!)!.count < 400, "a long scheme is cut")
        print("PASS: only http and https addresses with a host leave the window, and a refused one is named once")
    }
}
