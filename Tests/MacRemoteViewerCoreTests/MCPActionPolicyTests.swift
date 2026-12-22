import Foundation
import XCTest
@testable import MacRemoteViewerCore

final class MCPActionPolicyTests: XCTestCase {
    private let session = UUID()
    private func request(_ kind: MCPActionKind, id: UUID = UUID(), target: UUID? = nil,
                         mode: MCPResolutionMode? = nil, width: Int? = nil, height: Int? = nil) -> MCPActionRequest {
        .init(kind: kind, requestID: id, sessionID: target ?? session, mode: mode, width: width, height: height)
    }
    private func context(phase: MCPSessionObservation.Phase = .connected, enabled: Bool = true,
                         foreground: Bool = true, target: UUID? = nil) -> MCPActionContext {
        .init(enabled: enabled, foreground: foreground, selectedID: target ?? session, phase: phase)
    }

    func testDisabledBackgroundAndWrongGenerationDoNotAct() {
        var gate = MCPActionGate()
        let retry = request(.retryResolution)
        XCTAssertEqual(gate.begin(retry, in: context(enabled: false), now: 100), .deny(.operationsUnavailable))
        XCTAssertEqual(gate.begin(retry, in: context(foreground: false), now: 100), .deny(.notForeground))
        XCTAssertEqual(gate.begin(retry, in: context(target: UUID()), now: 100), .deny(.staleTarget))
        XCTAssertEqual(gate.begin(retry, in: context(phase: .failed), now: 100), .deny(.staleTarget))
        XCTAssertEqual(gate.begin(retry, in: context(), now: 100), .direct)
        XCTAssertEqual(gate.begin(retry, in: context(), now: 9_000), .deny(.duplicateRequest))
    }

    func testApprovalIsLocalOneTimeAndDeclineTimeoutCannotExecute() {
        var gate = MCPActionGate()
        let first = request(.disconnect)
        guard case .confirm(let claim) = gate.begin(first, in: context(), now: 100) else { return XCTFail() }
        XCTAssertEqual(gate.begin(request(.releaseInput), in: context(), now: 200), .deny(.busy))
        XCTAssertEqual(gate.finish(token: UUID(), approved: true, in: context(), now: 300), .deny(.staleApproval))
        XCTAssertEqual(gate.finish(token: claim.token, approved: false, in: context(), now: 300), .deny(.declined))
        XCTAssertEqual(gate.finish(token: claim.token, approved: true, in: context(), now: 301), .deny(.staleApproval))
        let next = request(.setResolution, mode: .fixed, width: 1920, height: 1080)
        guard case .confirm(let second) = gate.begin(next, in: context(), now: 6_000) else { return XCTFail() }
        XCTAssertEqual(gate.finish(token: second.token, approved: true, in: context(), now: second.expiresAt), .deny(.expired))
        guard case .confirm(let third) = gate.begin(request(.disconnect), in: context(), now: 30_000) else { return XCTFail() }
        XCTAssertEqual(gate.finish(token: third.token, approved: true, in: context(target: UUID()), now: 30_001), .deny(.staleTarget))
    }

    func testSizingAndReconnectSchema() {
        XCTAssertFalse(request(.setResolution, mode: .fixed, width: 321, height: 201).isValid)
        XCTAssertFalse(request(.setResolution, mode: .fixed, width: 8192, height: 8192).isValid)
        XCTAssertFalse(request(.setResolution, mode: .matchWindow, width: 1920).isValid)
        XCTAssertFalse(request(.reconnect, mode: .fixed).isValid)
        XCTAssertTrue(request(.setResolution, mode: .fixed, width: 3840, height: 2160).isValid)
        var gate = MCPActionGate()
        let reconnect = request(.reconnect)
        XCTAssertEqual(gate.begin(reconnect, in: context(), now: 1), .deny(.staleTarget))
        guard case .confirm(let next) = gate.begin(reconnect, in: context(phase: .disconnected), now: 1) else { return XCTFail() }
        XCTAssertEqual(gate.finish(token: next.token, approved: true, in: context(phase: .disconnected), now: 2), .execute(reconnect))
    }

    func testRateLimitSurvivesChangesOfTabAndOptIn() {
        var gate = MCPActionGate()
        XCTAssertEqual(gate.begin(request(.releaseInput), in: context(), now: 0), .direct)
        XCTAssertEqual(gate.begin(request(.retryResolution), in: context(), now: 4_999), .deny(.rateLimited))
        for n in 1...2 {
            let other = UUID()
            XCTAssertEqual(gate.begin(request(.releaseInput, target: other), in: context(target: other), now: UInt64(n)), .direct)
        }
        gate.cancel()
        XCTAssertEqual(gate.begin(request(.releaseInput), in: context(), now: 9_000), .deny(.rateLimited))
        XCTAssertEqual(gate.begin(request(.releaseInput), in: context(), now: 10_002), .direct)
    }
}
