import Darwin
import Foundation
import XCTest
@testable import MacRemoteViewerCore

final class MCPActionSocketTests: XCTestCase {
    func testActionIPCBoundsAndRevokesAClientThatLeavesBeforeApproval() throws {
        let directory = "/private/tmp/mrv-action-" + UUID().uuidString.prefix(8)
        defer { try? FileManager.default.removeItem(atPath: directory) }
        let endpoint = MCPSocketEndpoint(directory: directory, channel: .operations)
        let accepted = expectation(description: "App sees the validated request")
        let cancelled = expectation(description: "App sees client gone, no mutation")
        let session = UUID(), request = MCPActionRequest(kind: .disconnect, requestID: UUID(), sessionID: session)
        let server = try MCPActionSocket(endpoint: endpoint) { received, lease in
            XCTAssertEqual(received, request)
            lease.onRevoked {
                XCTAssertFalse(lease.useIfLive { XCTFail("Client is gone") })
                cancelled.fulfill()
            }
            accepted.fulfill()
        }
        defer { server.stop() }
        let cancellation = MCPActionCancellation()
        let returned = expectation(description: "client returns")
        DispatchQueue.global().async {
            let result = MCPActionClient(endpoint: endpoint).invoke(request, cancellation: cancellation)
            XCTAssertEqual(result.code, .cancelled)
            returned.fulfill()
        }
        wait(for: [accepted], timeout: 2)
        cancellation.cancel()
        wait(for: [returned, cancelled], timeout: 2)
    }

    func testExpiredTransportLeasePreventsCommitEvenWhenThePeerIsStillOpen() {
        var endpoints = [Int32](repeating: -1, count: 2)
        XCTAssertEqual(socketpair(AF_UNIX, SOCK_STREAM, 0, &endpoints), 0)
        guard endpoints.allSatisfy({ $0 >= 0 }) else { return }
        let lease = MCPActionLease(fd: endpoints[0], expiresAt: MCPDiagnosticsSnapshot.now)
        defer { lease.closeAfterServing(delivered: true); close(endpoints[1]) }
        XCTAssertFalse(lease.useIfLive { XCTFail("Expired lease must not commit") })
    }

    func testActionIPCRoundTripAndUnavailability() throws {
        let directory = "/private/tmp/mrv-action-" + UUID().uuidString.prefix(8)
        defer { try? FileManager.default.removeItem(atPath: directory) }
        let endpoint = MCPSocketEndpoint(directory: directory, channel: .operations)
        let client = MCPActionClient(endpoint: endpoint)
        let req = MCPActionRequest(kind: .retryResolution, requestID: UUID(), sessionID: UUID())
        XCTAssertEqual(client.invoke(req, cancellation: .init()).code, .operationsUnavailable)
        let server = try MCPActionSocket(endpoint: endpoint) { request, lease in
            XCTAssertEqual(request, req)
            XCTAssertTrue(lease.useIfLive {})
            lease.respond(.init(code: .submitted, requested: .init(width: 1920, height: 1080),
                                reported: .init(width: 1280, height: 720)))
        }
        let result = client.invoke(req, cancellation: .init())
        XCTAssertEqual(result.code, .submitted)
        XCTAssertEqual(result.requested?.width, 1920)
        XCTAssertEqual(result.reported?.width, 1280)
        server.stop()
        XCTAssertEqual(client.invoke(req, cancellation: .init()).code, .operationsUnavailable)
    }
}
