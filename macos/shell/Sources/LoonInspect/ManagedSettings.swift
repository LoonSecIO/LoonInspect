import Foundation

/// Settings an organization sets for this app with a configuration profile from its MDM, such as Jamf Pro (#1115), and
/// the one place in the shell that reads them. A profile puts its keys in the app's own preferences domain,
/// `io.loonsec.looninspect`, as forced values, and only a forced value counts: the same key written there with
/// `defaults write`, by a person or a script, manages nothing, and `shell.log` says it was ignored. A managed setting
/// wins over the app's menu items, its preferences and its environment. What the backend needs of one reaches it
/// through the environment the shell starts it with, as Check for Updates Daily reaches it as UPDATE_CHECK
/// (`Supervisor.updateCheck`). Each key is one entry of `keys`, so a later managed key is one more entry there. A
/// reading also says whether only an administrator can replace this copy of the app (`AppCopy`), which takes updates
/// out of the app's hands as a profile's MDM does.
enum ManagedSettings {
    /// The domain a profile's payload names (its PayloadType), and the app's bundle identifier.
    static let domain = "io.loonsec.looninspect"

    /// One managed key: its name in the profile, the values it takes (matched whatever their case and the spaces
    /// around them), the one a forced value it does not know is read as, and what each value tells the backend.
    struct Key {
        let name: String
        let values: [String]
        let unknown: String
        let backend: [String: [String: String]]
    }

    /// Who updates the app on this Mac: the app itself (`App`, the same as no profile: a person's Check for Updates…
    /// reads the signed feed), or the organization (`MDM`: the app checks for, downloads and installs nothing, and the
    /// backend asks nothing). Any other forced value is read as MDM, since a profile that names the key at all is the
    /// organization taking updates over, and shell.log names the value to correct.
    static let updateAuthority = "UpdateAuthority"

    static let keys = [
        Key(name: updateAuthority, values: ["App", "MDM"], unknown: "MDM",
            backend: ["MDM": ["UPDATE_AUTHORITY": "mdm", "UPDATE_CHECK": "false"]]),
    ]

    /// How a key reads in the domain: its value from wherever it comes, and whether a configuration profile forces it.
    struct Read {
        let value: Any?
        let forced: Bool
    }

    /// What one reading found.
    struct Settings: Equatable {
        /// Each key a profile forces, as the value it is read as.
        var values: [String: String] = [:]
        /// One line for `shell.log` for each key: forced and to what, ignored and why, or set by no profile.
        var lines: [String] = []
        /// Why only an administrator can replace this copy of the app, as an update replaces it (`AppCopy`), or nil
        /// when the account running it can.
        var administrator: String? = nil

        /// No check, download or install from the app: a profile sets UpdateAuthority to MDM, or only an administrator
        /// can replace this copy, and that administrator installs its updates.
        var updatesManaged: Bool { values[ManagedSettings.updateAuthority] == "MDM" || administrator != nil }

        /// What the app says about who updates it, when only an administrator can replace this copy and no profile
        /// manages updates: why. Nil while a profile manages updates, whose words come first.
        var updatesByAdministrator: String? { values[ManagedSettings.updateAuthority] == "MDM" ? nil : administrator }

        /// What these settings tell the backend: merged over everything else its environment holds.
        var backendEnvironment: [String: String] {
            var env: [String: String] = [:]
            for key in ManagedSettings.keys {
                if let value = values[key.name], let told = key.backend[value] { env.merge(told) { $1 } }
            }
            return env
        }
    }

    /// The reading the app acts on, at launch and at each question after it: the profile's keys as CFPreferences has
    /// them, and this copy of the app as the file system has it.
    static func system() -> Settings { read(SystemManagedPreferences.read, copy: { AppCopy.administrator() }) }

    /// Reads every key through `preferences`, and through `copy` why only an administrator can replace this copy: the
    /// system's (`system()`) in the app, fakes in the shell's tests.
    static func read(_ preferences: (String) -> Read, copy: () -> String? = { nil }) -> Settings {
        var settings = Settings()
        for key in keys {
            let found = preferences(key.name)
            let named = "\(key.name) (\(domain))"
            guard found.forced else {
                settings.lines.append(found.value == nil
                    ? "managed settings: no configuration profile sets \(named)"
                    : "managed settings: \(named) is \(shown(found.value)) in this app's preferences, and no configuration "
                        + "profile sets it, so it is ignored: a value written there with defaults write manages nothing "
                        + "(docs/troubleshooting.md §51)")
                continue
            }
            let given = (found.value as? String)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            if let known = key.values.first(where: { $0.caseInsensitiveCompare(given) == .orderedSame }) {
                settings.values[key.name] = known
                settings.lines.append("managed settings: a configuration profile sets \(named) to \(known)")
            } else {
                settings.values[key.name] = key.unknown
                settings.lines.append("managed settings: a configuration profile sets \(named) to \(shown(found.value)), "
                    + "which is not \(key.values.joined(separator: " or ")), so it is read as \(key.unknown). Correct the "
                    + "value in the profile (docs/troubleshooting.md §51)")
            }
        }
        if let why = copy() {
            settings.administrator = why
            settings.lines.append("managed settings: \(why), so an administrator installs its updates, and LoonInspect "
                + "checks for, downloads and installs nothing itself. ls -ld on the app and on its folder shows their owner "
                + "and mode (docs/macos-app.md, A copy only an administrator can replace)")
        }
        return settings
    }

    /// A value as a line can show it: text in quotes, cut short, with any character that does not print as `?`.
    private static func shown(_ value: Any?) -> String {
        func printable(_ text: String) -> String {
            String(String.UnicodeScalarView(text.unicodeScalars.prefix(80).map {
                CharacterSet.controlCharacters.contains($0) ? "?" : $0
            }))
        }
        guard let value else { return "nothing" }
        if let text = value as? String { return "'\(printable(text))'" }
        return "a value that is not text (\(printable(String(describing: value))))"
    }
}

/// Whether the account running LoonInspect can replace this copy of it, as an in-app update replaces it (#1115). A
/// copy it cannot replace was put there by an administrator, from the release's disk image or through the organization's
/// device management, and is updated the same way: LoonInspect does not start its updater for it, and never asks for
/// an administrator's approval to replace itself. Read at launch, and again at each Check for Updates…, before an update
/// is downloaded, at Ready to Install and at the quit.
enum AppCopy {
    /// The receipt the package for managed Macs leaves (`macos/scripts/build-mgmt-pkg.sh`, `--identifier`).
    static let receipts = ["/var/db/receipts/io.loonsec.looninspect.managed.plist",
                           "/var/db/receipts/io.loonsec.looninspect.managed.bom"]

    /// Why only an administrator can replace the copy at `bundle`, or nil when `account` can: the copy belongs to
    /// another account, the account cannot change it or the folder it is in, or the package for managed Macs installed
    /// it. A copy that cannot be read counts as one only an administrator can replace. A copy on a read-only volume,
    /// such as the release's disk image, or the read-only place macOS runs a downloaded app from until it is moved, is
    /// nil here: Sparkle refuses to update either one, and its sentence on LoonInspect's sheet says to move the app to
    /// Applications.
    static func administrator(bundle: URL = Bundle.main.bundleURL, account: uid_t = getuid(),
                              receipts: [String] = receipts) -> String? {
        let path = bundle.path, folder = bundle.deletingLastPathComponent().path
        var info = stat()
        guard stat(path, &info) == 0 else {
            return "LoonInspect at \(path) could not be read (\(String(cString: strerror(errno))))"
        }
        var volume = statfs()
        if statfs(path, &volume) == 0, volume.f_flags & UInt32(MNT_RDONLY) != 0 { return nil }
        if info.st_uid != account {
            return "LoonInspect at \(path) belongs to \(name(info.st_uid)), not to the account running it"
        }
        if access(path, W_OK) != 0 { return "LoonInspect at \(path) cannot be changed by the account running it" }
        if access(folder, W_OK) != 0 {
            return "the folder LoonInspect is in, \(folder), cannot be changed by the account running it"
        }
        if let receipt = receipts.first(where: { FileManager.default.fileExists(atPath: $0) }) {
            return "the package for managed Macs installed LoonInspect on this Mac (its receipt \(receipt) is there)"
        }
        return nil
    }

    /// An account as a line names it: its short name with its number, or the number alone.
    static func name(_ uid: uid_t) -> String {
        guard let entry = getpwuid(uid) else { return "the account numbered \(uid)" }
        return "\(String(cString: entry.pointee.pw_name)) (\(uid))"
    }
}

/// The system's answer, through CFPreferences: a profile's values sit above every other source of the domain, and
/// CFPreferences says which are forced. Synchronized first, for a profile installed or removed since the last reading.
enum SystemManagedPreferences {
    static func read(_ key: String) -> ManagedSettings.Read {
        let domain = ManagedSettings.domain as CFString
        CFPreferencesAppSynchronize(domain)
        return ManagedSettings.Read(value: CFPreferencesCopyAppValue(key as CFString, domain),
                                   forced: CFPreferencesAppValueIsForced(key as CFString, domain))
    }
}
