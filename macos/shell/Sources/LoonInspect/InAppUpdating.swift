import Foundation

/// What the shell asks of its updater (#1074). `AppDelegate` holds this and never imports Sparkle,
/// so `macos/tests/window` compiles the real delegate with a fake behind it; the Sparkle-backed
/// one is `SparkleUpdater`, the only file in the shell that imports the framework.
@MainActor
protocol InAppUpdating: AnyObject {
    /// Called once, when the app has launched and before its services start. In this version it
    /// starts nothing: it says in `shell.log` that in-app update is off, and why.
    func start()
}

/// Whether this build updates itself. The answer is in two keys of the bundle's own Info.plist,
/// which the signature seals: `SUFeedURL`, where the update feed is, and `SUPublicEDKey`, the key
/// an update must be signed with. Nothing stamps either yet, and this version has no menu item to
/// ask from, so every build is off; what differs is the reason `shell.log` gives.
enum InAppUpdate {
    static let feedKey = "SUFeedURL"
    static let publicKeyKey = "SUPublicEDKey"

    /// The line `shell.log` gets each time the app is opened: that in-app update is off, why, and
    /// which Sparkle the bundle carries without running it.
    static func offLine(_ info: [String: Any], sparkle: String?) -> String {
        "in-app update: off. \(whyOff(info)) Sparkle \(sparkle ?? "(version not readable)") is in the bundle and is not running."
    }

    /// The sentences after "in-app update: off." for a bundle with this Info.plist.
    static func whyOff(_ info: [String: Any]) -> String {
        func carries(_ key: String) -> Bool {
            !((info[key] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ?? true)
        }
        let byHand = "Take an update by hand from the release's disk image (Help › Using LoonInspect on This Mac)."
        switch (carries(feedKey), carries(publicKeyKey)) {
        case (false, false):
            return "This build carries no update feed address (\(feedKey)) and no update signing key (\(publicKeyKey)), "
                + "so the updater was not started and the menu has no item for it. " + byHand
        case (true, true):
            return "This build carries an update feed address (\(feedKey)) and an update signing key (\(publicKeyKey)), "
                + "and this version of LoonInspect has no way to ask the feed, so the updater was not started. " + byHand
        case (let feed, _):
            let (present, missing) = feed ? (feedKey, publicKeyKey) : (publicKeyKey, feedKey)
            return "This build's Info.plist carries \(present) and not \(missing), and the updater needs both, "
                + "so it was not started. That is a fault in how this app was built, not a setting on this Mac: "
                + "report it with LoonInspect › About LoonInspect's version and build. " + byHand
        }
    }
}
