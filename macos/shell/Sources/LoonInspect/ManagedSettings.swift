import Foundation

/// Settings an organization sets for this app with a configuration profile from its MDM, such as Jamf Pro (#1115), and
/// the one place in the shell that reads them. A profile puts its keys in the app's own preferences domain,
/// `io.loonsec.looninspect`, as forced values, and only a forced value counts: the same key written there with
/// `defaults write`, by a person or a script, manages nothing, and `shell.log` says it was ignored. A managed setting
/// wins over the app's menu items, its preferences and its environment. What the backend needs of one reaches it
/// through the environment the shell starts it with, as Check for Updates Daily reaches it as UPDATE_CHECK
/// (`Supervisor.updateCheck`). Each key is one entry of `keys`, so a later managed key is one more entry there.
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

        /// A profile sets UpdateAuthority to MDM: no check, download or install from the app.
        var updatesManaged: Bool { values[ManagedSettings.updateAuthority] == "MDM" }

        /// What these settings tell the backend: merged over everything else its environment holds.
        var backendEnvironment: [String: String] {
            var env: [String: String] = [:]
            for key in ManagedSettings.keys {
                if let value = values[key.name], let told = key.backend[value] { env.merge(told) { $1 } }
            }
            return env
        }
    }

    /// Reads every key through `preferences`: the system's (`SystemManagedPreferences.read`) in the app, a fake in the
    /// shell's tests.
    static func read(_ preferences: (String) -> Read) -> Settings {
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
