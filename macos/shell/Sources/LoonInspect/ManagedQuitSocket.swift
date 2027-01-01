import Darwin
import Foundation

/// How the management tool, as root, asks a running LoonInspect to finish and quit for a managed update (#1116),
/// and what the app answers: one byte at a time, over one connection that stays open for as long as the request
/// stands. Closing it is how either side ends it, so a tool that dies takes its request with it. No text crosses:
/// what a person reads is the app's own, and the tool's log has the tool's own words for each answer. The tool reads
/// whose process answers as soon as it has connected: the kernel no longer says once either end has hung up.
/// Another protocol gets another socket name. A build without this one cannot be asked, and is left running.
enum ManagedQuitSocket {
    enum Order: UInt8 {
        /// Finish work, start nothing new, and ask the person.
        case prepare = 0x50
        /// Everyone using this Mac agreed: stop and quit. Obeyed only after `agreed`.
        case quit = 0x51
    }

    enum Answer: UInt8 {
        /// A collection run, an export or an open question of the app's has to finish first.
        case working = 0x77
        /// The person went back to the page to save, and is asked again.
        case saving = 0x65
        /// The question is on the window.
        case asking = 0x61
        /// The person chose to quit, nothing runs, and the app waits for `quit`.
        case agreed = 0x79
        /// The person chose not now.
        case notNow = 0x6e
        /// The app cannot ask, or cannot tell whether work is in progress.
        case cannot = 0x78
        /// The server exited by itself and the database closed. The process ends next.
        case stopped = 0x64
        /// A service did not stop. Nothing was ended by force, and LoonInspect is still open.
        case failed = 0x66
    }

    /// Who may ask: the installer's account, and nobody else, the person's own account included.
    static let requester: uid_t = 0

    static func path(_ pid: pid_t) -> String { "/private/tmp/io.loonsec.looninspect.quit-v1.\(pid)" }

    static func address(_ pid: pid_t, _ use: (UnsafePointer<sockaddr>, socklen_t) -> Int32) -> Int32 {
        var local = sockaddr_un()
        local.sun_family = sa_family_t(AF_UNIX)
        local.sun_len = UInt8(MemoryLayout<sockaddr_un>.size)
        let name = Array(path(pid).utf8) + [0]
        guard name.count <= MemoryLayout.size(ofValue: local.sun_path) else { return -1 }
        withUnsafeMutableBytes(of: &local.sun_path) { $0.copyBytes(from: name) }
        return withUnsafePointer(to: &local) { pointer in
            pointer.withMemoryRebound(to: sockaddr.self, capacity: 1) { use($0, socklen_t($0.pointee.sa_len)) }
        }
    }
}

/// The app's end. One request at a time: a second caller, and any caller but the installer's account, is hung up on.
/// `ordered` and `ended` run on the main queue, in the order things arrived; `ended` once for each request. Each
/// request has a number, and an answer names the one it is for: the app hears that a request is over a moment after
/// it is, and by then another may stand.
final class ManagedQuitListener: @unchecked Sendable {
    private let queue = DispatchQueue(label: "io.loonsec.looninspect.managed-quit")
    private let ordered: @MainActor @Sendable (ManagedQuitSocket.Order, _ request: Int) -> Void
    private let ended: @MainActor @Sendable (_ request: Int) -> Void
    private var listening: DispatchSourceRead?
    // On `queue` only.
    private var client: (descriptor: Int32, source: DispatchSourceRead)?
    private var request = 0

    /// Nil when the socket cannot be made, or what is then at its path is not a socket of this account's.
    init?(ordered: @escaping @MainActor @Sendable (ManagedQuitSocket.Order, _ request: Int) -> Void,
          ended: @escaping @MainActor @Sendable (_ request: Int) -> Void) {
        self.ordered = ordered
        self.ended = ended
        let descriptor = socket(AF_UNIX, SOCK_STREAM, 0)
        guard descriptor >= 0 else { return nil }
        let name = ManagedQuitSocket.path(getpid())
        guard ManagedQuitSocket.address(getpid(), { bind(descriptor, $0, $1) }) == 0 else { close(descriptor); return nil }
        var made = stat()
        guard lstat(name, &made) == 0, made.st_mode & S_IFMT == S_IFSOCK, made.st_uid == geteuid() else {
            close(descriptor)
            return nil
        }
        guard fchmodat(AT_FDCWD, name, 0o600, AT_SYMLINK_NOFOLLOW) == 0, fcntl(descriptor, F_SETFL, O_NONBLOCK) == 0,
              fcntl(descriptor, F_SETFD, FD_CLOEXEC) == 0, listen(descriptor, 4) == 0 else {
            close(descriptor)
            unlink(name)
            return nil
        }
        atexit { @Sendable in unlink(ManagedQuitSocket.path(getpid())) }  // the process ends before a cancel handler runs
        let source = DispatchSource.makeReadSource(fileDescriptor: descriptor, queue: queue)
        source.setCancelHandler { @Sendable in close(descriptor); unlink(name) }
        source.setEventHandler { @Sendable [weak self] in self?.accept(on: descriptor) }
        listening = source
        source.resume()
    }

    private func accept(on descriptor: Int32) {
        let caller = Darwin.accept(descriptor, nil, nil)
        guard caller >= 0 else { return }
        var uid: uid_t = 0, gid: gid_t = 0, yes: Int32 = 1
        guard client == nil, getpeereid(caller, &uid, &gid) == 0, uid == ManagedQuitSocket.requester,
              fcntl(caller, F_SETFD, FD_CLOEXEC) == 0, fcntl(caller, F_SETFL, O_NONBLOCK) == 0,
              setsockopt(caller, SOL_SOCKET, SO_NOSIGPIPE, &yes, socklen_t(MemoryLayout.size(ofValue: yes))) == 0 else {
            close(caller)
            return
        }
        let source = DispatchSource.makeReadSource(fileDescriptor: caller, queue: queue)
        source.setCancelHandler { @Sendable in close(caller) }
        source.setEventHandler { @Sendable [weak self] in self?.read(from: caller) }
        client = (caller, source)
        request += 1
        source.resume()
    }

    private func read(from caller: Int32) {
        var byte: UInt8 = 0
        let count = Darwin.read(caller, &byte, 1)
        if count < 0, errno == EAGAIN || errno == EINTR { return }
        // Hung up, or not a word of this protocol: either way the request is over.
        guard count == 1, let order = ManagedQuitSocket.Order(rawValue: byte) else { return hangUp() }
        DispatchQueue.main.async { [ordered, request] in ordered(order, request) }
    }

    private func hangUp() {
        guard let (_, source) = client else { return }
        client = nil
        source.cancel()
        DispatchQueue.main.async { [ended, request] in ended(request) }
    }

    /// Tells the tool that made `asked`, if that request still stands. The last answer of a request also ends it.
    func answer(_ answer: ManagedQuitSocket.Answer, to asked: Int, last: Bool = false) {
        queue.async { [self] in
            guard let (descriptor, _) = client, asked == request else { return }
            var byte = answer.rawValue
            if write(descriptor, &byte, 1) != 1 || last { hangUp() }
        }
    }

    /// Waits until everything answered so far has been written, before the process ends.
    func flush() { queue.sync {} }
}
