import Darwin
import Foundation

/// The inventory CLI neither starts the app nor reads any user's Application Support directory.
private enum Field: String {
    case version, build, running, busy
    case sweep = "device-sweep"
    case catalog = "catalog-refresh"
}

private func usage() -> Never {
    fputs("Usage: looninspectctl --version | --busy | --ea version|build|running|busy|device-sweep|catalog-refresh\n", stderr)
    exit(64)
}

private struct Instance: Hashable {
    let pid: pid_t
    let started: time_t
    let uid: uid_t
}

// Includes headless instances and other login sessions. A missing socket is never evidence of a quit.
private func instances() -> Set<Instance>? {
    var mib = [CTL_KERN, KERN_PROC, KERN_PROC_ALL, 0]
    var bytes = 0
    guard sysctl(&mib, 4, nil, &bytes, nil, 0) == 0, bytes > 0 else { return nil }
    let stride = MemoryLayout<kinfo_proc>.stride
    var buffer = [kinfo_proc](repeating: kinfo_proc(), count: bytes / stride + 64)
    bytes = buffer.count * stride
    let result = buffer.withUnsafeMutableBytes { sysctl(&mib, 4, $0.baseAddress, &bytes, nil, 0) }
    guard result == 0, bytes > 0, bytes % stride == 0 else { return nil }
    var found = Set<Instance>()
    for var record in buffer.prefix(bytes / stride) {
        let isApp = withUnsafeBytes(of: &record.kp_proc.p_comm) {
            $0.prefix(while: { $0 != 0 }).elementsEqual("LoonInspect".utf8)
        }
        guard isApp else { continue }
        found.insert(Instance(pid: record.kp_proc.p_pid, started: record.kp_proc.p_un.__p_starttime.tv_sec,
                              uid: record.kp_eproc.e_ucred.cr_uid))
    }
    return found
}

private enum Reading {
    case state(CollectionState), denied
}

private func query(_ process: Instance) -> Reading {
    let fd = socket(AF_UNIX, SOCK_STREAM, 0)
    guard fd >= 0 else { return .state(.unknown) }
    defer { close(fd) }
    guard InventorySocket.address(process.pid, { connect(fd, $0, $1) }) == 0 else {
        return errno == EACCES || errno == EPERM ? .denied : .state(.unknown)
    }
    var peer: pid_t = 0
    var size = socklen_t(MemoryLayout.size(ofValue: peer))
    var uid: uid_t = 0
    var gid: gid_t = 0
    var byte: UInt8 = 0
    guard getsockopt(fd, SOL_LOCAL, LOCAL_PEERPID, &peer, &size) == 0, peer == process.pid,
          getpeereid(fd, &uid, &gid) == 0, uid == process.uid,
          read(fd, &byte, 1) == 1, let reply = CollectionState(rawValue: byte) else { return .state(.unknown) }
    return .state(reply)
}

private let arguments = Array(CommandLine.arguments.dropFirst())
private let ea = arguments.first == "--ea"
private let field: Field
if arguments == ["--busy"] { field = .busy }
else if arguments == ["--version"] { field = .version }
else if ea, arguments.count == 2, let key = Field(rawValue: arguments[1]) { field = key }
else { usage() }

private func finish(_ value: String, code: Int32 = 0) -> Never {
    // All values are fixed tokens or numeric bundle versions. A valid EA result is inventory,
    // even when the result is unknown. Keep the status exit codes for the native interface.
    print(ea ? "<result>\(value)</result>" : value)
    exit(ea ? 0 : code)
}

if field == .version || field == .build {
    guard let binary = Bundle.main.executableURL?.resolvingSymlinksInPath() else { finish("unknown", code: 3) }
    let app = binary.deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    func version(_ key: String) -> String {
        guard let text = Bundle(url: app)?.object(forInfoDictionaryKey: key) as? String,
              text.range(of: #"^[0-9]+(\.[0-9]+)*$"#, options: .regularExpression) != nil else {
            finish("unknown", code: 3)
        }
        return text
    }
    let release = version("CFBundleShortVersionString")
    let build = version("CFBundleVersion")
    finish(ea ? (field == .version ? release : build) : "\(release) (\(build))")
}

private let unknown = "unknown"
guard let initial = instances() else { finish(unknown, code: errno == EPERM || errno == EACCES ? 77 : 3) }
if field == .running { finish(initial.isEmpty ? "false" : "true") }
if initial.isEmpty { finish(field == .busy ? "stopped" : "false", code: 2) }

// One wall-clock budget across all sessions, including an unresponsive peer or a full accept queue.
private let group = DispatchGroup()
private let queue = DispatchQueue(label: "io.loonsec.looninspectctl.answers")
private var answers: [Reading] = []
private let deadline = DispatchTime.now() + .seconds(2)
for process in initial {
    DispatchQueue.global().async(group: group) {
        let reply = query(process)
        queue.sync { answers.append(reply) }
    }
}
_ = group.wait(timeout: deadline)
private let readings = queue.sync { answers }
private let mask: UInt8 = field == .sweep ? 1 : field == .catalog ? 2 : 3
private var missing = readings.count != initial.count
private var denied = false
for reading in readings {
    switch reading {
    case .denied: denied = true
    case .state(.unknown): missing = true
    case .state(let state):
        if state.rawValue & mask != 0 { finish(field == .busy ? "busy" : "true", code: 1) }
    }
}
if denied { finish(unknown, code: 77) }
if missing || instances() != initial { finish(unknown, code: 3) }
finish(field == .busy ? "idle" : "false")
