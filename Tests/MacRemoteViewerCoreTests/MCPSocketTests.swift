import Darwin
import Foundation
import XCTest
@testable import MacRemoteViewerCore

final class MCPSocketTests: XCTestCase {

    func testLiveSocketRefreshAndRevocation() throws {
        let dir = "/private/tmp/mrv-\(UUID().uuidString.prefix(8))"
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let endpoint = MCPSocketEndpoint(directory: dir)
        let publisher = try MCPDiagnosticsSocket(endpoint: endpoint)
        var journal = MCPDiagnosticsJournal()
        let id = UUID()
        journal.update([.init(id: id, phase: .connecting)], at: MCPDiagnosticsSnapshot.now)
        publisher.publish(journal.snapshot(at: MCPDiagnosticsSnapshot.now))
        XCTAssertEqual(endpoint.read()?.sessions.first?.id, id)
        XCTAssertThrowsError(try MCPDiagnosticsSocket(endpoint: endpoint))
        journal.update([.init(id: id, phase: .connected)], at: MCPDiagnosticsSnapshot.now)
        publisher.publish(journal.snapshot(at: MCPDiagnosticsSnapshot.now))
        XCTAssertEqual(endpoint.read()?.sessions.first?.phase, .connected)
        publisher.stop()
        XCTAssertNil(endpoint.read())
        let again = try MCPDiagnosticsSocket(endpoint: endpoint)
        XCTAssertNil(endpoint.read())
        again.stop()
    }

    func testTransportRefusesAStaleSnapshotEvenWhenPublisherIsLive() throws {
        let dir = "/private/tmp/mrv-stale-" + UUID().uuidString.prefix(8)
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let endpoint = MCPSocketEndpoint(directory: dir)
        let publisher = try MCPDiagnosticsSocket(endpoint: endpoint)
        defer { publisher.stop() }
        let now = MCPDiagnosticsSnapshot.now
        var state = MCPDiagnosticsJournal()
        state.update([.init(id: UUID(), phase: .connected)], at: now - 3_001)
        publisher.publish(state.snapshot(at: now - 3_001))
        XCTAssertNil(endpoint.read())
    }

    func testRejectsFIFOUnsafePermissionsAndSymlinks() throws {
        let dir = "/private/tmp/mrv-\(UUID().uuidString.prefix(8))"
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let endpoint = MCPSocketEndpoint(directory: dir)
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: false,
                                                attributes: [.posixPermissions: 0o700])
        XCTAssertEqual(mkfifo(endpoint.path, 0o600), 0)
        XCTAssertNil(endpoint.read())
        XCTAssertThrowsError(try MCPDiagnosticsSocket(endpoint: endpoint))
        XCTAssertEqual(unlink(endpoint.path), 0)
        XCTAssertEqual(symlink("/dev/null", endpoint.path), 0)
        XCTAssertNil(endpoint.read())
        XCTAssertThrowsError(try MCPDiagnosticsSocket(endpoint: endpoint))
        XCTAssertEqual(unlink(endpoint.path), 0)
        XCTAssertEqual(chmod(dir, 0o755), 0)
        XCTAssertNil(endpoint.read())
        XCTAssertThrowsError(try MCPDiagnosticsSocket(endpoint: endpoint))
    }
}
