import Darwin
import Foundation

/// One local, read-only reply per connection. No request body, credentials, names or job identifiers.
/// A different protocol gets a different socket name. Old builds without this service remain unknown.
enum CollectionState: UInt8 {
    case idle = 0, deviceSweep = 1, catalog = 2, both = 3, unknown = 255

    static func reply(for classes: [String]) -> CollectionState {
        var mask: UInt8 = 0
        for kind in classes {
            switch kind {
            case "device_sweep": mask |= 1
            case "catalog": mask |= 2
            default: return .unknown
            }
        }
        return CollectionState(rawValue: mask) ?? .unknown
    }
}

enum InventorySocket {
    static func path(_ pid: pid_t) -> String { "/private/tmp/io.loonsec.looninspect.inventory-v1.\(pid)" }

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

    /// Whose connection gets a reply: root's, and that of the account this app runs as. The socket's 0600 mode
    /// already keeps every other account out, and this holds if that mode is ever changed.
    static func answers(_ peer: uid_t, owner: uid_t) -> Bool { peer == 0 || peer == owner }

    /// Bind without following or overwriting an existing path. Only this user and root may read.
    /// `read` runs on the listener's own queue, never the main thread, which @Sendable tells the compiler.
    static func serve(_ read: @escaping @Sendable () -> CollectionState) -> DispatchSourceRead? {
        let descriptor = socket(AF_UNIX, SOCK_STREAM, 0)
        guard descriptor >= 0 else { return nil }
        let name = path(getpid())
        guard address(getpid(), { bind(descriptor, $0, $1) }) == 0 else {
            close(descriptor)
            return nil
        }
        guard chmod(name, 0o600) == 0, fcntl(descriptor, F_SETFL, O_NONBLOCK) == 0,
              fcntl(descriptor, F_SETFD, FD_CLOEXEC) == 0, listen(descriptor, 8) == 0 else {
            close(descriptor)
            unlink(name)
            return nil
        }
        // Serialize reads. A slow backend cannot create an unbounded number of outstanding probes.
        let queue = DispatchQueue(label: "io.loonsec.looninspect.inventory", qos: .utility)
        let source = DispatchSource.makeReadSource(fileDescriptor: descriptor, queue: queue)
        source.setCancelHandler { close(descriptor); unlink(name) }
        source.setEventHandler {
            let client = accept(descriptor, nil, nil)
            guard client >= 0 else { return }
            defer { close(client) }
            var uid: uid_t = 0
            var gid: gid_t = 0
            var yes: Int32 = 1
            guard fcntl(client, F_SETFD, FD_CLOEXEC) == 0,
                  getpeereid(client, &uid, &gid) == 0, answers(uid, owner: geteuid()),
                  setsockopt(client, SOL_SOCKET, SO_NOSIGPIPE, &yes, socklen_t(MemoryLayout.size(ofValue: yes))) == 0
            else { return }
            var value = read().rawValue
            _ = write(client, &value, 1)
            // The caller asks the kernel whose socket this is, and macOS answers only while both ends are
            // open. End the reply, then hold the connection until the caller hangs up, for a second at most.
            shutdown(client, SHUT_WR)
            let end = DispatchTime.now() + .seconds(1)
            var hangup = pollfd(fd: client, events: Int16(POLLIN), revents: 0)
            var ignored = [UInt8](repeating: 0, count: 256)
            while DispatchTime.now() < end, poll(&hangup, 1, 100) >= 0 {
                if hangup.revents != 0, Darwin.read(client, &ignored, ignored.count) <= 0 { break }
            }
        }
        source.resume()
        return source
    }
}
