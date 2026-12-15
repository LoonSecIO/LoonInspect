import AppKit

@MainActor
private final class GuideDocumentView: NSView {
    override var isFlipped: Bool { true }
}

/// A local explanation of the Mac installation's operating and data boundaries.
@MainActor
final class MacGuideWindow: NSWindowController {
    init() {
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 620, height: 650),
                              styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
        window.title = "LoonInspect on this Mac"
        window.contentMinSize = NSSize(width: 500, height: 420)
        window.isReleasedWhenClosed = false
        window.setFrameAutosaveName("LoonInspectMacGuide")
        window.center()
        super.init(window: window)

        let scroll = NSScrollView()
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.drawsBackground = true
        scroll.backgroundColor = .windowBackgroundColor
        window.contentView = scroll
        let document = GuideDocumentView()
        document.translatesAutoresizingMaskIntoConstraints = false
        scroll.documentView = document
        let stack = NSStackView()
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 18
        stack.translatesAutoresizingMaskIntoConstraints = false
        document.addSubview(stack)

        func text(_ value: String, font: NSFont, color: NSColor = .labelColor) -> NSTextField {
            let field = NSTextField(wrappingLabelWithString: value)
            field.font = font
            field.textColor = color
            field.isSelectable = true
            return field
        }
        let title = text("Your local LoonInspect installation", font: .systemFont(ofSize: 23, weight: .semibold))
        stack.addArrangedSubview(title)
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "Development"
        let build = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "unstamped"
        stack.addArrangedSubview(text("Version \(version) · Build \(build)", font: .systemFont(ofSize: 12), color: .secondaryLabelColor))

        let sections = [
            ("Runs on this Mac", "The app includes its web interface, application services, and PostgreSQL. The interface is available on this Mac only. No Docker or separate database installation is needed."),
            ("Jamf object tracking", "Open Settings → Connections → your Jamf Pro connection → Collections. Tracking is off by default. Full device sweeps can read profile scope, payload type identifiers and standalone scripts from Jamf Pro. Enabling Blueprints also contacts the selected regional Jamf Platform gateway using a separate integration. The app encrypts the Platform secret and the latest readable script source in the local database. Treat displayed source as sensitive."),
            ("Connections and sharing", "Configured connections contact Jamf Pro and delivery destinations. Community sharing is preselected during setup; review that choice and Settings → Data Sharing before collecting production inventory. Configured integrations, sharing, AI, the update check below, and Check for Updates… when you choose it can send data outside this Mac."),
            ("Finding text", "⌘F opens Find in Page. Return or ⌘G finds the next match; Shift-Return or ⇧⌘G finds the previous one. Match case narrows matching, ⌘E uses selected page text, and Escape closes Find. It searches loaded text only. Go to page search focuses a page’s existing filters. Go to AI search appears only where an AI prompt is already available; it focuses that control without sending a question. Typing in Find stays on this Mac."),
            ("Checking for updates", "About once a day, LoonInspect asks LoonSec’s update service (api.next.loonsec.io) whether a newer release exists, and Settings → Support → Updates shows the answer. The request carries five things: the version of its format, this release, that this is the Mac app, how far setup has got (unclaimed, claimed, connected or collecting), and the day number LoonSec gave its last answered check, once there is one. It carries no instance identifier and no inventory. LoonInspect asks only while it is open and this Mac is awake, so it checks on the days you use it; nothing wakes it to check. LoonInspect → Check for Updates Daily turns the check off or on. A change restarts the local server at once, and the window reloads."),
            ("Closing, quitting, and sleep", "Closing the window leaves LoonInspect running. Quit stops its local services. Collection pauses while this Mac sleeps or the app is quit. Use a reachable server deployment for incoming Jamf webhooks and continuous collection."),
            ("Your data and credentials", "The database and logs live in your user’s Application Support folder. Stored connection secrets are encrypted using a key in login Keychain; the inventory database itself is unencrypted. Software running as the same macOS user can access the local instance’s files and keys."),
            ("Installing an update", "In a version whose LoonInspect menu has Check for Updates…, choosing it reads LoonInspect’s signed update feed: a request to github.com, which hands the file over from release-assets.githubusercontent.com, carrying User-Agent: LoonInspect/<version> Sparkle/<version> and Accept-Language, and this Mac’s address as every request does. Only your choice sends it, with Check for Updates Daily off too; nothing in the app asks it on its own. github.com sets cookies of its own, two of them for a year, and gets them back with each later request to it. An update is installed only when LoonSec’s update key verifies it, and goes in when LoonInspect quits: at once with Install and Relaunch, or at the next quit. The next launch says in shell.log whether it is the version asked for. A version without the item is updated by hand: quit LoonInspect and replace the app with the new notarized one from the release’s disk image. Where your organization manages LoonInspect’s updates with a configuration profile, LoonInspect checks for, downloads and installs nothing itself, Check for Updates Daily stays off, and Check for Updates… says to ask your IT team."),
            ("Installing and moving", "Copying the installer to another Apple silicon Mac creates a separate installation; it does not move existing accounts, connections, or data. An update, or going back to an older version from its disk image, replaces only the app: the data, keychain items and settings stay. See the Mac app guide for backup and restore instructions."),
        ]
        for (heading, body) in sections {
            let group = NSStackView(views: [
                text(heading, font: .systemFont(ofSize: 14, weight: .semibold)),
                text(body, font: .systemFont(ofSize: 13), color: .secondaryLabelColor),
            ])
            group.orientation = .vertical
            group.alignment = .leading
            group.spacing = 5
            stack.addArrangedSubview(group)
            group.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true
            group.arrangedSubviews.forEach { $0.widthAnchor.constraint(equalTo: group.widthAnchor).isActive = true }
        }
        let guide = NSButton(title: "Mac App Guide ↗", target: self, action: #selector(openGuide))
        let source = NSButton(title: "Source Repository ↗", target: self, action: #selector(openSource))
        guide.setAccessibilityLabel("Open Mac app guide in browser")
        source.setAccessibilityLabel("Open source repository in browser")
        [guide, source].forEach { $0.bezelStyle = .rounded }
        let links = NSStackView(views: [guide, source])
        links.orientation = .horizontal
        links.spacing = 12
        stack.addArrangedSubview(links)
        NSLayoutConstraint.activate([
            document.widthAnchor.constraint(equalTo: scroll.contentView.widthAnchor),
            stack.leadingAnchor.constraint(equalTo: document.leadingAnchor, constant: 26),
            stack.trailingAnchor.constraint(equalTo: document.trailingAnchor, constant: -26),
            stack.topAnchor.constraint(equalTo: document.topAnchor, constant: 26),
            stack.bottomAnchor.constraint(equalTo: document.bottomAnchor, constant: -26),
            title.widthAnchor.constraint(equalTo: stack.widthAnchor),
        ])
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) is unavailable") }
    func show() {
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }
    @objc private func openGuide() {
        NSWorkspace.shared.open(URL(string: "https://github.com/LoonSecIO/LoonInspect/blob/main/docs/macos-app.md")!)
    }
    @objc private func openSource() {
        NSWorkspace.shared.open(URL(string: "https://github.com/LoonSecIO/LoonInspect")!)
    }
}
