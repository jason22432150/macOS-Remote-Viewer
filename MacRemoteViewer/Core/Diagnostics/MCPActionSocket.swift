import Darwin
import Foundation

/// Cancels a single outbound invocation without owning/closing the worker's fd.
final class MCPActionCancellation: @unchecked Sendable {
    private let lock = NSLock()
    private var client: Int32?
    private var revoked = false
    var isCancelled: Bool { lock.withLock { revoked } }

    func register(_ fd: Int32) -> Bool {
        lock.withLock {
            guard !revoked else { return false }
            client = fd
            return true
        }
    }

    func detach() { lock.withLock { client = nil } }

    func cancel() {
        lock.withLock {
            revoked = true
            if let client { _ = shutdown(client, SHUT_RDWR) }
        }
    }
}

/// Internal one-shot commit capability. Never serialized or constructed from a
/// request field. The App tests it again immediately before local mutation.
final class MCPActionLease: @unchecked Sendable {
    private let lock = NSLock()
    let fd: Int32
    let expiresAt: UInt64
    private let responseReady = DispatchSemaphore(value: 0)
    private var response: MCPActionOutcome?
    private var open = true
    private var revoked: (@Sendable () -> Void)?

    init(fd: Int32, expiresAt: UInt64 = MCPDiagnosticsSnapshot.now + 18_600) {
        self.fd = fd
        self.expiresAt = expiresAt
    }

    func onRevoked(_ callback: @escaping @Sendable () -> Void) {
        let immediately = lock.withLock {
            guard open else { return true }
            revoked = callback
            return false
        }
        if immediately { callback() }
    }

    @discardableResult
    func useIfLive(_ body: () -> Void) -> Bool {
        lock.withLock {
            guard open, response == nil, MCPDiagnosticsSnapshot.now < expiresAt, peerStillWaiting() else { return false }
            body()
            return true
        }
    }

    private func peerStillWaiting() -> Bool {
        var byte: UInt8 = 0
        // No further bytes are permitted from the client after the one frame.
        let result = recv(fd, &byte, 1, MSG_PEEK | MSG_DONTWAIT)
        return result < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)
    }

    func respond(_ outcome: MCPActionOutcome) {
        lock.withLock {
            guard open, response == nil else { return }
            response = outcome
            responseReady.signal()
        }
    }

    func waitForOutcome() -> MCPActionOutcome? {
        while MCPDiagnosticsSnapshot.now < expiresAt {
            guard lock.withLock({ open && peerStillWaiting() }) else { return nil }
            if responseReady.wait(timeout: .now() + .milliseconds(75)) == .success {
                return lock.withLock { open ? response : nil }
            }
        }
        return nil
    }

    func revoke() {
        let callback = lock.withLock {
            guard open else { return nil as (@Sendable () -> Void)? }
            open = false
            _ = shutdown(fd, SHUT_RDWR)
            responseReady.signal()
            defer { revoked = nil }
            return revoked
        }
        callback?()
    }

    /// Worker owns close. The monitor and stop path cannot race fd reuse.
    func closeAfterServing(delivered: Bool) {
        if !delivered { revoke() }
        lock.withLock {
            open = false
            revoked = nil
            _ = close(fd)
        }
    }
}

struct MCPActionClient: Sendable {
    var endpoint: MCPSocketEndpoint = .init(directory: MCPSocketEndpoint.local.directory, channel: .operations)

    func invoke(_ request: MCPActionRequest, cancellation: MCPActionCancellation) -> MCPActionOutcome {
        guard request.isValid else { return .init(code: .invalidRequest) }
        if cancellation.isCancelled { return .init(code: .cancelled) }
        guard let fd = endpoint.connectPeer(deadline: MCPDiagnosticsSnapshot.now + 450) else {
            return .init(code: .operationsUnavailable)
        }
        defer { cancellation.detach(); close(fd) }
        guard cancellation.register(fd) else { return .init(code: .cancelled) }
        let deadline = MCPDiagnosticsSnapshot.now + 18_800
        guard MCPActionWire.send(request, fd: fd),
              let data = MCPActionWire.readFrame(fd: fd, endpoint: endpoint, deadline: deadline),
              let outcome = try? JSONDecoder().decode(MCPActionOutcome.self, from: data) else {
            return .init(code: cancellation.isCancelled ? .cancelled : .expired)
        }
        return cancellation.isCancelled ? .init(code: .cancelled) : outcome
    }
}

private enum MCPActionWire {
    static let maximumFrame = 1024

    static func readFrame(fd: Int32, endpoint: MCPSocketEndpoint, deadline: UInt64) -> Data? {
        var frame = Data()
        var bytes = [UInt8](repeating: 0, count: maximumFrame + 1)
        while endpoint.waitFor(fd, mode: Int16(POLLIN), deadline: deadline) {
            let count = recv(fd, &bytes, bytes.count, 0)
            if count < 0 && (errno == EAGAIN || errno == EINTR) { continue }
            guard count > 0, frame.count + count <= maximumFrame + 1 else { return nil }
            frame.append(contentsOf: bytes.prefix(count))
            if let delimiter = frame.firstIndex(of: 10) {
                guard delimiter == frame.count - 1 else { return nil }
                return Data(frame.dropLast())
            }
        }
        return nil
    }

    static func send<T: Encodable>(_ value: T, fd: Int32) -> Bool {
        guard var frame = try? JSONEncoder().encode(value), frame.count <= maximumFrame else { return false }
        frame.append(10)
        return frame.withUnsafeBytes { bytes in
            guard let base = bytes.baseAddress else { return false }
            var position = 0
            while position < bytes.count {
                let n = Darwin.send(fd, base.advanced(by: position), bytes.count - position, 0)
                if n < 0 && errno == EINTR { continue }
                guard n > 0 else { return false }
                position += n
            }
            return true
        }
    }

    static func parseRequest(_ bytes: Data) -> MCPActionRequest? {
        guard let fields = (try? JSONSerialization.jsonObject(with: bytes)) as? [String: Any],
              Set(fields.keys).isSubset(of: ["kind", "requestID", "sessionID", "mode", "width", "height"]),
              let request = try? JSONDecoder().decode(MCPActionRequest.self, from: bytes),
              request.isValid else { return nil }
        return request
    }
}

/// Separate listener for operation requests. Leave it unbound unless the App
/// owner explicitly turns on operations. Queue work never blocks AppKit.
final class MCPActionSocket: @unchecked Sendable {
    typealias Handler = @Sendable (MCPActionRequest, MCPActionLease) -> Void
    private let endpoint: MCPSocketEndpoint
    private let handler: Handler
    private let queue = DispatchQueue(label: "mrv-mcp-actions-listener")
    private let worker = DispatchQueue(label: "mrv-mcp-actions-worker")
    private let queueKey = DispatchSpecificKey<UInt8>()
    private var source: DispatchSourceRead?
    private var binding: MCPSocketEndpoint.Listener?
    private var active: MCPActionLease?

    init(endpoint: MCPSocketEndpoint = .init(directory: MCPSocketEndpoint.local.directory, channel: .operations),
         handler: @escaping Handler) throws {
        self.endpoint = endpoint
        self.handler = handler
        queue.setSpecific(key: queueKey, value: 1)
        let binding = try endpoint.bindListener()
        self.binding = binding
        let source = DispatchSource.makeReadSource(fileDescriptor: binding.fd, queue: queue)
        source.setEventHandler { [weak self] in self?.acceptOne(binding.fd) }
        source.setCancelHandler { close(binding.fd) }
        self.source = source
        source.resume()
    }

    deinit { stop() }

    func stop() {
        if DispatchQueue.getSpecific(key: queueKey) != nil { stopOnQueue() }
        else { queue.sync { stopOnQueue() } }
    }

    private func stopOnQueue() {
        active?.revoke()
        active = nil
        source?.cancel()
        source = nil
        if let binding { endpoint.withdraw(binding) }
        binding = nil
    }

    private func acceptOne(_ listener: Int32) {
        let fd = accept(listener, nil, nil)
        guard fd >= 0 else { return }
        guard MCPSocketEndpoint.configure(fd), endpoint.ownedPeer(fd) else { close(fd); return }
        guard active == nil else {
            _ = MCPActionWire.send(MCPActionOutcome(code: .busy), fd: fd)
            close(fd)
            return
        }
        let lease = MCPActionLease(fd: fd)
        active = lease
        let endpoint = self.endpoint
        let handler = self.handler
        worker.async { [weak self] in
            defer {
                self?.queue.async { [weak self] in
                    if self?.active === lease { self?.active = nil }
                }
            }
            let fd = lease.fd
            guard let bytes = MCPActionWire.readFrame(fd: fd, endpoint: endpoint, deadline: MCPDiagnosticsSnapshot.now + 600),
                  let request = MCPActionWire.parseRequest(bytes) else {
                lease.closeAfterServing(delivered: MCPActionWire.send(MCPActionOutcome(code: .invalidRequest), fd: fd))
                return
            }
            handler(request, lease)
            let reply = lease.waitForOutcome()
            let delivered = reply.map { MCPActionWire.send($0, fd: fd) } ?? false
            lease.closeAfterServing(delivered: delivered)
        }
    }
}
