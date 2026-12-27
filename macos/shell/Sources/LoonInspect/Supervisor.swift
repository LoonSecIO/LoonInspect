import CoreServices
import Foundation
import os

/// Starts and stops what LoonInspect.app runs: the embedded Postgres, then the backend.
///
/// The container's two services, as two child processes of the app. Everything lives under
/// ~/Library/Application Support/LoonInspect: `pgdata` (the database, excluded from Time Machine,
/// since a copy of a running cluster is not a backup), `run` (the Unix socket, the port file, the
/// instance lock), `logs` (rotated at launch once one passes 20 MB), and `data`: the backend runs
/// in the support directory, so its relative `./data/audit` lands there as it lands on the
/// container's volume. The first launch runs initdb and creates the application role the way
/// ops/postgres/initdb/10-app-role.sh does; every launch starts Postgres on a Unix socket only
/// (no TCP port), starts the backend on a free 127.0.0.1 port with the container's settings
/// adapted, and waits for /api/health to answer as that backend (waitForOwnHealth). Quitting
/// stops the backend, then Postgres, in that order.
final class Supervisor: @unchecked Sendable {
    static let supportName = "LoonInspect"
    /// A log this large is moved aside at the next launch (`<name>.1`, replacing the one before).
    static let logRotationBytes: UInt64 = 20 * 1024 * 1024
    /// Names the socket file (.s.PGSQL.5432) only: Postgres listens on no TCP address.
    static let postgresPort = 5432
    static let database = "looninspect"
    static let superuser = "looninspect"
    static let appRole = "looninspect_app"

    let resources: URL
    let support: URL
    let pgdata: URL
    /// Where a first launch builds the cluster, renamed to `pgdata` only when it is complete.
    let unfinishedPgdata: URL
    let runDir: URL
    /// Where the socket file goes: `runDir`, unless its path is too long for a Unix socket (chooseSocketDirectory).
    private(set) var socketDir: URL
    let logDir: URL
    let log: ShellLog

    /// Called when Postgres or the backend exits while nobody asked it to.
    var onUnexpectedExit: (@Sendable (String) -> Void)?
    /// Called instead of `onUnexpectedExit` for a backend that had answered as itself, which restartBackend can replace:
    /// `backendExit` says how it ended. Only the window sets it, so `--headless` ends with its backend.
    var onBackendCrash: (@Sendable () -> Void)?
    /// Startup milestones for the window; delivered on the thread running start().
    var onProgress: (@Sendable (String, String) -> Void)?

    private let lock = NSLock()
    private var stopping = false
    private var postgres: Process?
    private var backend: Process?
    /// The backend that has answered /api/health as itself: its exit is a crash, and one before that a start that failed.
    private var answered: Process?
    /// The backend restartBackend has let go of, until it has exited: stop() waits for it too, since it still holds
    /// connections (#1335). Not kept in `backend`, where its exit would be reported as a crash.
    private var outgoing: Process?
    /// initdb or a single-user postgres while a first launch runs one, so stop() can end it.
    private var tool: Process?
    private var instanceLock: Int32 = -1
    /// The socket every backend answers on, listening from the launch until stop() and handed to each start as its
    /// standard input: while a page is open the port is this app's, between two backends too, and no program can take it.
    private var listener: Int32 = -1
    private(set) var port: Int?
    private var backendLogStart: UInt64 = 0
    private let launched = Date()
    private var secrets: Secrets?  // for restartBackend
    private var shellToken: String?  // this start's, for the one question the shell asks its backend (#1089)
    private var backendUpdateCheck: [String: String] = [:]  // what the running backend was told (updateCheckChanged)
    private var choiceObservation: NSKeyValueObservation?
    private var managedObservation: NSKeyValueObservation?

    init() {
        resources = Bundle.main.resourceURL!
        support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent(Self.supportName, isDirectory: true)
        pgdata = support.appendingPathComponent("pgdata")
        unfinishedPgdata = support.appendingPathComponent("pgdata.initdb")
        runDir = support.appendingPathComponent("run")
        socketDir = runDir
        logDir = support.appendingPathComponent("logs")
        try? FileManager.default.createDirectory(at: logDir, withIntermediateDirectories: true,
                                                 attributes: [.posixPermissions: 0o700])
        log = ShellLog(url: logDir.appendingPathComponent("shell.log"))
    }

    var isStopping: Bool { lock.lock(); defer { lock.unlock() }; return stopping }

    private func bin(_ name: String) -> String { resources.appendingPathComponent("postgres/bin/\(name)").path }
    private func since(_ start: Date) -> String { String(format: "%.2f s", Date().timeIntervalSince(start)) }

    /// A clean environment for every child: nothing from the launching shell (a stray PGDATA,
    /// PYTHONPATH or DATABASE_URL) reaches Postgres or the backend.
    private var baseEnvironment: [String: String] { Self.baseEnvironment(ProcessInfo.processInfo.environment) }

    static func baseEnvironment(_ inherited: [String: String]) -> [String: String] {
        var env = ["PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8"]
        for key in ["HOME", "USER", "LOGNAME", "TMPDIR"] { env[key] = inherited[key] }
        return env
    }

    // MARK: - start

    /// Brings Postgres and the backend up and returns the port the UI answers on. Blocks for
    /// as long as that takes, so it runs off the main thread.
    func start() throws -> Int {
        onProgress?("Opening LoonInspect", "Preparing this Mac's workspace.")
        try prepareDirectories()
        try takeInstanceLock()
        try? FileManager.default.removeItem(at: runDir.appendingPathComponent("mcp.json"))
        rotateLogs()
        log.info("launch: \(Bundle.main.bundlePath), version \(Self.version), data in \(support.path)")
        let fresh = !FileManager.default.fileExists(atPath: pgdata.appendingPathComponent("PG_VERSION").path)
        onProgress?("Reading saved credentials", "Checking the login keychain for this workspace's keys.")
        let secrets = try loadSecrets(fresh: fresh)
        if fresh {
            onProgress?("Creating your local database", "This happens on the first launch and may take a little longer.")
            let began = Date()
            try initializeDatabase(appPassword: secrets.appPassword, superuserPassword: secrets.superuserPassword)
            log.info("first launch: initdb and the application role took \(since(began))")
        }
        excludeFromBackup(pgdata)
        onProgress?("Starting the local database", "Preparing your saved workspace.")
        try stopOrphanedPostgres()
        try startPostgres()
        log.info("postgres ready, \(since(launched)) after launch")
        let port = try choosePort()
        onProgress?("Starting LoonInspect", "Loading the server and checking for database updates.")
        let backend = try startBackend(port: port, secrets: secrets)
        try waitUntilHealthy(port: port, backend: backend)
        try publishMCPRuntime(port: port, instanceID: backend.instanceID)
        onProgress?("Opening your workspace", "The server is ready.")
        log.info("healthy at http://127.0.0.1:\(port)/ \(since(launched)) after launch (\(fresh ? "first" : "warm") launch)")
        return port
    }

    /// CFBundleShortVersionString, the release this app is (1.0.0 and on); "0.0.0" outside a bundle.
    static var version: String { Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0.0.0" }

    private func prepareDirectories() throws {
        for dir in [support, runDir, logDir, support.appendingPathComponent("data")] {
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true,
                                                    attributes: [.posixPermissions: 0o700])
        }
        try chooseSocketDirectory()
    }

    /// The longest path a Unix socket may have: sockaddr_un.sun_path is 104 bytes on macOS, terminator included.
    static let socketPathLimit = 103
    /// The socket's folder when `run/` is too long for it. LoonInspect-Uninstall looks for this name (uninstall/main.swift).
    /// Not the bundle identifier alone: WebKit keeps a folder of that name in the same place.
    static let socketFolderName = "io.loonsec.looninspect.db"

    /// The temporary folder macOS keeps for this account alone (0700, under /var/folders), as macOS names it. Not TMPDIR,
    /// which a launch can set to any folder, and not /tmp, which every account shares.
    static func accountTemporaryFolder() -> String? {
        var buffer = [UInt8](repeating: 0, count: Int(PATH_MAX))
        let length = buffer.withUnsafeMutableBytes { confstr(_CS_DARWIN_USER_TEMP_DIR, $0.baseAddress, $0.count) }
        guard length > 1, length <= buffer.count else { return nil }
        return String(decoding: buffer[..<(length - 1)], as: UTF8.self)
    }

    /// Where Postgres puts its socket: `run/` under the support directory, which leaves 38 bytes for the account name
    /// under /Users. A longer home directory path gets a 0700 folder of its own in `temporary` instead, checked to be a
    /// folder of this user's before it is used.
    static func socketDirectory(run: URL, temporary: String?) throws -> URL {
        let name = ".s.PGSQL.\(postgresPort)", preferred = run.appendingPathComponent(name).path
        if preferred.utf8.count <= socketPathLimit { return run }
        let tooLong = "The database socket would be \(preferred), \(preferred.utf8.count) bytes, and macOS allows "
            + "\(socketPathLimit) for a Unix socket path"
        guard let folder = temporary.map({ ($0 as NSString).appendingPathComponent(socketFolderName) }),
              (folder as NSString).appendingPathComponent(name).utf8.count <= socketPathLimit else {
            throw ShellFailure(tooLong + "; macOS named no temporary folder for this account with room for it either. Log out "
                + "and in again, or shorten the home directory path, and open LoonInspect again.")
        }
        let problem = mkdir(folder, 0o700) == 0 ? 0 : errno
        guard problem == 0 || problem == EEXIST else {
            throw ShellFailure(tooLong + "; the folder used instead, \(folder), could not be made (\(String(cString: strerror(problem)))). "
                + "Check that the startup disk has room, or shorten the home directory path, and open LoonInspect again.")
        }
        var status = stat()
        guard lstat(folder, &status) == 0, (status.st_mode & S_IFMT) == S_IFDIR, status.st_uid == getuid(),
              chmod(folder, 0o700) == 0 else {
            throw ShellFailure(tooLong + "; the folder used instead, \(folder), is not a directory owned by this user. "
                + "Move it aside, or shorten the home directory path, and open LoonInspect again.")
        }
        return URL(fileURLWithPath: folder, isDirectory: true)
    }

    private func chooseSocketDirectory() throws {
        socketDir = try Self.socketDirectory(run: runDir, temporary: Self.accountTemporaryFolder())
        guard socketDir != runDir else { return }
        log.info("socket directory: \(socketDir.path), because in \(runDir.path) the socket's path would be longer than the "
            + "\(Self.socketPathLimit) bytes macOS allows")
    }

    /// A log over `logRotationBytes` is moved to `<name>.1`, replacing the one before, before any
    /// child opens its log: the logs folder stays bounded without a rotation daemon, and the last
    /// 20 MB before a rotation are always still there to read.
    private func rotateLogs() {
        let fm = FileManager.default
        for name in ["shell.log", "backend.log", "postgres.log", "initdb.log"] {
            let url = logDir.appendingPathComponent(name)
            guard let size = ((try? fm.attributesOfItem(atPath: url.path))?[.size] as? NSNumber)?.uint64Value,
                  size > Self.logRotationBytes else { continue }
            let aside = logDir.appendingPathComponent(name + ".1")
            try? fm.removeItem(at: aside)
            do {
                try fm.moveItem(at: url, to: aside)
                log.info("rotated \(name) (\(size / 1_048_576) MB) to \(aside.lastPathComponent)")
            } catch {
                log.error("could not rotate \(name): \(error)")
            }
        }
    }

    /// Time Machine leaves `pgdata` out: a copy of a running cluster is not a consistent database,
    /// and the backup that is one is a copy taken while the app is quit (docs/macos-app.md). The
    /// exclusion is an attribute on the directory, so it follows the directory wherever it goes.
    private func excludeFromBackup(_ url: URL) {
        let status = CSBackupSetItemExcluded(url as CFURL, true, false)
        if status != noErr {
            log.error("could not exclude \(url.lastPathComponent) from Time Machine (CSBackupSetItemExcluded \(status)); "
                + "a Time Machine copy of it taken while LoonInspect runs is not a consistent database")
        }
    }

    private func takeInstanceLock() throws {
        let path = runDir.appendingPathComponent("shell.lock").path
        let fd = open(path, O_RDWR | O_CREAT | O_CLOEXEC, 0o600)
        guard fd >= 0 else { throw ShellFailure("Could not open \(path): \(String(cString: strerror(errno))).") }
        guard flock(fd, LOCK_EX | LOCK_NB) == 0 else {
            close(fd)
            throw ShellFailure("Another LoonInspect is already running from \(support.path). Quit that one first.")
        }
        // A stop() that has begun took this process to hold no instance lock, and may be over: nothing would close this one.
        lock.lock()
        defer { lock.unlock() }
        if stopping { close(fd); throw ShellFailure.stopping }
        instanceLock = fd
    }

    struct Secrets {
        let encryptionKey: String
        let appPassword: String
        let superuserPassword: String
    }

    /// ENCRYPTION_KEY and the two database passwords, from the login keychain. A first launch
    /// creates whichever is missing; a later one refuses to invent a key for a database written
    /// under another, which would leave every stored credential unreadable (KNOWN_ISSUES.md §5).
    private func loadSecrets(fresh: Bool) throws -> Secrets {
        func get(_ account: String, generate: () -> String) throws -> String {
            if let value = try Keychain.read(account) { return value }
            guard fresh else {
                throw ShellFailure("The database in \(pgdata.path) exists, but \(account) is missing from the login keychain "
                    + "(service \(Keychain.service)). Restore that keychain item, or move the data directory aside to start "
                    + "empty; a new value would not open what the database already holds.")
            }
            let value = generate()
            try Keychain.add(account, value)
            log.info("first launch: generated \(account) and saved it to the login keychain")
            return value
        }
        let hex = { randomBytes(32).map { String(format: "%02x", $0) }.joined() }
        // A Fernet key: 32 random bytes, URL-safe base64, as Fernet.generate_key() makes one.
        let fernet = {
            randomBytes(32).base64EncodedString()
                .replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_")
        }
        let key = try get("ENCRYPTION_KEY", generate: fernet)
        let app = try get("postgres-\(Self.appRole)", generate: hex)
        // The superuser's password is only needed to create the database; a later launch never asks.
        var superuser = ""
        if fresh { superuser = try get("postgres-\(Self.superuser)", generate: hex) }
        return Secrets(encryptionKey: key, appPassword: app, superuserPassword: superuser)
    }

    /// initdb, then what the image's first boot does before Postgres takes connections: the
    /// docker entrypoint's POSTGRES_DB, and initdb/10-app-role.sh's two statements. zonky's build
    /// ships no psql, so the statements go through single-user mode, which also means nothing can
    /// connect while they run. The cluster is built as `pgdata.initdb` and renamed when complete;
    /// a quit meanwhile ends the running tool and removes the directory (stop()), and a launch
    /// after a crash removes it before starting over. No password touches a file: initdb reads
    /// the superuser's from its stdin, a pipe, and the role's goes to single-user mode the same way.
    private func initializeDatabase(appPassword: String, superuserPassword: String) throws {
        guard appPassword.allSatisfy(\.isHexDigit) else {
            throw ShellFailure("The keychain's postgres-\(Self.appRole) value is not the hex this shell generates; not using it in SQL.")
        }
        let fm = FileManager.default
        let building = unfinishedPgdata
        try? fm.removeItem(at: building)
        let initdbLog = try appendHandle(logDir.appendingPathComponent("initdb.log"))
        defer { try? initdbLog.close() }

        func step(_ what: String, _ result: ToolResult) throws {
            try? initdbLog.write(contentsOf: Data("== \(what) (exit \(result.status))\n\(result.stdout)\(result.stderr)\n".utf8))
            guard result.status == 0 else {
                throw ShellFailure("First launch could not create the database: \(what) exited \(result.status). "
                    + "Its output is in \(logDir.path)/initdb.log; nothing was kept, so the next launch starts over.")
            }
        }
        try step("initdb", try runFirstLaunchTool(bin("initdb"), [
            "-D", building.path, "-U", Self.superuser, "--pwfile=/dev/stdin", "--auth=scram-sha-256",
            "--encoding=UTF8", "--locale=C", "--locale-provider=builtin", "--builtin-locale=C.UTF-8", "--no-instructions",
        ], stdin: superuserPassword + "\n"))
        // exit_on_error: single-user mode otherwise exits 0 after an error. log_min_error_statement:
        // a failing CREATE ROLE would otherwise be echoed, password and all, into initdb.log.
        let single = ["--single", "-D", building.path, "-c", "exit_on_error=on", "-c", "log_min_error_statement=panic"]
        try step("CREATE DATABASE", try runFirstLaunchTool(bin("postgres"), single + ["postgres"], stdin: "CREATE DATABASE \(Self.database)\n"))
        let roleSQL = "CREATE ROLE \(Self.appRole) LOGIN PASSWORD '\(appPassword)' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS\n"
            + "ALTER SCHEMA public OWNER TO \(Self.appRole)\n"
        try step("application role", try runFirstLaunchTool(bin("postgres"), single + [Self.database], stdin: roleSQL))
        // Under the lock: once stop() has begun, the unfinished directory is its to remove.
        lock.lock()
        defer { lock.unlock() }
        if stopping { throw ShellFailure.stopping }
        try fm.moveItem(at: building, to: pgdata)
    }

    /// One of the first launch's tools, launched under the lock and held as `tool`: none starts
    /// once stop() has begun, and stop() can end the one that is running.
    private func runFirstLaunchTool(_ path: String, _ arguments: [String], stdin: String) throws -> ToolResult {
        defer { lock.lock(); tool = nil; lock.unlock() }
        return try runTool(path, arguments, stdin: stdin, environment: baseEnvironment) { process in
            lock.lock()
            defer { lock.unlock() }
            if stopping { throw ShellFailure.stopping }
            try process.run()
            tool = process
        }
    }

    /// A postmaster.pid whose process is alive and is this data directory's postgres means an
    /// earlier session died without stopping it. We hold the instance lock, so it is nobody's.
    private func stopOrphanedPostgres() throws {
        guard let text = try? String(contentsOf: pgdata.appendingPathComponent("postmaster.pid"), encoding: .utf8),
              let line = text.split(separator: "\n").first, let pid = Int32(line), kill(pid, 0) == 0 else { return }
        let command = try runTool("/bin/ps", ["-p", "\(pid)", "-o", "command="]).stdout
        guard command.contains(pgdata.path) else { return }
        log.info("stopping postgres PID \(pid), left running by an earlier session")
        try stopPostgresCleanly()
    }

    private func postmasterStatus(of pid: Int32) -> String? {
        guard let text = try? String(contentsOf: pgdata.appendingPathComponent("postmaster.pid"), encoding: .utf8) else { return nil }
        let lines = text.components(separatedBy: "\n")
        guard lines.count > 7, Int32(lines[0]) == pid else { return nil }
        return lines[7].trimmingCharacters(in: .whitespaces)
    }

    private func startPostgres() throws {
        let logURL = logDir.appendingPathComponent("postgres.log")
        let handle = try appendHandle(logURL)
        let process = Process()
        process.executableURL = URL(fileURLWithPath: bin("postgres"))
        process.arguments = ["-D", pgdata.path, "-c", "listen_addresses=", "-c", "unix_socket_directories=\(socketDir.path)",
                             "-c", "port=\(Self.postgresPort)"]
        process.environment = baseEnvironment
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = handle
        process.standardError = handle
        try launch(process, name: "postgres") { $0.postgres = $1 }
        let deadline = Date().addingTimeInterval(60)
        // pg_ctl -w's own test: the status line of postmaster.pid, for this PID, reads "ready".
        while postmasterStatus(of: process.processIdentifier) != "ready" {
            if isStopping { throw ShellFailure.stopping }
            guard process.isRunning else {
                throw ShellFailure("Postgres exited while starting (status \(process.terminationStatus)). Its log is "
                    + "\(logURL.path); the last lines:\n\(Self.tail(logURL))")
            }
            guard Date() < deadline else {
                throw ShellFailure("Postgres did not report ready within 60 s. Its log is \(logURL.path).")
            }
            usleep(50_000)
        }
    }

    /// Reuse a valid saved port only while available; zero asks the binder for a fresh port.
    static func selectPort(remembered text: String?, bind: (Int) throws -> Int) rethrows -> Int {
        if let text, let port = Int(text.trimmingCharacters(in: .whitespacesAndNewlines)),
           (1...65535).contains(port), let available = try? bind(port) {
            return available
        }
        return try bind(0)
    }

    /// The port used last time if it is still free, so the UI's origin (and its per-origin
    /// storage) survives a relaunch; otherwise any free one. Written to run/port either way.
    private func choosePort() throws -> Int {
        let remembered = support.appendingPathComponent("preferred-port")
        let text = try? String(contentsOf: remembered, encoding: .utf8)
        let port = try Self.selectPort(remembered: text, bind: bindLoopback)
        try "\(port)\n".write(to: remembered, atomically: true, encoding: .utf8)
        try "\(port)\n".write(to: runDir.appendingPathComponent("port"), atomically: true, encoding: .utf8)
        self.port = port
        return port
    }

    /// Publish only a backend that answered as itself (waitForOwnHealth). MCP clients verify this
    /// private descriptor against the backend before sending their credentials to a remembered
    /// loopback port; `instanceID` is the current start's, so a restart publishes a new one.
    private func publishMCPRuntime(port: Int, instanceID: String) throws {
        lock.lock()
        defer { lock.unlock() }
        guard !stopping else { throw ShellFailure.stopping }
        let descriptor: [String: Any] = ["schema": 1, "port": port, "pid": getpid(), "instance_id": instanceID]
        let data = try JSONSerialization.data(withJSONObject: descriptor, options: .sortedKeys)
        let url = runDir.appendingPathComponent("mcp.json")
        try data.write(to: url, options: .atomic)
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
    }

    /// Listens on 127.0.0.1:`port` (0 = any), keeps the socket as `listener` and returns the port. A request that comes
    /// while no backend can answer waits until one can, which hangs up on it (app.serve): whoever sent it asks again. No child but the backend inherits the socket.
    private func bindLoopback(_ port: Int) throws -> Int {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { throw ShellFailure("socket() failed: \(String(cString: strerror(errno)))") }
        var kept = false
        defer { if !kept { close(fd) } }
        _ = fcntl(fd, F_SETFD, FD_CLOEXEC)
        var yes: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = in_port_t(UInt16(port).bigEndian)
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")
        var size = socklen_t(MemoryLayout<sockaddr_in>.size)
        let bound = withUnsafeMutablePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(fd, $0, size) == 0 && getsockname(fd, $0, &size) == 0 }
        }
        guard bound, listen(fd, SOMAXCONN) == 0 else {
            throw ShellFailure("No free port on 127.0.0.1: \(String(cString: strerror(errno))).")
        }
        lock.lock()
        defer { lock.unlock() }
        if stopping { throw ShellFailure.stopping }  // stop() is over, and nothing would close it
        listener = fd
        kept = true
        return Int(UInt16(bigEndian: addr.sin_port))
    }

    /// The image's CMD with the container's environment, adapted for one user's Mac: loopback
    /// only and plain HTTP (TLS_MODE=off), the database over the Unix socket (asyncpg reads the
    /// socket directory from `host=`; the path is literal, because a %-escape would trip
    /// Alembic's ConfigParser), cookies without Secure (the server is reachable only on
    /// 127.0.0.1, and WebKit's handling of Secure cookies over http://127.0.0.1 is not one to
    /// lean on), and the update check as updateCheck says. All but the watchdog's LOON_SHELL_* names.
    static func backendEnvironment(inherited: [String: String], resources: URL, port: Int, socketDir: URL,
                                   secrets: Secrets, checksDaily: Bool, instanceID: String? = nil,
                                   shellToken: String? = nil, managed: [String: String] = [:]) -> [String: String] {
        var env = baseEnvironment(inherited)
        env["PYTHONPATH"] = resources.appendingPathComponent("backend").path
        env["PYTHONNOUSERSITE"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        env["HOST"] = "127.0.0.1"
        env["PORT"] = "\(port)"
        env["TLS_MODE"] = "off"
        env["DATABASE_MODE"] = "bundled"
        env["DATABASE_URL"] = "postgresql+asyncpg://\(appRole):\(secrets.appPassword)@/\(database)?host=\(socketDir.path)"
        env["ENCRYPTION_KEY"] = secrets.encryptionKey
        env["SECURE_COOKIES"] = "false"
        // In the environment, as ENCRYPTION_KEY is, and never in an argument. Probed on macOS 27.3
        // as an admin account, not root: `ps -E` (setuid root) prints the arguments of another
        // account's processes and none of their environment, and sysctl KERN_PROCARGS2 on another
        // account's process fails with EINVAL; both return this account's own environment.
        if let instanceID { env["LOONINSPECT_INSTANCE_ID"] = instanceID }
        // The same channel, for a secret where that identity is public: the shell sends it back in one header to ask
        // whether a collection run is in progress before an update is installed, and nothing echoes it (#1089).
        if let shellToken { env["LOONINSPECT_SHELL_TOKEN"] = shellToken }
        return env.merging(updateCheck(checksDaily: checksDaily, inherited: inherited, managed: managed)) { $1 }
    }

    /// A backend process, the identity it was started with, which its /api/health must echo, and the token that proves
    /// this shell to it.
    struct BackendStart {
        let process: Process
        let instanceID: String
        let shellToken: String
        /// Where this start's part of backend.log begins.
        var logStart: UInt64 = 0
    }

    /// A fresh identity for one backend start, the first and every restart: 16 bytes from the
    /// system's CSPRNG in the 8-4-4-4-12 shape mcp.json and the MCP helper (loon_mcp.py) read.
    /// /api/health tells it to anyone on the port once that backend answers, so an earlier start's
    /// identity is public; only this start's, which nothing but this shell and its backend has
    /// seen, says that the answer came from the process this start launched.
    static func newInstanceID() -> String {
        randomBytes(16).withUnsafeBytes { UUID(uuid: $0.load(as: uuid_t.self)) }.uuidString
    }

    /// The proof only this shell can give its backend, minted for each start (#1089): 32 bytes from the system's
    /// CSPRNG, in hex. In the backend's environment and this process's memory; in no argument, file or log line.
    static func newShellToken() -> String { randomBytes(32).map { String(format: "%02x", $0) }.joined() }

    private func startBackend(port: Int, secrets: Secrets) throws -> BackendStart {
        let logURL = logDir.appendingPathComponent("backend.log")
        let handle = try appendHandle(logURL)
        backendLogStart = (try? handle.seekToEnd()) ?? 0
        let inherited = appEnvironment, checksDaily = checksForUpdatesDaily, managed = managedSettings().backendEnvironment
        let instanceID = Self.newInstanceID(), shellToken = Self.newShellToken()
        var env = Self.backendEnvironment(inherited: inherited, resources: resources, port: port, socketDir: socketDir,
                                          secrets: secrets, checksDaily: checksDaily, instanceID: instanceID,
                                          shellToken: shellToken, managed: managed)
        let carried = { (name: String) in ProcessInfo.processInfo.environment[name] == nil ? " (carried across the update it was reopened from)" : "" }
        let from = managed["UPDATE_AUTHORITY"] != nil ? "a configuration profile's \(ManagedSettings.updateAuthority), over Check for Updates Daily "
                + "and the app's environment, with UPDATE_AUTHORITY=\(env["UPDATE_AUTHORITY"] ?? "")"
            : inherited["UPDATE_CHECK"] == nil ? "Check for Updates Daily"
            : "the app's environment\(carried("UPDATE_CHECK")), over Check for Updates Daily"
        log.info("update check: the backend is told INSTANCE_KIND=mac-app and UPDATE_CHECK=\(env["UPDATE_CHECK"] ?? ""), from \(from)"
            + (inherited["UPDATE_CHECK_URL"] == nil ? "" : "; UPDATE_CHECK_URL is passed from the app's environment\(carried("UPDATE_CHECK_URL"))"))
        // Not settings: what the launcher's watchdog needs to stop this Postgres if the shell dies.
        lock.lock()
        let postgresPID = postgres?.processIdentifier, listener = self.listener
        self.secrets = secrets
        self.shellToken = nil  // waitUntilHealthy keeps this start's, once its backend has answered as itself
        backendUpdateCheck = Self.updateCheck(checksDaily: checksDaily, inherited: inherited, managed: managed)
        lock.unlock()
        guard listener >= 0 else { throw ShellFailure.stopping }  // stop() has let go of it
        env["LOON_SHELL_LISTENER"] = "stdin"
        env["LOON_SHELL_PGDATA"] = pgdata.path
        // Capture the shell before spawning Python, which may first run after the shell has died.
        env["LOON_SHELL_PID"] = "\(getpid())"
        if let postgresPID { env["LOON_SHELL_POSTGRES_PID"] = "\(postgresPID)" }
        let process = Process()
        process.executableURL = resources.appendingPathComponent("python/bin/python3")
        process.arguments = [resources.appendingPathComponent("launcher/loon_backend.py").path]
        process.currentDirectoryURL = support
        process.environment = env
        process.standardInput = FileHandle(fileDescriptor: listener, closeOnDealloc: false)
        process.standardOutput = handle
        process.standardError = handle
        try launch(process, name: "backend") { $0.backend = $1 }
        return BackendStart(process: process, instanceID: instanceID, shellToken: shellToken, logStart: backendLogStart)
    }

    private func waitUntilHealthy(port: Int, backend: BackendStart) throws {
        let logURL = logDir.appendingPathComponent("backend.log")
        do {
            try Self.waitForOwnHealth(port: port, backend: backend, seconds: 180, logURL: logURL) { isStopping }
        } catch let refused as HealthRefusal {
            log.error("health: 127.0.0.1:\(port)/api/health answered \(refused.status) \(refused.answer) while the backend started as "
                + "PID \(backend.process.processIdentifier) was \(refused.backendRunning ? "running" : "gone"); "
                + "not loading the window or writing mcp.json. lsof -nP -iTCP:\(port) -sTCP:LISTEN names the listener")
            throw refused.failure
        }
        // Not before its own backend has answered: whatever else answered would be handed the token by the first
        // question about runs.
        lock.lock()
        defer { lock.unlock() }
        // One that ended just now is a crash, which the window asks about next (backendExit); without a window, a failure.
        guard onBackendCrash != nil || backend.process.isRunning else { throw Self.exitedWhileStarting(backend, logURL: logURL) }
        shellToken = backend.shellToken
        answered = backend.process
    }

    /// What one answer from /api/health says about the backend a start launched.
    enum HealthVerdict: Equatable {
        /// No answer, or one that is not 200 (a database outage answers 503): keep waiting.
        case notYet
        /// 200, with this start's identity.
        case ours
        /// 200 without this start's identity, or a redirect, which the backend never sends: something else
        /// answers on the port. The words say which, for shell.log; the identity itself is never logged.
        case someoneElse(String)
    }

    static func healthVerdict(status: Int?, body: Data?, instanceID: String) -> HealthVerdict {
        if let status, (300...399).contains(status) { return .someoneElse("with a redirect") }
        guard status == 200 else { return .notYet }
        let fields = body.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
        switch fields?["instanceId"] {
        case let echoed as String where echoed == instanceID: return .ours
        case nil: return .someoneElse(fields == nil ? "with a body that is not the backend's JSON" : "with no instanceId")
        default: return .someoneElse("with another instanceId")
        }
    }

    /// An answer from /api/health that is not this start's backend's: the reason the wait stopped.
    struct HealthRefusal: Error {
        let status: Int
        let answer: String
        let backendRunning: Bool
        let failure: ShellFailure
    }

    /// Polls 127.0.0.1:`port`/api/health until `backend` answers as itself: a 200 whose
    /// `instanceId` is the identity this start gave it, read while its process still runs. Any 200
    /// is not enough. No program can take the port while the shell holds it (`listener`), and one that
    /// answered there all the same (a filter for loopback traffic, say) would be handed the window (its
    /// session cookies, the setup claim token) and mcp.json. A 200 without the identity, or a redirect, stops
    /// the wait at once, and the operator reads which port and what to check. Anything else (no answer
    /// yet, a 503 while the database is unavailable) keeps waiting.
    static func waitForOwnHealth(port: Int, backend: BackendStart, seconds: Double, logURL: URL,
                                 isStopping: () -> Bool = { false }) throws {
        let process = backend.process
        let deadline = Date().addingTimeInterval(seconds)
        while true {
            if isStopping() { throw ShellFailure.stopping }
            let answer = ask(port: port, path: "/api/health", timeout: 3)
            // After the answer: a process still running now was running when it answered.
            let running = process.isRunning
            switch healthVerdict(status: answer.status, body: answer.body, instanceID: backend.instanceID) {
            case .ours where running:
                return
            case .someoneElse(let what):
                throw HealthRefusal(status: answer.status ?? 0, answer: what, backendRunning: running, failure: ShellFailure(
                    "Another program on this Mac answered on 127.0.0.1:\(port), the port LoonInspect started its server on, "
                    + "so your workspace was not opened: the window, its sign-in and MCP clients would have been talking to "
                    + "that program. In Terminal, lsof -nP -iTCP:\(port) -sTCP:LISTEN names the program and the account "
                    + "running it. Quit it, then reopen LoonInspect, which picks another port while this one is taken. "
                    + "Report a program you do not recognize, or one another account runs, to whoever looks after this Mac."))
            case .ours, .notYet:
                break
            }
            if !running { throw exitedWhileStarting(backend, logURL: logURL) }
            guard Date() < deadline else {
                throw ShellFailure("The backend did not answer /api/health with 200 within \(Int(seconds)) s. Its log is \(logURL.path).")
            }
            usleep(200_000)
        }
    }

    private static func exitedWhileStarting(_ backend: BackendStart, logURL: URL) -> ShellFailure {
        ShellFailure("The backend exited while starting (\(ending(backend.process))). Its log is "
            + "\(logURL.path); the last lines:\n\(tail(logURL, from: backend.logStart))")
    }

    /// "status 1", an exit code, or "signal 9".
    private static func ending(_ process: Process) -> String {
        "\(process.terminationReason == .uncaughtSignal ? "signal" : "status") \(process.terminationStatus)"
    }

    /// Refuses every redirect. The backend sends the shell none, so whoever sends one is not followed anywhere, and a
    /// request that carries this start's token is not repeated to a second address.
    private final class NoRedirects: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
            completionHandler(nil)
        }
    }

    /// How the shell talks to its own backend: to 127.0.0.1 and nowhere else, as the MCP helper does (loon_mcp.py). An
    /// empty dictionary, because nil, the default, means this Mac's proxy settings, and a PAC file is asked about
    /// 127.0.0.1 too.
    static func probeConfiguration() -> URLSessionConfiguration {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.connectionProxyDictionary = [:]
        return configuration
    }

    private static let probe = URLSession(configuration: probeConfiguration(), delegate: NoRedirects(), delegateQueue: nil)

    /// One GET of 127.0.0.1:`port`, over within `timeout` whatever answers. The wait is what ends it: a request's own
    /// timeoutInterval starts again with every byte that arrives.
    static func ask(port: Int, path: String, token: String? = nil, timeout: TimeInterval) -> (status: Int?, body: Data?, failure: String?) {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:\(port)\(path)")!, cachePolicy: .reloadIgnoringLocalCacheData)
        if let token { request.setValue(token, forHTTPHeaderField: InAppUpdate.shellTokenHeader) }
        let done = DispatchSemaphore(value: 0)
        let answer = OSAllocatedUnfairLock<(status: Int?, body: Data?, failure: String?)>(initialState: (nil, nil, nil))
        let task = probe.dataTask(with: request) { data, response, error in
            let read = ((response as? HTTPURLResponse)?.statusCode, data, error?.localizedDescription)
            answer.withLock { $0 = read }
            done.signal()
        }
        task.resume()
        guard done.wait(timeout: .now() + timeout) == .success else {
            task.cancel()
            return (nil, nil, "no complete answer within \(String(format: "%g", timeout)) s")
        }
        return answer.withLock { $0 }
    }

    /// Whether the backend this shell started is performing a collection run that a quit would stop, and on which
    /// connection (#1089): asked before an update is installed, with this start's token, which there is only once that
    /// backend has answered as itself. Blocks for `timeout` at most. The answer and its failures name no token.
    func collectionRunsInProgress(timeout: TimeInterval) -> InAppUpdate.RunsAnswer {
        lock.lock()
        let port = self.port, token = shellToken, running = backend?.isRunning == true
        lock.unlock()
        guard let port, let token, running else { return .noAnswer("the local server is not running") }
        let answer = Self.ask(port: port, path: InAppUpdate.runsPath, token: token, timeout: timeout)
        return InAppUpdate.runsAnswer(status: answer.status, body: answer.body, failure: answer.failure)
    }

    private func launch(_ process: Process, name: String, store: (Supervisor, Process) -> Void) throws {
        process.terminationHandler = { [weak self] ended in
            // A backend that restartBackend let go is no longer held, and its exit was asked for.
            guard let self, !self.isStopping, self.holds(ended) else { return }
            let exit = self.exitMessage(name, ended)
            // The start that waits for this backend's first answer says that it ended, with its log's last lines.
            if name == "backend", !self.hadAnswered(ended) { return self.log.error(exit) }
            if name == "backend", let onBackendCrash = self.onBackendCrash {
                self.log.error(exit)
                return onBackendCrash()
            }
            let message = exit + " Quit and reopen LoonInspect to start it again."
            self.log.error(message)
            self.onUnexpectedExit?(message)
        }
        lock.lock()
        defer { lock.unlock() }
        if stopping { throw ShellFailure.stopping }
        try process.run()
        store(self, process)
        log.info("started \(name), PID \(process.processIdentifier)")
    }

    private func holds(_ process: Process) -> Bool { lock.lock(); defer { lock.unlock() }; return process === postgres || process === backend }
    private func hadAnswered(_ process: Process) -> Bool { lock.lock(); defer { lock.unlock() }; return process === answered }

    private func exitMessage(_ name: String, _ ended: Process) -> String {
        "\(name) exited unexpectedly (\(Self.ending(ended))). Its log is \(logDir.path)/\(name).log."
    }

    /// How the backend ended, if the one this shell started last is gone; nil while it runs, and while a restart is
    /// replacing it. The window asks before it restarts, so an exit it hears of late is not answered twice.
    var backendExit: String? {
        lock.lock(); defer { lock.unlock() }
        return backend.flatMap { $0.isRunning ? nil : exitMessage("backend", $0) }
    }

    // MARK: - the update check (#820)

    /// LoonInspect › Check for Updates Daily, in the app's preferences (io.loonsec.looninspect).
    static let updateCheckKey = "CheckForUpdatesDaily"

    /// The stored choice: on until it is first turned off.
    static func checksForUpdatesDaily(in defaults: UserDefaults) -> Bool {
        defaults.object(forKey: updateCheckKey) == nil || defaults.bool(forKey: updateCheckKey)
    }

    var checksForUpdatesDaily: Bool {
        get { Self.checksForUpdatesDaily(in: .standard) }
        set { UserDefaults.standard.set(newValue, forKey: Self.updateCheckKey) }
    }

    /// What the backend is told about the update check: INSTANCE_KIND=mac-app, so the request's `kind` names the
    /// app, and UPDATE_CHECK as the menu item says. An UPDATE_CHECK or UPDATE_CHECK_URL in the app's own environment
    /// passes through and wins, so a test, a validation or a walk can start the app counted nowhere. What a
    /// configuration profile manages wins over both (#1115): with UpdateAuthority MDM, UPDATE_AUTHORITY=mdm and
    /// UPDATE_CHECK=false (`ManagedSettings.Settings.backendEnvironment`).
    static func updateCheck(checksDaily: Bool, inherited: [String: String], managed: [String: String] = [:]) -> [String: String] {
        var env = ["INSTANCE_KIND": "mac-app", "UPDATE_CHECK": checksDaily ? "true" : "false"]
        for name in ["UPDATE_CHECK", "UPDATE_CHECK_URL"] where inherited[name] != nil { env[name] = inherited[name] }
        return env.merging(managed) { $1 }
    }

    // MARK: - settings a configuration profile manages (#1115)

    /// What a configuration profile sets for this app now, and whether only an administrator can replace this copy,
    /// read again at each call: at each backend start, and when the window asks (at launch, when a person asks for an
    /// update, at the quit, and when the preferences change).
    func managedSettings() -> ManagedSettings.Settings { ManagedSettings.system() }

    /// Calls `changed` when a profile's UpdateAuthority may have changed, as KVO tells it for Check for Updates Daily.
    /// Whether macOS tells a running app of a profile installed or removed is not something this shell controls, so
    /// the window also reads the profile again whenever it is about to act on an update (`AppDelegate`).
    func observeManagedSettings(_ changed: @escaping @Sendable () -> Void) {
        managedObservation = UserDefaults.standard.observe(\.UpdateAuthority) { _, _ in changed() }
    }

    /// UPDATE_CHECK and UPDATE_CHECK_URL carried across an in-app update (#1087): what the app's environment held
    /// when a person answered Install, read back at the launch after it. Sparkle reopens the app through Launch
    /// Services, which drops `open --env`. Set before start(); the environment this launch has wins.
    var carriedAcrossUpdate: [String: String] = [:]

    /// The app's own environment as the update check reads it: this launch's, over what an update carried.
    var appEnvironment: [String: String] { Self.appEnvironment(ProcessInfo.processInfo.environment, carried: carriedAcrossUpdate) }

    static func appEnvironment(_ own: [String: String], carried: [String: String]) -> [String: String] {
        carried.filter { InAppUpdate.carriedNames.contains($0.key) }.merging(own) { $1 }
    }

    /// The app's own environment decides, and the menu item cannot change what the backend is told.
    var updateCheckSetByEnvironment: Bool { appEnvironment["UPDATE_CHECK"] != nil }

    /// The running backend was told otherwise than it would be now: restartBackend applies the choice.
    var updateCheckChanged: Bool {
        let now = Self.updateCheck(checksDaily: checksForUpdatesDaily, inherited: appEnvironment,
                                   managed: managedSettings().backendEnvironment)
        lock.lock(); defer { lock.unlock() }
        return backend != nil && now != backendUpdateCheck
    }

    /// Calls `changed` when the choice changes, from the menu or a `defaults write`. KVO delivers another
    /// process's change only to a running run loop, the window's; `--headless` reads the choice at start.
    func observeUpdateCheckChoice(_ changed: @escaping @Sendable () -> Void) {
        choiceObservation = UserDefaults.standard.observe(\.CheckForUpdatesDaily) { _, _ in changed() }
    }

    /// Stops the backend, if it still runs, and starts it again on its port, told what the choice now says. Postgres
    /// keeps running. For a change to Check for Updates Daily while the app runs, so off asks nothing from then on, and
    /// after a crash.
    /// The new backend gets a new identity, and the same wait for it: the old one is one /api/health told anyone who asked.
    func restartBackend() throws {
        lock.lock()
        let old = backend, secrets = self.secrets, port = self.port
        if let old { outgoing = old }
        backend = nil
        lock.unlock()
        guard let secrets, let port else { throw ShellFailure("The backend never started, so it cannot be restarted.") }
        try? FileManager.default.removeItem(at: runDir.appendingPathComponent("mcp.json"))
        if let old, old.isRunning {
            log.info("restarting the backend (PID \(old.processIdentifier)) for Check for Updates Daily or a configuration "
                + "profile's \(ManagedSettings.updateAuthority), with what each says now")
            old.terminate()
            if !waitForExit(old, seconds: 15) {
                log.error("the backend did not stop within 15 s; killing it")
                kill(old.processIdentifier, SIGKILL)
                _ = waitForExit(old, seconds: 5)
            }
        }
        lock.lock()
        if outgoing?.isRunning == false { outgoing = nil }  // one SIGKILL has not ended yet stays for stop()
        lock.unlock()
        let backend = try startBackend(port: port, secrets: secrets)
        try waitUntilHealthy(port: port, backend: backend)
        try publishMCPRuntime(port: port, instanceID: backend.instanceID)
        log.info("backend restarted, healthy at http://127.0.0.1:\(port)/")
    }

    // MARK: - stop

    /// The backend first (it holds connections), along with one a restart is still replacing, then Postgres with
    /// pg_ctl's fast shutdown. Safe to call more than once, from any thread, and before start() has finished.
    func stop() {
        lock.lock()
        stopping = true
        let backends = [backend, outgoing].compactMap { $0 }
        let postgres = self.postgres, tool = self.tool, ownsData = instanceLock >= 0
        lock.unlock()
        if ownsData { try? FileManager.default.removeItem(at: runDir.appendingPathComponent("mcp.json")) }
        // A first launch cut short. initdb answers SIGTERM by removing what it built once its
        // current step is done; a single-user postgres just exits.
        if let tool, tool.isRunning {
            log.info("stopping \(tool.executableURL?.lastPathComponent ?? "a tool") (PID \(tool.processIdentifier)), first launch unfinished")
            tool.terminate()
            if !waitForExit(tool, seconds: 15) {
                log.error("it did not stop within 15 s; killing it")
                kill(tool.processIdentifier, SIGKILL)
                _ = waitForExit(tool, seconds: 5)
            }
        }
        // Each is asked before any is waited for, and they share one 15 s and one 5 s: in turn, two could take a quit
        // past the 35 s LoonInspect-Uninstall gives it.
        let running = backends.filter(\.isRunning)
        for backend in running {
            log.info("stopping the backend (PID \(backend.processIdentifier))")
            backend.terminate()
        }
        let deadline = Date().addingTimeInterval(15)
        for backend in running where !waitForExit(backend, seconds: deadline.timeIntervalSinceNow) {
            log.error("the backend did not stop within 15 s; killing it")
            kill(backend.processIdentifier, SIGKILL)
        }
        for backend in running { _ = waitForExit(backend, seconds: deadline.timeIntervalSinceNow + 5) }
        // Without the instance lock this process never touched the database, and must not now.
        if ownsData {
            if postgres?.isRunning == true
                || FileManager.default.fileExists(atPath: pgdata.appendingPathComponent("postmaster.pid").path) {
                do { try stopPostgresCleanly() } catch { log.error("\(error)") }
            }
            if let postgres, postgres.isRunning {
                log.error("postgres is still running after pg_ctl stop; sending it SIGQUIT")
                kill(postgres.processIdentifier, SIGQUIT)
                _ = waitForExit(postgres, seconds: 10)
            }
            try? FileManager.default.removeItem(at: runDir.appendingPathComponent("port"))
            if FileManager.default.fileExists(atPath: unfinishedPgdata.path) {
                try? FileManager.default.removeItem(at: unfinishedPgdata)
                log.info("removed the unfinished \(unfinishedPgdata.lastPathComponent); the next launch starts the first launch over")
            }
        }
        lock.lock()
        if instanceLock >= 0 { close(instanceLock); instanceLock = -1 }
        if listener >= 0 { close(listener); listener = -1 }
        lock.unlock()
        log.info("stopped")
    }

    private func stopPostgresCleanly() throws {
        let result = try runTool(bin("pg_ctl"), ["stop", "-D", pgdata.path, "-m", "fast", "-w", "-t", "30"], environment: baseEnvironment)
        log.info("pg_ctl stop -m fast: exit \(result.status) \(result.stdout.trimmingCharacters(in: .whitespacesAndNewlines))")
        if result.status != 0 && !result.stderr.contains("does not exist") {
            throw ShellFailure("pg_ctl stop failed (exit \(result.status)): \(result.stderr)")
        }
    }

    private func waitForExit(_ process: Process, seconds: Double) -> Bool {
        let deadline = Date().addingTimeInterval(seconds)
        while process.isRunning && Date() < deadline { usleep(50_000) }
        return !process.isRunning
    }

    // MARK: - for the window

    /// The first-run claim token this backend logged, if it logged one: app.core.bootstrap
    /// writes it to the log because whoever can read the log may claim the instance, and
    /// whoever runs this app can. Read from this session's part of backend.log only, since a
    /// restart mints a new token; the window hands it to its own page and nowhere else.
    func claimToken() -> String? {
        let url = logDir.appendingPathComponent("backend.log")
        guard let handle = try? FileHandle(forReadingFrom: url) else { return nil }
        defer { try? handle.close() }
        try? handle.seek(toOffset: backendLogStart)
        guard let data = try? handle.readToEnd() else { return nil }
        for line in String(decoding: data, as: UTF8.self).split(separator: "\n").reversed() where line.contains("claim token") {
            let message = (try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any])?["message"] as? String
            if let token = (message ?? String(line)).components(separatedBy: ": ").last?
                .trimmingCharacters(in: .whitespacesAndNewlines), !token.isEmpty, !token.contains(" ") {
                return token
            }
        }
        return nil
    }

    /// The log's last lines, after `from` where one is given, for the window and shell.log: a claim token's line is left out.
    static func tail(_ url: URL, lines: Int = 12, from start: UInt64 = 0) -> String {
        guard let handle = try? FileHandle(forReadingFrom: url), let end = try? handle.seekToEnd() else { return "(no log yet)" }
        defer { try? handle.close() }
        // Of a longer part, what follows the first line break in its last 64 KB and the byte before them: whole lines only.
        let from = min(start, end), cut = end - from > 65_536
        try? handle.seek(toOffset: cut ? end - 65_537 : from)
        return String(decoding: (try? handle.readToEnd()) ?? Data(), as: UTF8.self)
            .split(separator: "\n", omittingEmptySubsequences: false).dropFirst(cut ? 1 : 0)
            .filter { !$0.contains("claim token") }.suffix(lines).joined(separator: "\n")
    }
}

extension UserDefaults {
    /// Supervisor.updateCheckKey as a key path KVO observes: the property's name is the key.
    @objc dynamic var CheckForUpdatesDaily: Bool { bool(forKey: Supervisor.updateCheckKey) }
    /// ManagedSettings.updateAuthority, the same way: a profile's value is the one this domain answers with.
    @objc dynamic var UpdateAuthority: String? { string(forKey: ManagedSettings.updateAuthority) }
}
