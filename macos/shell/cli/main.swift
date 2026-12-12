import Darwin
import Foundation

/// The inventory CLI neither starts the app nor reads any user's Application Support directory.
private enum Field: String {
    case version, build, running, busy
    case sweep = "device-sweep"
    case catalog = "catalog-refresh"
}

private enum Format: String {
    case ea = "--ea", json = "--json"
}

private let help = """
Usage: looninspectctl <query> [--ea | --json]
       looninspectctl --help | --version

  version          Application release number
  build            Application build number
  running          Is a LoonInspect process running?
  busy             Collection activity: idle (0), busy (1), stopped (2), unknown (3)
  device-sweep     Is a device sweep active, including recent activity?
  catalog-refresh  Is a catalog refresh active?

  --ea             Jamf <result> value, exit 0 on any inventory answer
  --json           Single-key JSON object with the plain query's exit code
  --version        Version of looninspectctl itself

Use one format before or after the query. Access denied exits 77 outside EA mode.
Collection activity alone cannot authorize an update.
"""

private func usage() -> Never {
    fputs(help + "\n", stderr)
    exit(64)
}

private func parse(_ arguments: [String]) -> (Field, Format?) {
    if arguments == ["--help"] { print(help); exit(0) }
    if arguments == ["--version"] { print("looninspectctl 0.1.0"); exit(0) }
    var query: Field?
    var format: Format?
    for arg in arguments {
        if let key = Field(rawValue: arg), query == nil { query = key }
        else if let option = Format(rawValue: arg), format == nil { format = option }
        else { usage() }
    }
    guard let query else { usage() }
    return (query, format)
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

private let (field, format) = parse(Array(CommandLine.arguments.dropFirst()))

private func finish(_ value: String, code: Int32 = 0) -> Never {
    // Only busy uses exit status to distinguish activity. True and false are both valid readings.
    switch format {
    case .ea:
        // The value is a fixed token or a numeric bundle version. Jamf needs a successful script
        // even for an inconclusive reading so it can replace a previously cached answer.
        print("<result>\(value)</result>")
        exit(0)
    case .json:
        let result: Any
        switch field {
        case .busy: result = value
        case .version, .build: result = value == "unknown" ? NSNull() : value as Any
        case .running, .sweep, .catalog: result = Bool(value).map { $0 as Any } ?? NSNull()
        }
        do {
            let data = try JSONSerialization.data(withJSONObject: [field.rawValue: result])
            print(String(decoding: data, as: UTF8.self))
        } catch {
            fputs("Cannot encode the inventory result. Retry without --json.\n", stderr)
            exit(70)
        }
    case nil:
        print(value)
    }
    exit(code)
}

if field == .version || field == .build {
    guard let binary = Bundle.main.executableURL?.resolvingSymlinksInPath() else { finish("unknown", code: 3) }
    let app = binary.deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    let key = field == .version ? "CFBundleShortVersionString" : "CFBundleVersion"
    guard let value = Bundle(url: app)?.object(forInfoDictionaryKey: key) as? String,
          value.range(of: #"^[0-9]+(\.[0-9]+)*\z"#, options: .regularExpression) != nil else {
        finish("unknown", code: 3)
    }
    finish(value)
}

private let unknown = "unknown"
guard let initial = instances() else { finish(unknown, code: errno == EPERM || errno == EACCES ? 77 : 3) }
if field == .running { finish(initial.isEmpty ? "false" : "true") }
if initial.isEmpty { finish(field == .busy ? "stopped" : "false", code: field == .busy ? 2 : 0) }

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
        if state.rawValue & mask != 0 { finish(field == .busy ? "busy" : "true", code: field == .busy ? 1 : 0) }
    }
}
if denied { finish(unknown, code: 77) }
if missing || instances() != initial { finish(unknown, code: 3) }
finish(field == .busy ? "idle" : "false")
