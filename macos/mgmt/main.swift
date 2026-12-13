import Darwin
import Foundation

// Management has no user-data paths, shell expansion, caller-supplied destination or force mode.
// The package build compiles the signing team and receipt version into this executable.
struct Failure: Error {
    let message: String
    let code: Int32
    init(_ message: String, _ code: Int32 = 65) { self.message = message; self.code = code }
}

let app = volume + "/Applications/LoonInspect.app"
let library = volume + "/Library/LoonInspect"
let bin = library + "/bin"
let ctl = bin + "/looninspectctl"
let mgmt = bin + "/looninspect-mgmt"
let gate = volume + "/private/var/run/io.loonsec.looninspect.maintenance"
let package = "io.loonsec.looninspect.managed"
let fm = FileManager.default

func exists(_ path: String) throws -> Bool {
    var s = stat()
    if lstat(path, &s) == 0 { return true }
    if errno == ENOENT { return false }
    throw Failure("Cannot inspect \(path). Check filesystem permissions and retry.", 77)
}

func protected(_ path: String, directory: Bool) throws {
    var s = stat()
    guard lstat(path, &s) == 0, s.st_uid == owner, s.st_mode & 0o022 == 0,
          s.st_mode & S_IFMT == (directory ? S_IFDIR : S_IFREG) else {
        throw Failure("Missing or unmanaged path \(path). Check ownership and reinstall the verified PKG. Do not change ownership of a personal copy.")
    }
}

func signature(_ path: String, _ identifier: String) throws {
    let requirement = "=anchor apple generic and identifier \"\(identifier)\" and certificate leaf[subject.OU] = \"\(signingTeam)\" and certificate leaf[field.1.2.840.113635.100.6.1.13] exists"
    _ = try run("/usr/bin/codesign", ["--verify", "--strict", "--deep", "-R", requirement, path])
}

func receipt() throws -> String? {
    let data = try run("/usr/sbin/pkgutil", ["--pkgs"])
    guard String(decoding: data, as: UTF8.self).split(separator: "\n").contains(Substring(package)) else { return nil }
    let info = try run("/usr/sbin/pkgutil", ["--pkg-info-plist", package])
    guard let plist = try? PropertyListSerialization.propertyList(from: info, format: nil) as? [String: Any],
          let version = plist["pkg-version"] as? String, !version.isEmpty else {
        throw Failure("Cannot read the LoonInspect receipt. Check pkgutil --pkg-info \(package).")
    }
    return version
}

// A receipt alone never authorizes removing a replacement app. Only exact signed payloads qualify.
func inspect(_ expected: String?, partial: Bool = false) throws -> [String] {
    try protected(volume + "/Library", directory: true)
    for dir in [library, bin] where try exists(dir) { try protected(dir, directory: true) }
    var found = [String]()
    for (path, id) in [(app, "io.loonsec.looninspect"), (ctl, "io.loonsec.looninspect.ctl"), (mgmt, "io.loonsec.looninspect.mgmt")] {
        if try !exists(path) {
            if expected != nil && !partial { throw Failure("Missing \(path). Check the installer log and repair the package.") }
            continue
        }
        guard let expected else { throw Failure("Unmanaged copy at \(path). Quit and move it aside before installing. User data can stay in place.") }
        try protected(path, directory: path == app)
        try signature(path, id)
        if path == app {
            let version = Bundle(url: URL(fileURLWithPath: app))?.infoDictionary?["CFBundleVersion"] as? String
            guard version == expected else {
                throw Failure("App build differs from the package. Check the receipt and any pending self-update before retrying.")
            }
        }
        found.append(path)
    }
    return found
}

func stopped() throws {
    // Full executable paths also catch orphaned Python, PostgreSQL and update processes.
    guard let output = try? run("/bin/ps", ["-axww", "-o", "comm="]) else {
        throw Failure("Cannot check all sessions. Check process visibility and retry.", 75)
    }
    let paths = String(decoding: output, as: UTF8.self).split(separator: "\n")
    guard !paths.isEmpty else { throw Failure("Cannot check sessions. Check process visibility and retry.", 75) }
    for path in paths where path == "LoonInspect" || path.hasSuffix("/LoonInspect") || path.contains("/LoonInspect.app/Contents/") {
        throw Failure("LoonInspect or a bundled service is running. Save work and quit in every session, then retry.", 75)
    }
}

func begin() throws {
    guard mkdir(gate, 0o755) == 0 else {
        throw Failure("Cannot reserve maintenance. Check for another installer or an interrupted install before retrying.", 75)
    }
}

func end() throws {
    guard rmdir(gate) == 0 else {
        throw Failure("Maintenance did not clear. Check the installer log and restart the Mac before retrying.", 74)
    }
}

func checkPlatform() throws {
    guard [26, 27].contains(systemMajor) else {
        throw Failure("Unsupported macOS release. Scope this package to Apple silicon Macs on macOS 26 or 27.", 69)
    }
}

func preflight() throws {
    try checkPlatform()
    let previous = try receipt()
    _ = try inspect(previous)
    if let previous, previous.compare(packageBuild, options: .numeric) == .orderedDescending {
        throw Failure("The installed build is newer. Select a newer LoonInspect PKG.")
    }
    try stopped()
}

func releasingGate(_ action: () throws -> Void) throws {
    do { try action() } catch { try end(); throw error }
    try end()
}

func uninstall(preview: Bool) throws {
    let version = try receipt()
    let paths = try inspect(version, partial: true)
    guard version != nil else { print("absent"); return }
    try stopped()
    if preview {
        for path in paths { print("Would remove \(path)") }
        print("Would forget \(package). All user data stays in place.")
        return
    }
    // Keep the helper until last so a failed operation can be retried.
    for path in paths where path != mgmt {
        do { try fm.removeItem(atPath: path) }
        catch { throw Failure("Removal stopped at \(path). Check permissions and retry uninstall. User data was retained.", 74) }
    }
    _ = try run("/usr/sbin/pkgutil", ["--forget", package])
    if paths.contains(mgmt) && unlink(mgmt) != 0 {
        throw Failure("Receipt removed but the management tool remains. Check permissions on the managed bin directory before reinstalling.", 74)
    }
    for dir in [bin, library] { _ = rmdir(dir) } // Never remove unrelated children.
    print("removed")
}

let usage = "Usage: looninspect-mgmt status | verify | preflight | prepare-update | uninstall [--dry-run]"
func main(_ args: [String]) throws {
    if args == ["--help"] { print(usage); return }
    switch args {
    case ["status"], ["verify"]:
        let version = try receipt()
        _ = try inspect(version)
        guard let version else { print("absent"); exit(3) }
        guard version == packageBuild else { throw Failure("Management tool and receipt differ. Run the installed tool or repair the package.") }
        print("installed \(version)")
    case ["preflight"], ["prepare-update"], ["uninstall"], ["uninstall", "--dry-run"]:
        guard geteuid() == owner else { throw Failure("This action requires IT deployment privileges. Run through the managed policy.", 77) }
        if args == ["uninstall"] {
            try begin()
            try releasingGate { try uninstall(preview: false) }
            return
        }
        guard try !exists(gate) else { throw Failure("Maintenance already in progress. Retry after the installer finishes.", 75) }
        if args[0] == "uninstall" { try uninstall(preview: true); return }
        try preflight()
        print("ready")
    #if PACKAGE_SCRIPT
    case ["begin"]:
        try begin()
        do { try preflight() } catch { try end(); throw error }
    case ["finish"]:
        try protected(gate, directory: true)
        try releasingGate { _ = try inspect(packageBuild) }
    #endif
    default: throw Failure(usage, 64)
    }
}

do { try main(Array(CommandLine.arguments.dropFirst())) }
catch let error as Failure { fputs("looninspect-mgmt: \(error.message)\n", stderr); exit(error.code) }
catch { fputs("looninspect-mgmt: Check the package and installer log before retrying.\n", stderr); exit(74) }
