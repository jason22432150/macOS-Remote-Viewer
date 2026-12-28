import Foundation
import Darwin

/// Samples monotonic active-transfer progress, never staging-copy time.
public struct FileTransferRate: Sendable {
    public enum Status: Equatable, Sendable {
        case measuring, rate(Double), waiting
    }

    private var sampleTime: TimeInterval
    private var sampleBytes: Int64 = 0
    private var latestBytes: Int64 = 0
    private var lastProgress: TimeInterval
    private var bytesPerSecond: Double?

    public init(startedAt: TimeInterval) {
        sampleTime = startedAt
        lastProgress = startedAt
    }

    public mutating func record(sent: Int64, at now: TimeInterval) {
        guard sent > latestBytes, now >= lastProgress else { return }
        latestBytes = sent
        lastProgress = now
        let elapsed = now - sampleTime
        guard elapsed >= 1 else { return }
        bytesPerSecond = Double(sent - sampleBytes) / elapsed
        sampleBytes = sent
        sampleTime = now
    }

    public func status(at now: TimeInterval) -> Status {
        if now - lastProgress >= 5 { return .waiting }
        if let bytesPerSecond { return .rate(bytesPerSecond) }
        return .measuring
    }
}

public enum FileDropPolicy: Equatable, Sendable {
    case connections([URL])
    case files([URL])
    case invalid

    public static func classify(_ urls: [URL]) -> Self {
        guard !urls.isEmpty, urls.count <= 32, urls.allSatisfy({ $0.isFileURL }) else { return .invalid }
        let connections = urls.filter { $0.pathExtension.lowercased() == "vv" }
        if connections.count == urls.count { return .connections(urls) }
        return connections.isEmpty ? .files(urls) : .invalid
    }
}

/// Identity captured before showing the confirmation. Reject path substitution
/// (including a regular-file replacement) between selection and snapshot.
public struct FileTransferSource: Sendable {
    public let url: URL
    fileprivate let device: dev_t
    fileprivate let inode: ino_t
    fileprivate let size: Int64
    fileprivate let mtime: Int64
    fileprivate let mtimeNS: Int64
    fileprivate let ctime: Int64
    fileprivate let ctimeNS: Int64

    fileprivate init(url: URL, info: stat) {
        self.url = url
        device = info.st_dev
        inode = info.st_ino
        size = Int64(info.st_size)
        mtime = Int64(info.st_mtimespec.tv_sec)
        mtimeNS = Int64(info.st_mtimespec.tv_nsec)
        ctime = Int64(info.st_ctimespec.tv_sec)
        ctimeNS = Int64(info.st_ctimespec.tv_nsec)
    }
    fileprivate func matches(_ info: stat) -> Bool {
        device == info.st_dev && inode == info.st_ino && size == Int64(info.st_size) &&
        mtime == Int64(info.st_mtimespec.tv_sec) && mtimeNS == Int64(info.st_mtimespec.tv_nsec) &&
        ctime == Int64(info.st_ctimespec.tv_sec) && ctimeNS == Int64(info.st_ctimespec.tv_nsec)
    }
}

/// A transfer uses private snapshots, not late reopens of user-selected paths.
public struct FileTransferBatch: Sendable {
    public let directory: URL
    public let urls: [URL]
    public let bytes: Int64
    public static let maxBytes: Int64 = 8 * 1024 * 1024 * 1024

    public enum StagingError: Error { case invalid, unreadable, tooLarge, changed }

    public static func inspect(_ urls: [URL]) throws -> [FileTransferSource] {
        guard case .files = FileDropPolicy.classify(urls) else { throw StagingError.invalid }
        var total: Int64 = 0
        return try urls.map { url in
            let accessed = url.startAccessingSecurityScopedResource()
            defer { if accessed { url.stopAccessingSecurityScopedResource() } }
            var info = stat()
            guard lstat(url.path, &info) == 0,
                  (info.st_mode & mode_t(S_IFMT)) == mode_t(S_IFREG),
                  info.st_size >= 0 else { throw StagingError.invalid }
            let size = Int64(info.st_size)
            guard size <= maxBytes - total else { throw StagingError.tooLarge }
            total += size
            return FileTransferSource(url: url, info: info)
        }
    }

    public static func stage(_ urls: [URL]) throws -> Self { try stage(inspect(urls)) }

    public static func stage(_ sources: [FileTransferSource]) throws -> Self {
        guard case .files = FileDropPolicy.classify(sources.map(\.url)) else { throw StagingError.invalid }
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("mrv-transfer-" + UUID().uuidString)
        guard mkdir(root.path, 0o700) == 0 else { throw StagingError.unreadable }
        var keep = false
        defer { if !keep { try? FileManager.default.removeItem(at: root) } }
        var result: [URL] = []
        var total: Int64 = 0
        for (index, source) in sources.enumerated() {
            let url = source.url
            try Task.checkCancellation()
            let accessed = url.startAccessingSecurityScopedResource()
            defer { if accessed { url.stopAccessingSecurityScopedResource() } }
            let name = url.lastPathComponent
            guard !name.isEmpty, name != ".", name != "..", !name.contains("/"), !name.contains("\\"),
                  !name.utf8.contains(0) else { throw StagingError.invalid }
            let input = Darwin.open(url.path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC)
            guard input >= 0 else { throw StagingError.unreadable }
            defer { Darwin.close(input) }
            var before = stat()
            guard fstat(input, &before) == 0, (before.st_mode & mode_t(S_IFMT)) == mode_t(S_IFREG),
                  before.st_size >= 0 else { throw StagingError.invalid }
            guard source.matches(before) else { throw StagingError.changed }
            let size = Int64(before.st_size)
            guard size <= maxBytes - total else { throw StagingError.tooLarge }
            let itemDir = root.appendingPathComponent(String(index))
            guard mkdir(itemDir.path, 0o700) == 0 else { throw StagingError.unreadable }
            let target = itemDir.appendingPathComponent(name)
            let output = Darwin.open(target.path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0o600)
            guard output >= 0 else { throw StagingError.unreadable }
            defer { Darwin.close(output) }
            var buffer = [UInt8](repeating: 0, count: 1024 * 1024)
            var copied: Int64 = 0
            while copied < size {
                try Task.checkCancellation()
                let count = Int(min(Int64(buffer.count), size - copied))
                let n = buffer.withUnsafeMutableBytes { Darwin.read(input, $0.baseAddress, count) }
                if n < 0 && errno == EINTR { continue }
                guard n > 0 else { throw StagingError.changed }
                var offset = 0
                while offset < n {
                    let written = buffer.withUnsafeBytes { Darwin.write(output, $0.baseAddress!.advanced(by: offset), n - offset) }
                    if written < 0 && errno == EINTR { continue }
                    guard written > 0 else { throw StagingError.unreadable }
                    offset += written
                }
                copied += Int64(n)
            }
            var after = stat()
            guard fstat(input, &after) == 0, before.st_size == after.st_size,
                  before.st_mtimespec.tv_sec == after.st_mtimespec.tv_sec,
                  before.st_mtimespec.tv_nsec == after.st_mtimespec.tv_nsec,
                  before.st_ctimespec.tv_sec == after.st_ctimespec.tv_sec,
                  before.st_ctimespec.tv_nsec == after.st_ctimespec.tv_nsec else { throw StagingError.changed }
            total += size
            result.append(target)
        }
        try Task.checkCancellation()
        keep = true
        return Self(directory: root, urls: result, bytes: total)
    }

    public func cleanup() { try? FileManager.default.removeItem(at: directory) }
}
