import Foundation

struct MCPDimensions: Codable, Equatable, Sendable {
    let width: Int
    let height: Int

    init?(width: Int, height: Int) {
        guard (1...65_535).contains(width), (1...65_535).contains(height) else { return nil }
        self.width = width
        self.height = height
    }

    init(from decoder: Decoder) throws {
        let fields = try decoder.container(keyedBy: CodingKeys.self)
        guard let size = try Self(width: fields.decode(Int.self, forKey: .width),
                                  height: fields.decode(Int.self, forKey: .height)) else {
            throw DecodingError.dataCorruptedError(forKey: .width, in: fields, debugDescription: "invalid dimensions")
        }
        self = size
    }

    init?(_ frame: RemoteFrame?) {
        guard let frame else { return nil }
        self.init(width: frame.width, height: frame.height)
    }
}

struct MCPResolutionDelivery: Codable, Equatable, Sendable {
    let stage: ResolutionDeliveryStage
    let target: MCPDimensions
    let attempt: Int
    let nativeOutcome: SpiceResolutionReceipt.Outcome?
    let rejection: SpiceResolutionReceipt.Rejection?
    let displayChannelID: Int?
    let monitorID: Int?
    let agentConnected: Bool?
    let monitorsCapable: Bool?

    init?(_ record: ResolutionDeliveryReport?) {
        guard let record, let frame = MCPDimensions(record.frame), (1...1000).contains(record.attempt) else { return nil }
        stage = record.stage
        target = frame
        attempt = record.attempt
        nativeOutcome = record.receipt?.outcome
        rejection = record.receipt?.rejection
        displayChannelID = record.receipt?.channelID
        monitorID = record.receipt?.monitorID
        agentConnected = record.receipt?.agentConnected
        monitorsCapable = record.receipt?.monitorsCapable
    }

    var valid: Bool {
        (1...1000).contains(attempt) && displayChannelID.map { (0...65535).contains($0) } != false
            && monitorID.map { (0...65535).contains($0) } != false
    }
}

struct MCPSessionObservation: Codable, Equatable, Sendable {
    enum Phase: String, Codable, Sendable { case idle, connecting, connected, disconnecting, disconnected, failed }
    enum Agent: String, Codable, Sendable { case disconnected, monitorsUnsupported, monitorsSupported }
    enum FirstFrame: String, Codable, Sendable { case notApplicable, waiting, delayed, rendered }
    enum Retry: String, Codable, Sendable { case notPending, scheduled, exhausted }
    enum Resize: String, Codable, Sendable { case matchWindow, preset, keepGuest }
    enum Failure: String, Codable, Sendable { case network, tls, authentication, displayTimeout, engine, other }

    let id: UUID
    var phase: Phase
    var firstFrame: FirstFrame = .notApplicable
    var agent: Agent = .disconnected
    var retry: Retry = .notPending
    var resize: Resize = .matchWindow
    var requested: MCPDimensions?
    var reported: MCPDimensions?
    var retryCount: Int = 0
    var firstFrameMilliseconds: Int?
    var failure: Failure?
    var resolutionDelivery: MCPResolutionDelivery?

    var valid: Bool {
        (0...1000).contains(retryCount)
            && firstFrameMilliseconds.map { (0...86_400_000).contains($0) } != false
            && resolutionDelivery?.valid != false
    }
}

struct MCPDiagnosticEvent: Codable, Equatable, Sendable {
    enum Kind: String, Codable, Sendable { case sessionState, agentState, displayReported, firstFrame, resolutionRequest, resolutionDelivery, retry }
    let sessionID: UUID
    let at: UInt64
    let kind: Kind
    var phase: MCPSessionObservation.Phase?
    var agent: MCPSessionObservation.Agent?
    var firstFrame: MCPSessionObservation.FirstFrame?
    var retry: MCPSessionObservation.Retry?
    var dimensions: MCPDimensions?
    var deliveryStage: ResolutionDeliveryStage?
    var deliveryRejection: SpiceResolutionReceipt.Rejection?
}

struct MCPDiagnosticsSnapshot: Codable, Sendable {
    let schemaVersion: Int
    let capturedAt: UInt64
    let sessions: [MCPSessionObservation]
    let events: [MCPDiagnosticEvent]
    let sessionsTruncated: Bool
    var operationsEnabled: Bool?

    func isValid(at now: UInt64) -> Bool {
        guard schemaVersion == 1, capturedAt <= now, now - capturedAt <= 3_000,
              sessions.count <= MCPDiagnosticsJournal.sessionLimit,
              events.count <= MCPDiagnosticsJournal.eventLimit, sessions.allSatisfy(\.valid) else { return false }
        let ids = Set(sessions.map(\.id))
        return ids.count == sessions.count
            && events.allSatisfy { ids.contains($0.sessionID) && $0.at <= capturedAt && capturedAt - $0.at <= 300_000 }
    }

    /// Stable across processes under the same boot; unaffected by wall clock changes.
    static var now: UInt64 { DispatchTime.now().uptimeNanoseconds / 1_000_000 }
}

struct MCPDiagnosticsJournal {
    static let sessionLimit = 32
    static let eventLimit = 64
    private var sessions: [MCPSessionObservation] = []
    private var events: [MCPDiagnosticEvent] = []
    private var sessionsTruncated = false

    mutating func update(_ observations: [MCPSessionObservation], at now: UInt64, truncated: Bool = false) {
        sessionsTruncated = truncated || observations.count > Self.sessionLimit
        let next = Array(observations.prefix(Self.sessionLimit))
        let previous = Dictionary(uniqueKeysWithValues: sessions.map { ($0.id, $0) })
        let live = Set(next.map(\.id))
        events.removeAll { !live.contains($0.sessionID) || now < $0.at || now - $0.at > 300_000 }
        func append(_ kind: MCPDiagnosticEvent.Kind, _ observation: MCPSessionObservation) {
            var event = MCPDiagnosticEvent(sessionID: observation.id, at: now, kind: kind)
            switch kind {
            case .sessionState: event.phase = observation.phase
            case .agentState: event.agent = observation.agent
            case .firstFrame: event.firstFrame = observation.firstFrame
            case .retry: event.retry = observation.retry
            case .displayReported: event.dimensions = observation.reported
            case .resolutionRequest: event.dimensions = observation.requested
            case .resolutionDelivery:
                event.dimensions = observation.resolutionDelivery?.target
                event.deliveryStage = observation.resolutionDelivery?.stage
                event.deliveryRejection = observation.resolutionDelivery?.rejection
            }
            events.append(event)
        }
        for s in next {
            let p = previous[s.id]
            if p?.phase != s.phase || p?.failure != s.failure { append(.sessionState, s) }
            if p?.agent != s.agent { append(.agentState, s) }
            if p?.reported != s.reported { append(.displayReported, s) }
            if p?.firstFrame != s.firstFrame { append(.firstFrame, s) }
            if p?.requested != s.requested { append(.resolutionRequest, s) }
            if p?.resolutionDelivery != s.resolutionDelivery { append(.resolutionDelivery, s) }
            if p?.retry != s.retry || p?.retryCount != s.retryCount { append(.retry, s) }
        }
        if events.count > Self.eventLimit { events.removeFirst(events.count - Self.eventLimit) }
        sessions = next
    }

    func snapshot(at now: UInt64, operationsEnabled: Bool? = nil) -> MCPDiagnosticsSnapshot {
        .init(schemaVersion: 1, capturedAt: now, sessions: sessions, events: events, sessionsTruncated: sessionsTruncated,
              operationsEnabled: operationsEnabled)
    }
}

struct MCPDiagnosis {
    enum Cause: String {
        case connecting, disconnected, failed, noAgent, monitorsUnsupported, guestResolutionPreserved
        case noResolutionRequest, noReportedDimensions, firstFrameDelayed, waitingForFirstFrame
        case resolutionRetrying, resolutionNotApplied, resolutionPending, noIssueObserved
        case nativeResolutionRejected, resolutionDeliveryUnconfirmed

        var nextStep: String {
            switch self {
            case .connecting: "Wait for the connection to settle, then refresh the status."
            case .disconnected: "Open a fresh connection from the PVE Console, then refresh the status."
            case .failed: "Check the connection failure category; use a fresh PVE Console .vv if appropriate."
            case .noAgent: "Check whether the guest SPICE agent is installed and active in the logged-in desktop."
            case .monitorsUnsupported: "Check the guest display backend and whether another SPICE viewer receives monitor configuration on this VM."
            case .guestResolutionPreserved: "The viewer is set to keep the guest resolution. If desired, select a preset or Match Window in the App."
            case .noResolutionRequest: "Wait briefly after the display appears; check the viewer's resolution policy and available viewport."
            case .noReportedDimensions: "Wait for the guest display to appear. If it does not, check the guest display without changing viewer settings."
            case .firstFrameDelayed: "Check whether the boot/login screen appears in PVE; compare with another viewer on the same VM."
            case .waitingForFirstFrame: "Wait briefly and refresh the status; a connected channel does not mean a frame rendered."
            case .resolutionRetrying: "Wait for the existing retry to finish, then compare the requested and reported dimensions."
            case .resolutionNotApplied: "The local worker queued a request, but the guest did not report the target. Compare the same mode in the guest and a second SPICE viewer."
            case .nativeResolutionRejected: "The local worker did not queue the request. Inspect its rejection and the connected Agent state before attempting another resize."
            case .resolutionDeliveryUnconfirmed: "There is no native queue receipt for this target. Do not infer the guest rejected it; check the display and Agent state."
            case .resolutionPending: "Refresh the requested and reported sizes to see whether the guest applies the request."
            case .noIssueObserved: "Compare the current viewer and guest display if the issue is still visible; this snapshot does not rule one out."
            }
        }
    }

    let causes: [Cause]

    init(_ s: MCPSessionObservation) {
        guard s.phase == .connected else {
            causes = [s.phase == .connecting ? .connecting : s.phase == .failed ? .failed : .disconnected]
            return
        }
        var result: [Cause] = []
        if s.resize == .keepGuest { result.append(.guestResolutionPreserved) }
        else if s.agent == .disconnected { result.append(.noAgent) }
        else if s.agent == .monitorsUnsupported { result.append(.monitorsUnsupported) }
        else if s.resolutionDelivery?.stage == .rejected { result.append(.nativeResolutionRejected) }
        else if s.retry == .exhausted {
            result.append(s.resolutionDelivery?.nativeOutcome == .queued ? .resolutionNotApplied : .resolutionDeliveryUnconfirmed)
        }
        else if s.retry == .scheduled { result.append(.resolutionRetrying) }
        else if let requested = s.requested, let reported = s.reported, requested != reported { result.append(.resolutionPending) }
        else if s.reported == nil { result.append(.noReportedDimensions) }
        else if s.requested == nil { result.append(.noResolutionRequest) }
        if s.firstFrame == .delayed { result.append(.firstFrameDelayed) }
        else if s.firstFrame == .waiting { result.append(.waitingForFirstFrame) }
        causes = result.isEmpty ? [.noIssueObserved] : result
    }
}
