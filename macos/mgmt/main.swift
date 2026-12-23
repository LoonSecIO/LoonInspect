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
/// How long a reservation is taken at its word, counted again after each sleep: an installation sleeps with the Mac.
/// Installer needs seconds between the package's two scripts, so one this old was left by an installation that
/// ended between them. The app holds the same number (its main.swift).
let strandedAfter: TimeInterval = 30 * 60

/// A payload as inspect() found it: its path, and the file that path named when it was checked.
struct Checked {
    let path: String
    let device: dev_t
    let inode: ino_t
}

func exists(_ path: String) throws -> Bool {
    var s = stat()
    if lstat(path, &s) == 0 { return true }
    if errno == ENOENT { return false }
    throw Failure("Cannot inspect \(path). Check filesystem permissions and retry.", 77)
}

@discardableResult
func protected(_ path: String, directory: Bool) throws -> stat {
    var s = stat()
    guard lstat(path, &s) == 0, s.st_uid == owner, s.st_mode & 0o022 == 0,
          s.st_mode & S_IFMT == (directory ? S_IFDIR : S_IFREG) else {
        throw Failure("Missing or unmanaged path \(path). Check ownership and reinstall the verified PKG. Do not change ownership of a personal copy.")
    }
    return s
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
func inspect(_ expected: String?, partial: Bool = false) throws -> [Checked] {
    try protected(volume + "/Library", directory: true)
    for dir in [library, bin] where try exists(dir) { try protected(dir, directory: true) }
    var found = [Checked]()
    for (path, id) in [(app, "io.loonsec.looninspect"), (ctl, "io.loonsec.looninspect.ctl"), (mgmt, "io.loonsec.looninspect.mgmt")] {
        if try !exists(path) {
            if expected != nil && !partial { throw Failure("Missing \(path). Check the installer log and repair the package.") }
            continue
        }
        guard let expected else { throw Failure("Unmanaged copy at \(path). Quit and move it aside before installing. User data can stay in place.") }
        let checked = try protected(path, directory: path == app)
        try signature(path, id)
        if path == app {
            let version = Bundle(url: URL(fileURLWithPath: app))?.infoDictionary?["CFBundleVersion"] as? String
            guard version == expected else {
                throw Failure("App build differs from the package. Check the receipt and any pending self-update before retrying.")
            }
        }
        found.append(Checked(path: path, device: checked.st_dev, inode: checked.st_ino))
    }
    return found
}

func stopped() throws {
    if try running() { throw Failure("LoonInspect or a bundled service is running. Save work and quit in every session, then retry.", 75) }
}

func running() throws -> Bool {
    // Full executable paths also catch orphaned Python, PostgreSQL and update processes.
    guard let output = try? run("/bin/ps", ["-axww", "-o", "comm="]) else {
        throw Failure("Cannot check all sessions. Check process visibility and retry.", 75)
    }
    let paths = String(decoding: output, as: UTF8.self).split(separator: "\n")
    guard !paths.isEmpty else { throw Failure("Cannot check sessions. Check process visibility and retry.", 75) }
    for path in paths where path == "LoonInspect" || path.hasSuffix("/LoonInspect") || path.contains("/LoonInspect.app/Contents/") {
        return true
    }
    return false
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

/// The reservation an installation left behind: made by the management owner, and older than any installation.
/// One dated in the future stays, since this Mac's clock then says nothing about its age.
func stranded() -> stat? {
    var s = stat()
    guard lstat(gate, &s) == 0, s.st_uid == owner, s.st_mode & S_IFMT == S_IFDIR, s.st_mode & 0o022 == 0, let woke = lastWake(),
          Date().timeIntervalSince1970 - max(TimeInterval(s.st_mtimespec.tv_sec), woke) >= strandedAfter else { return nil }
    return s
}

/// Releases a stranded reservation once nothing of LoonInspect runs in any session.
func releaseStranded() throws {
    guard let left = stranded() else { return }
    try stopped()
    guard let now = stranded(), now.st_dev == left.st_dev, now.st_ino == left.st_ino else { return }
    try end()
    fputs("looninspect-mgmt: Released the maintenance reservation of an installation that did not finish. Check /var/log/install.log for that one.\n", stderr)
}

/// The installed payload, by its receipt; or this package's own, whole and signed, under an earlier receipt or
/// none. Installer writes the receipt after the last script, so that is what an installation leaves when it stops
/// before then, and installing this package again is what repairs it. Another build is still refused.
func inspectReplaceable(_ receipt: String?) throws {
    do { _ = try inspect(receipt) } catch {
        guard let left = try? inspect(packageBuild, partial: true), !left.isEmpty else { throw error }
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
    try inspectReplaceable(previous)
    if let previous, previous.compare(packageBuild, options: .numeric) == .orderedDescending {
        throw Failure("The installed build is newer. Select a newer LoonInspect PKG.")
    }
    try stopped()
}

func releasingGate(_ action: () throws -> Void) throws {
    do { try action() } catch { try end(); throw error }
    try end()
}

/// The app's CFBundleVersion, read through its open folder rather than by its name.
func bundleBuild(_ folder: Int32) -> String? {
    let contents = openat(folder, "Contents", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC)
    guard contents >= 0 else { return nil }
    defer { close(contents) }
    let file = openat(contents, "Info.plist", O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC)
    guard file >= 0 else { return nil }
    let handle = FileHandle(fileDescriptor: file, closeOnDealloc: true)
    var s = stat()
    guard fstat(file, &s) == 0, s.st_mode & S_IFMT == S_IFREG, let data = try? handle.readToEnd(),
          let info = try? PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any]
    else { return nil }
    return info["CFBundleVersion"] as? String
}

/// Removes everything inside an open folder of the app. Each entry is looked up relative to that folder,
/// a link is removed as a link, and an entry that changes, or a folder on another volume, stops the removal.
/// `path` names the folder in messages only; nothing is looked up by it.
func empty(_ folder: Int32, at path: String, device: dev_t) throws {
    func halt(at entry: String, _ next: String = "Check permissions and retry uninstall.") -> Failure {
        Failure("Removal stopped at \(entry). Nothing outside \(app) was removed. \(next) User data was retained.", 74)
    }
    var names = [String]()
    do {
        let listed = dup(folder)
        guard listed >= 0 else { throw halt(at: path) }
        guard let listing = fdopendir(listed) else { close(listed); throw halt(at: path) }
        defer { closedir(listing) }
        while let entry = readdir(listing) {
            var raw = entry.pointee.d_name
            let name = withUnsafeBytes(of: &raw) { String(decoding: $0.prefix(Int(entry.pointee.d_namlen)), as: UTF8.self) }
            if name != "." && name != ".." { names.append(name) }
        }
    }
    for name in names {
        let entry = path + "/" + name
        var found = stat()
        guard fstatat(folder, name, &found, AT_SYMLINK_NOFOLLOW) == 0 else { throw halt(at: entry) }
        guard found.st_mode & S_IFMT == S_IFDIR else {
            guard unlinkat(folder, name, 0) == 0 else { throw halt(at: entry) }
            continue
        }
        guard found.st_dev == device else {
            throw halt(at: entry, "It is a folder on another volume: unmount that volume, then retry uninstall.")
        }
        let child = openat(folder, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC)
        var opened = stat()
        guard child >= 0, fstat(child, &opened) == 0, opened.st_dev == found.st_dev, opened.st_ino == found.st_ino else {
            if child >= 0 { close(child) }
            throw halt(at: entry, "It changed while it was being removed: check what is there now, then retry uninstall.")
        }
        defer { close(child) }
        try empty(child, at: entry, device: device)
        guard unlinkat(folder, name, AT_REMOVEDIR) == 0 else { throw halt(at: entry) }
    }
}

/// Removes the app through the folder inspect() checked. Its name is looked up once, every entry below it
/// is removed relative to its own folder, and whatever takes the name meanwhile is left alone.
func removeApp(_ checked: Checked, build: String) throws {
    let stoppedAt = Failure("Removal stopped at \(app). Check permissions and retry uninstall. User data was retained.", 74)
    let changed = Failure("\(app) changed after it was checked, so nothing was removed. Check what is at that path now against the package receipt, then retry uninstall.")
    let parent = open((app as NSString).deletingLastPathComponent, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC)
    guard parent >= 0 else { throw stoppedAt }
    defer { close(parent) }
    let name = (app as NSString).lastPathComponent
    let folder = openat(parent, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC)
    guard folder >= 0 else {
        let reason = errno
        throw [ENOENT, ENOTDIR, ELOOP].contains(reason) ? changed : stoppedAt
    }
    defer { close(folder) }
    var opened = stat()
    guard fstat(folder, &opened) == 0 else { throw stoppedAt }
    guard opened.st_dev == checked.device, opened.st_ino == checked.inode, opened.st_uid == owner,
          opened.st_mode & 0o022 == 0, bundleBuild(folder) == build else { throw changed }
    try empty(folder, at: app, device: opened.st_dev)
    var now = stat()
    guard fstatat(parent, name, &now, AT_SYMLINK_NOFOLLOW) == 0, now.st_dev == opened.st_dev, now.st_ino == opened.st_ino else {
        throw Failure("\(app) was moved while it was being removed. Its files are removed and nothing else was; its empty folder stays where it was moved. Check what is at \(app) now before retrying uninstall.", 74)
    }
    guard unlinkat(parent, name, AT_REMOVEDIR) == 0 else { throw stoppedAt }
}

func uninstall(preview: Bool) throws {
    let version = try receipt()
    let paths = try inspect(version, partial: true)
    guard let build = version else { print("absent"); return }
    try stopped()
    if preview {
        for payload in paths { print("Would remove \(payload.path)") }
        print("Would forget \(package). All user data stays in place.")
        return
    }
    // Keep the helper until last so a failed operation can be retried.
    for payload in paths where payload.path != mgmt {
        if payload.path == app { try removeApp(payload, build: build); continue }
        // inspect() checked that the helpers' folders belong to the management owner and nobody else can write to them.
        guard unlink(payload.path) == 0 else {
            throw Failure("Removal stopped at \(payload.path). Check permissions and retry uninstall. User data was retained.", 74)
        }
    }
    _ = try run("/usr/sbin/pkgutil", ["--forget", package])
    if paths.contains(where: { $0.path == mgmt }) && unlink(mgmt) != 0 {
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
        if args[0] != "preflight" && !args.contains("--dry-run") { try releaseStranded() }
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
        try releaseStranded()
        try begin()
        do { try preflight() } catch { try end(); throw error }
    case ["finish"]:
        guard try exists(gate) else {
            throw Failure("This installation's maintenance reservation is gone. Another installation, removal or prepare-update may have released it. Check the installer log, quit LoonInspect in every session, then install this package again.")
        }
        try protected(gate, directory: true)
        try releasingGate {
            _ = try inspect(packageBuild)
            // LoonInspect opens past a reservation only once it is this old. Under a younger one, a process of its
            // name is a launch that was refused, still showing why.
            if stranded() != nil, try running() {
                throw Failure("The files are installed, but LoonInspect was opened while they were being replaced. Quit it in every session, then install this package again.", 75)
            }
        }
    #endif
    default: throw Failure(usage, 64)
    }
}

do { try main(Array(CommandLine.arguments.dropFirst())) }
catch let error as Failure { fputs("looninspect-mgmt: \(error.message)\n", stderr); exit(error.code) }
catch { fputs("looninspect-mgmt: Check the package and installer log before retrying.\n", stderr); exit(74) }
