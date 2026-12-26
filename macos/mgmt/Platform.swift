import Darwin
import Foundation

// Fixed at compile time. A privileged invocation cannot redirect removal through flags or the environment.
let volume = ""
let owner: uid_t = 0
let systemMajor = ProcessInfo.processInfo.operatingSystemVersion.majorVersion
/// When this Mac last woke, in seconds since 1970; zero when it has not slept since it started.
func lastWake() -> TimeInterval? {
    var woke = timeval(), size = MemoryLayout<timeval>.size
    guard sysctlbyname("kern.waketime", &woke, &size, nil, 0) == 0 else { return nil }
    return TimeInterval(woke.tv_sec)
}

func run(_ path: String, _ args: [String]) throws -> Data {
    let task = Process(), pipe = Pipe()
    task.executableURL = URL(fileURLWithPath: path)
    task.arguments = args
    task.environment = ["PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "C"]
    task.standardOutput = pipe
    do { try task.run() }
    catch { throw Failure("Cannot run \(path). Check macOS system tools and retry.", 74) }
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    task.waitUntilExit()
    guard task.terminationStatus == 0 else {
        throw Failure("\(path) refused the operation. Review its output and the installed package before retrying.")
    }
    return data
}
