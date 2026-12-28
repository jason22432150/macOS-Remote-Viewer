import Foundation
import Observation

/// Confirmation always refers to the session at the moment of drop, not a later tab.
struct TransferConfirmation: Identifiable {
    let id = UUID()
    let session: SessionController
    let generation: UUID
    let sources: [FileTransferSource]
    var files: [URL] { sources.map(\.url) }
    let title: String
}

/// NSItemProvider callbacks may arrive concurrently and out of order. Start every
/// load during the drop event, not after an asynchronous user-interface turn.
final class DropURLCollector: @unchecked Sendable {
    private let lock = NSLock()
    private var values: [URL?]
    private var received: Set<Int> = []
    private let completion: @Sendable ([URL]?) -> Void
    init(count: Int, completion: @escaping @Sendable ([URL]?) -> Void) {
        self.values = Array(repeating: nil, count: count)
        self.completion = completion
    }
    func receive(_ url: URL?, at index: Int) {
        lock.lock()
        guard values.indices.contains(index), received.insert(index).inserted else { lock.unlock(); return }
        values[index] = url
        guard received.count == values.count else { lock.unlock(); return }
        let result = values.compactMap { $0 }
        let success = result.count == values.count
        lock.unlock()
        completion(success ? result : nil)
    }
}

@MainActor
@Observable
final class FileTransferJob {
    enum Phase: Equatable { case idle, preparing, sending, cancelling, succeeded, failed, cancelled }
    private(set) var phase: Phase = .idle
    private(set) var title = ""
    private(set) var sent: Int64 = 0
    private(set) var total: Int64 = 0
    private(set) var count = 0
    private var rate = FileTransferRate(startedAt: 0)
    private var target: SessionController?
    private var generation: UUID?
    var targetIsConnected: Bool {
        guard let target else { return false }
        return target.state == .connected && target.connectionGeneration == generation
    }
    @ObservationIgnored private var stageTask: Task<FileTransferBatch, Error>?
    @ObservationIgnored private var cancelNative: (@MainActor () -> Void)?
    @ObservationIgnored private var token = UUID()
    var busy: Bool { phase == .preparing || phase == .sending || phase == .cancelling }
    var fraction: Double { total > 0 ? min(1, max(0, Double(sent) / Double(total))) : 0 }
    var rateStatus: FileTransferRate.Status { rate.status(at: ProcessInfo.processInfo.systemUptime) }

    func start(_ request: TransferConfirmation) {
        guard !busy, request.session.state == .connected, request.session.connectionGeneration == request.generation else { return }
        token = UUID()
        let id = token
        target = request.session
        generation = request.generation
        title = request.title
        count = request.files.count
        sent = 0
        total = 0
        phase = .preparing
        let sources = request.sources
        let task = Task.detached(priority: .utility) { try FileTransferBatch.stage(sources) }
        stageTask = task
        Task { @MainActor [weak self] in
            do {
                let batch = try await task.value
                guard let self, self.token == id else { batch.cleanup(); return }
                self.stageTask = nil
                guard self.phase != .cancelling else { batch.cleanup(); self.phase = .cancelled; return }
                self.total = batch.bytes
                self.rate = FileTransferRate(startedAt: ProcessInfo.processInfo.systemUptime)
                self.phase = .sending
                // Retain snapshot through the native completion, even if the UI goes away.
                let cancel = request.session.transferFiles(batch.urls, generation: request.generation,
                    progress: { [weak self] sent, total in
                        guard let self, self.token == id, self.phase == .sending else { return }
                        self.sent = max(self.sent, sent)
                        self.rate.record(sent: self.sent, at: ProcessInfo.processInfo.systemUptime)
                        if total > 0 { self.total = total }
                    }, completion: { [weak self] result in
                        batch.cleanup()
                        guard let self, self.token == id else { return }
                        self.cancelNative = nil
                        self.phase = result == 0 ? .succeeded : result == 2 ? .cancelled : .failed
                        if result == 0 { self.sent = self.total }
                    })
                if let cancel { self.cancelNative = cancel }
                else { batch.cleanup(); self.phase = .failed }
            } catch {
                guard let self, self.token == id else { return }
                self.stageTask = nil
                self.phase = self.phase == .cancelling ? .cancelled : .failed
            }
        }
    }

    func cancel() {
        guard busy, phase != .cancelling else { return }
        phase = .cancelling
        stageTask?.cancel()
        cancelNative?()
    }

    func clear() {
        guard !busy else { return }
        phase = .idle
        target = nil
        generation = nil
    }
}
