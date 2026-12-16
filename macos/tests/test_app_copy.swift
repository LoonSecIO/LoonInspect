import Foundation

/// Whether the account running LoonInspect can replace this copy of it (#1115), on disposable folders, and what the
/// app then says and tells the backend. Compiled with the shell's ManagedSettings.swift and InAppUpdating.swift and
/// the files those need:
///
///     swiftc macos/shell/Sources/LoonInspect/{Tools,Supervisor,MCPCommand,InAppUpdating,ManagedSettings}.swift \
///         macos/tests/test_app_copy.swift -o app-copy && ./app-copy
@main
struct AppCopyTests {
    static var checks = 0

    static func require(_ condition: @autoclosure () throws -> Bool, _ message: String) throws {
        checks += 1
        if try !condition() { throw NSError(domain: "AppCopyTests", code: 1, userInfo: [NSLocalizedDescriptionKey: message]) }
    }

    static func main() throws {
        let fm = FileManager.default
        let root = fm.temporaryDirectory.appendingPathComponent("looninspect-app-copy-tests-\(UUID())")
        let folder = root.appendingPathComponent("Applications")
        let app = folder.appendingPathComponent("LoonInspect.app")
        try fm.createDirectory(at: app.appendingPathComponent("Contents"), withIntermediateDirectories: true)
        defer {
            for url in [root, folder, app] { try? fm.setAttributes([.posixPermissions: 0o755], ofItemAtPath: url.path) }
            try? fm.removeItem(at: root)
        }
        let me = getuid()
        let noReceipts = [root.appendingPathComponent("no-receipt.plist").path]

        // A copy this account owns and can change, in a folder it can change, with no receipt: the app updates itself.
        try require(AppCopy.administrator(bundle: app, account: me, receipts: noReceipts) == nil,
                    "a copy this account owns and can change updates itself")

        // Another account's copy: the account the copy belongs to is named, as the shell's failure words name it.
        let another = AppCopy.administrator(bundle: app, account: me &+ 1, receipts: noReceipts)
        try require(another == "LoonInspect at \(app.path) belongs to \(AppCopy.name(me)), not to the account running it",
                    "another account's copy is one only an administrator can replace: \(another ?? "nil")")
        try require(AppCopy.name(0) == "root (0)", "the account numbered 0 is named root (0): \(AppCopy.name(0))")

        // A copy this account cannot change.
        try fm.setAttributes([.posixPermissions: 0o555], ofItemAtPath: app.path)
        let locked = AppCopy.administrator(bundle: app, account: me, receipts: noReceipts)
        try require(locked == "LoonInspect at \(app.path) cannot be changed by the account running it",
                    "a copy this account cannot change is one only an administrator can replace: \(locked ?? "nil")")
        try fm.setAttributes([.posixPermissions: 0o755], ofItemAtPath: app.path)

        // A copy in a folder this account cannot change, as /Applications is for a standard account.
        try fm.setAttributes([.posixPermissions: 0o555], ofItemAtPath: folder.path)
        let lockedFolder = AppCopy.administrator(bundle: app, account: me, receipts: noReceipts)
        try require(lockedFolder == "the folder LoonInspect is in, \(folder.path), cannot be changed by the account running it",
                    "a copy in a folder this account cannot change is one only an administrator can replace: \(lockedFolder ?? "nil")")
        try fm.setAttributes([.posixPermissions: 0o755], ofItemAtPath: folder.path)

        // The package for managed Macs installed it: its receipt is enough, whoever owns the copy now.
        let receipt = root.appendingPathComponent("io.loonsec.looninspect.managed.plist")
        try Data("<plist/>".utf8).write(to: receipt)
        let packaged = AppCopy.administrator(bundle: app, account: me, receipts: noReceipts + [receipt.path])
        try require(packaged == "the package for managed Macs installed LoonInspect on this Mac (its receipt \(receipt.path) is there)",
                    "a copy the managed package installed is one only an administrator can replace: \(packaged ?? "nil")")
        try require(AppCopy.receipts == ["/var/db/receipts/io.loonsec.looninspect.managed.plist",
                                         "/var/db/receipts/io.loonsec.looninspect.managed.bom"],
                    "the receipt is the one build-mgmt-pkg.sh's --identifier leaves")

        // A copy that cannot be read counts as one only an administrator can replace.
        let gone = AppCopy.administrator(bundle: root.appendingPathComponent("Missing.app"), account: me, receipts: noReceipts)
        try require(gone?.hasPrefix("LoonInspect at \(root.appendingPathComponent("Missing.app").path) could not be read (") == true,
                    "a copy that cannot be read is one only an administrator can replace: \(gone ?? "nil")")

        // A folder root owns on this Mac's writable data volume: what a copy the managed package installed looks like.
        let library = URL(fileURLWithPath: "/Library/Application Support", isDirectory: true)
        if (try? fm.attributesOfItem(atPath: library.path)[.ownerAccountID] as? NSNumber)?.intValue == 0, me != 0 {
            let rootOwned = AppCopy.administrator(bundle: library, account: me, receipts: noReceipts)
            try require(rootOwned == "LoonInspect at \(library.path) belongs to root (0), not to the account running it",
                        "a root-owned copy is one only an administrator can replace: \(rootOwned ?? "nil")")
        }

        // A copy on a read-only volume is Sparkle's to refuse, as it refuses a disk image's (its sentence on LoonInspect's
        // sheet says to move the app to Applications): the system volume's apps stand in for one.
        let readOnly = URL(fileURLWithPath: "/System/Applications/Calculator.app", isDirectory: true)
        if fm.fileExists(atPath: readOnly.path) {
            try require(AppCopy.administrator(bundle: readOnly, account: me, receipts: noReceipts) == nil,
                        "a copy on a read-only volume is left to Sparkle's own refusal")
        }

        try settings()
        try words()
        print("test_app_copy: \(checks) checks passed")
    }

    /// What one reading of the profile and the copy says, and tells the backend.
    static func settings() throws {
        let why = "LoonInspect at /Applications/LoonInspect.app belongs to root (0), not to the account running it"
        let noProfile: (String) -> ManagedSettings.Read = { _ in .init(value: nil, forced: false) }
        let mdm: (String) -> ManagedSettings.Read = { _ in .init(value: "MDM", forced: true) }

        let own = ManagedSettings.read(noProfile, copy: { nil })
        try require(!own.updatesManaged && own.updatesByAdministrator == nil && own.backendEnvironment.isEmpty,
                    "no profile and a copy this account can replace: the app updates itself")

        let administered = ManagedSettings.read(noProfile, copy: { why })
        try require(administered.updatesManaged, "a copy only an administrator can replace: no check, download or install")
        try require(administered.updatesByAdministrator == why && administered.administrator == why,
                    "what the app says is why only an administrator can replace the copy")
        try require(administered.backendEnvironment.isEmpty,
                    "the backend is told nothing more: Check for Updates Daily still says whether it asks, and installs nothing")
        try require(administered.lines.last == "managed settings: \(why), so an administrator installs its updates, and "
                        + "LoonInspect checks for, downloads and installs nothing itself. ls -ld on the app and on its folder "
                        + "shows their owner and mode (docs/macos-app.md, A copy only an administrator can replace)",
                    "shell.log says why, and the next check: \(administered.lines.last ?? "no line")")

        let both = ManagedSettings.read(mdm, copy: { why })
        try require(both.updatesManaged && both.updatesByAdministrator == nil && both.administrator == why,
                    "a profile that manages updates comes first in what the app says")
        try require(both.backendEnvironment == ["UPDATE_AUTHORITY": "mdm", "UPDATE_CHECK": "false"],
                    "and in what the backend is told: \(both.backendEnvironment)")

        let profileOnly = ManagedSettings.read(mdm)
        try require(profileOnly.updatesManaged && profileOnly.administrator == nil,
                    "a reading with no copy check is the profile's alone, as in the shell's other tests")
    }

    /// The administrator's words in place of the profile's, and the profile's unchanged.
    static func words() throws {
        let why = "LoonInspect at /Applications/LoonInspect.app belongs to root (0), not to the account running it"
        let this = InAppUpdate.Build(version: "9.8.7", build: "90807.1.1")
        let next = InAppUpdate.Build(version: "9.8.8", build: "90808.1.1")

        let sheet = InAppUpdate.administratorSheet(this: this, why: why)
        try require(sheet.title == "An administrator updates LoonInspect" && !sheet.failure, "the sheet's title: \(sheet.title)")
        try require(sheet.message.hasPrefix("LoonInspect at /Applications/LoonInspect.app belongs to root (0), not to the "
                        + "account running it, so LoonInspect does not check for, download or install updates itself"),
                    "the sheet starts with why: \(sheet.message)")
        try require(sheet.message.contains("This is \(this).") && sheet.message.contains("ask whoever manages this Mac"),
                    "the sheet names the version installed and who installs a newer one: \(sheet.message)")
        let lowercase = InAppUpdate.administratorSheet(this: this, why: "the folder LoonInspect is in, /Applications, cannot be changed")
        try require(lowercase.message.hasPrefix("The folder LoonInspect is in"), "a reason opens the sentence: \(lowercase.message)")

        let lines = [InAppUpdate.administratorOffLine(why), InAppUpdate.administratorNowLine(why),
                     InAppUpdate.administratorCapabilityLine(why), InAppUpdate.administratorReason(why),
                     InAppUpdate.droppedLine(.cancelled(next), this: this, why: why),
                     InAppUpdate.droppedLine(.underway(next), this: this, why: why),
                     InAppUpdate.noLongerAdministeredSheet(this: this).message, sheet.message]
        for line in lines {
            try require(!line.contains("configuration profile") && !line.contains("UpdateAuthority"),
                        "the administrator's words name no profile: \(line)")
        }
        try require(InAppUpdate.administratorOffLine(why).contains("the updater was not started"),
                    "the launch says the updater was not started: \(InAppUpdate.administratorOffLine(why))")
        try require(InAppUpdate.droppedLine(.cancelled(next), this: this, why: why).contains("\(next), downloaded and waiting "
                        + "for the quit, was cancelled before it was installed"),
                    "an update waiting for the quit is cancelled: \(InAppUpdate.droppedLine(.cancelled(next), this: this, why: why))")
        try require(InAppUpdate.administratorGoneLine(updaterStarted: false).hasSuffix("from the next launch: the updater was "
                        + "not started at this one"), "a copy this account can replace again updates from the next launch")

        // The profile's words are as they were.
        try require(InAppUpdate.droppedLine(.cancelled(next), this: this)
                        == "in-app update: a configuration profile sets UpdateAuthority to MDM, so \(next), downloaded and "
                        + "waiting for the quit, was cancelled before it was installed; \(this) stays installed",
                    "the profile's line is unchanged")
        try require(InAppUpdate.managedSheet(this: this).title == "Your organization manages updates",
                    "the profile's sheet is unchanged")
    }
}
