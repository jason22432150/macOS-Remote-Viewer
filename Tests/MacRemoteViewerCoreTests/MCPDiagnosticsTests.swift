import Darwin
import Foundation
import XCTest
@testable import MacRemoteViewerCore

final class MCPDiagnosticsTests: XCTestCase {
    func testDefaultOffAndRoundTrip() throws {
        XCTAssertFalse(try JSONDecoder().decode(AppPreferences.self, from: Data("{}".utf8)).mcpDiagnosticsEnabled)
        var p = AppPreferences()
        p.mcpDiagnosticsEnabled = true
        XCTAssertTrue(try JSONDecoder().decode(AppPreferences.self, from: JSONEncoder().encode(p)).mcpDiagnosticsEnabled)
    }

    func testRingRemovesClosedSessionsAndBoundsEvents() throws {
        let id = UUID(), second = UUID()
        var journal = MCPDiagnosticsJournal()
        let sample = MCPSessionObservation(id: id, phase: .connected, firstFrame: .delayed)
        for n in 1...120 {
            var current = sample
            current.requested = MCPDimensions(width: 800 + n, height: 600)
            journal.update([current], at: UInt64(n))
        }
        let complete = journal.snapshot(at: 120)
        XCTAssertEqual(complete.events.count, 64)
        XCTAssertEqual(complete.sessions.first?.requested?.width, 920)
        XCTAssertEqual(complete.events.last?.dimensions?.width, 920)
        XCTAssertEqual(complete.events.last?.kind, .resolutionRequest)
        journal.update([.init(id: second, phase: .connecting)], at: 121)
        let next = journal.snapshot(at: 121)
        XCTAssertEqual(next.sessions.map(\.id), [second])
        XCTAssertTrue(next.events.allSatisfy { $0.sessionID == second })
    }

    func testStaleAndInvalidDataCannotBeUsed() throws {
        var journal = MCPDiagnosticsJournal()
        journal.update([.init(id: UUID(), phase: .connected)], at: 1_000)
        let snapshot = journal.snapshot(at: 1_000)
        XCTAssertTrue(snapshot.isValid(at: 1_001))
        XCTAssertFalse(snapshot.isValid(at: 4_500))
        XCTAssertFalse(snapshot.isValid(at: 999))
    }

    func testDiagnosisDistinguishesAgentDisplayAndFirstFrame() {
        var item = MCPSessionObservation(id: UUID(), phase: .connected, firstFrame: .delayed)
        XCTAssertEqual(MCPDiagnosis(item).causes, [.noAgent, .firstFrameDelayed])
        item.agent = .monitorsSupported
        item.firstFrame = .rendered
        item.requested = MCPDimensions(width: 1920, height: 1080)
        item.reported = MCPDimensions(width: 1280, height: 720)
        item.retry = .exhausted
        XCTAssertEqual(MCPDiagnosis(item).causes, [.resolutionDeliveryUnconfirmed])
        item.resolutionDelivery = MCPResolutionDelivery(.init(frame: .init(width: 1920, height: 1080), attempt: 1,
                                                               stage: .rejected, receipt: .init(outcome: .rejected, rejection: .queueRejected)))
        XCTAssertEqual(MCPDiagnosis(item).causes, [.nativeResolutionRejected])
        item.resolutionDelivery = MCPResolutionDelivery(.init(frame: .init(width: 1920, height: 1080), attempt: 2,
                                                               stage: .queued, receipt: .init(outcome: .queued)))
        XCTAssertEqual(MCPDiagnosis(item).causes, [.resolutionNotApplied])
    }
}
