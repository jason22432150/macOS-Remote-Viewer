import Darwin
import Foundation

/// Fixed, same-user local transport; never accepts commands or paths from a client.
struct MCPSocketEndpoint: Sendable {
    static let maxBytes = 32 * 1024
    enum Channel: String, Sendable { case snapshot, operations }
    let directory: String
    var channel: Channel = .snapshot
    var path: String { directory + "/" + channel.rawValue + ".sock" }
    var lockPath: String { directory + (channel == .snapshot ? "/publisher.lock" : "/operations.lock") }
    var uid: uid_t { getuid() }

    static var local: Self { .init(directory: "/private/tmp/mrv-mcp-\(getuid())") }

    func validateDirectory(create: Bool) -> Bool {
        guard geteuid() == uid else { return false }
        if create, mkdir(directory, 0o700) != 0, errno != EEXIST { return false }
        var info = stat()
        return lstat(directory, &info) == 0 && info.st_uid == uid
            && info.st_mode & 0o177777 == (S_IFDIR | 0o700)
    }

    func validateSocket(_ info: inout stat) -> Bool {
        lstat(path, &info) == 0 && info.st_uid == uid && info.st_mode & 0o177777 == (S_IFSOCK | 0o600)
    }

    func withAddress<T>(_ run: (UnsafePointer<sockaddr>, socklen_t) -> T) -> T? {
        var address = sockaddr_un()
        let bytes = Array(path.utf8CString)
        guard bytes.count <= MemoryLayout.size(ofValue: address.sun_path) else { return nil }
        let length = bytes.count + MemoryLayout<sockaddr_un>.offset(of: \.sun_path)!
        address.sun_family = sa_family_t(AF_UNIX)
        address.sun_len = UInt8(length)
        withUnsafeMutableBytes(of: &address.sun_path) { $0.copyBytes(from: bytes.map(UInt8.init(bitPattern:))) }
        return withUnsafePointer(to: address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { run($0, socklen_t(length)) }
        }
    }

    private enum StartError: Error { case unavailable }
    struct Listener: Sendable { let fd: Int32; let lock: Int32; let inode: ino_t }

    func bindListener() throws -> Listener {
        guard validateDirectory(create: true) else { throw StartError.unavailable }
        let lock = open(lockPath, O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK, 0o600)
        guard lock >= 0 else { throw StartError.unavailable }
        var locked = false
        defer { if !locked { close(lock) } }
        var info = stat()
        guard fstat(lock, &info) == 0, info.st_uid == uid, info.st_nlink == 1,
              info.st_mode & 0o177777 == (S_IFREG | 0o600), flock(lock, LOCK_EX | LOCK_NB) == 0 else {
            throw StartError.unavailable
        }
        // Only a previous publisher's verified socket can be replaced, and only
        // while this process owns the exclusive lock.
        if lstat(path, &info) == 0 {
            guard validateSocket(&info), unlink(path) == 0 else { throw StartError.unavailable }
        } else if errno != ENOENT { throw StartError.unavailable }

        let fd = makeSocket()
        guard fd >= 0 else { throw StartError.unavailable }
        var active = false
        defer { if !active { close(fd) } }
        guard withAddress({ bind(fd, $0, $1) }) == 0 else { throw StartError.unavailable }
        guard chmod(path, 0o600) == 0, validateSocket(&info), listen(fd, 8) == 0 else {
            unlink(path)
            throw StartError.unavailable
        }
        locked = true
        active = true
        return .init(fd: fd, lock: lock, inode: info.st_ino)
    }

    func withdraw(_ listener: Listener) {
        var info = stat()
        if validateSocket(&info), info.st_ino == listener.inode { unlink(path) }
        close(listener.lock)
    }

    func connectPeer(deadline: UInt64) -> Int32? {
        var original = stat(), current = stat()
        guard validateDirectory(create: false), validateSocket(&original) else { return nil }
        let fd = makeSocket()
        guard fd >= 0 else { return nil }
        var valid = false
        defer { if !valid { close(fd) } }
        guard let connected = withAddress({ connect(fd, $0, $1) }) else { return nil }
        if connected != 0 {
            guard errno == EINPROGRESS, waitFor(fd, mode: Int16(POLLOUT), deadline: deadline) else { return nil }
            var status: Int32 = 0
            var count = socklen_t(MemoryLayout<Int32>.size)
            guard getsockopt(fd, SOL_SOCKET, SO_ERROR, &status, &count) == 0, status == 0 else { return nil }
        }
        guard ownedPeer(fd), validateSocket(&current), current.st_ino == original.st_ino,
              current.st_dev == original.st_dev else { return nil }
        valid = true
        return fd
    }

    func read() -> MCPDiagnosticsSnapshot? {
        let deadline = MCPDiagnosticsSnapshot.now + 450
        guard let fd = connectPeer(deadline: deadline) else { return nil }
        defer { close(fd) }
        var data = Data()
        var bytes = [UInt8](repeating: 0, count: 4096)
        while waitFor(fd, mode: Int16(POLLIN), deadline: deadline) {
            let count = recv(fd, &bytes, bytes.count, 0)
            if count == 0 {
                guard let payload = try? JSONDecoder().decode(MCPDiagnosticsSnapshot.self, from: data),
                      payload.isValid(at: MCPDiagnosticsSnapshot.now) else { return nil }
                return payload
            }
            if count < 0 {
                if errno == EAGAIN || errno == EINTR { continue }
                return nil
            }
            guard data.count + count <= Self.maxBytes else { return nil }
            data.append(contentsOf: bytes.prefix(count))
        }
        return nil
    }

    func ownedPeer(_ fd: Int32) -> Bool {
        var peer: uid_t = 0
        var group: gid_t = 0
        return getpeereid(fd, &peer, &group) == 0 && peer == uid
    }

    fileprivate func makeSocket() -> Int32 {
        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { return -1 }
        guard Self.configure(fd) else { close(fd); return -1 }
        return fd
    }

    static func configure(_ fd: Int32) -> Bool {
        var yes: Int32 = 1
        return fcntl(fd, F_SETFL, O_NONBLOCK) != -1 && fcntl(fd, F_SETFD, FD_CLOEXEC) != -1
            && setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, socklen_t(MemoryLayout<Int32>.size)) == 0
    }

    func waitFor(_ fd: Int32, mode: Int16, deadline: UInt64) -> Bool {
        while MCPDiagnosticsSnapshot.now < deadline {
            var state = pollfd(fd: fd, events: mode, revents: 0)
            let remaining = Int32(deadline - min(deadline, MCPDiagnosticsSnapshot.now))
            let result = poll(&state, 1, remaining)
            if result < 0, errno == EINTR { continue }
            return result > 0 && (state.revents & (mode | Int16(POLLHUP))) != 0
        }
        return false
    }
}

/// The bounded state is copied from the App. An AF_UNIX peer gets one reply,
/// after which the connection closes; the server never reads peer bytes.
final class MCPDiagnosticsSocket: @unchecked Sendable {
    private let endpoint: MCPSocketEndpoint
    private let queue = DispatchQueue(label: "mrv-mcp-publisher")
    private let queueKey = DispatchSpecificKey<UInt8>()
    private let snapshotLock = NSLock()
    private var snapshot: (bytes: Data, at: UInt64)?
    private var source: DispatchSourceRead?
    private var binding: MCPSocketEndpoint.Listener?

    init(endpoint: MCPSocketEndpoint = .local) throws {
        self.endpoint = endpoint
        queue.setSpecific(key: queueKey, value: 1)
        let binding = try endpoint.bindListener()
        self.binding = binding
        let fd = binding.fd
        let source = DispatchSource.makeReadSource(fileDescriptor: fd, queue: queue)
        source.setEventHandler { [weak self] in
            guard let self else { return }
            self.serve(listener: fd)
        }
        source.setCancelHandler { _ = close(fd) }
        self.source = source
        source.resume()
    }

    deinit { stop() }

    func publish(_ sample: MCPDiagnosticsSnapshot) {
        let bytes = try? JSONEncoder().encode(sample)
        snapshotLock.withLock {
            if let bytes, bytes.count <= MCPSocketEndpoint.maxBytes {
                snapshot = (bytes, sample.capturedAt)
            } else {
                snapshot = nil
            }
        }
    }

    func stop() {
        snapshotLock.withLock { snapshot = nil }
        // Deinit can also occur when the queue relinquishes its weak-self handler.
        if DispatchQueue.getSpecific(key: queueKey) != nil { stopOnQueue() }
        else { queue.sync { stopOnQueue() } }
    }

    private func stopOnQueue() {
        source?.cancel()
        source = nil
        if let binding { endpoint.withdraw(binding) }
        binding = nil
    }

    private func serve(listener: Int32) {
        for _ in 0..<8 {
            let fd = accept(listener, nil, nil)
            guard fd >= 0 else { return }
            defer { close(fd) }
            guard MCPSocketEndpoint.configure(fd), endpoint.ownedPeer(fd) else { continue }
            var bufferSize: Int32 = Int32(MCPSocketEndpoint.maxBytes * 2)
            _ = setsockopt(fd, SOL_SOCKET, SO_SNDBUF, &bufferSize, socklen_t(MemoryLayout<Int32>.size))
            snapshotLock.withLock {
                let now = MCPDiagnosticsSnapshot.now
                guard let snapshot, now >= snapshot.at, now - snapshot.at <= 3_000 else { return }
                snapshot.bytes.withUnsafeBytes { bytes in
                    guard let base = bytes.baseAddress else { return }
                    var sent = 0
                    while sent < bytes.count {
                        let result = send(fd, base.advanced(by: sent), bytes.count - sent, 0)
                        guard result > 0 else { return }
                        sent += result
                    }
                }
            }
        }
    }
}
