import Foundation

enum MCPActionKind: String, Codable, Sendable, CaseIterable {
    case retryResolution = "retry_resolution"
    case setResolution = "set_resolution"
    case releaseInput = "release_input"
    case disconnect = "disconnect_session"
    case reconnect = "request_reconnect"

    var needsConfirmation: Bool { self == .setResolution || self == .disconnect || self == .reconnect }

    var tool: [String: Any] {
        let purpose: String
        switch self {
        case .retryResolution: purpose = "Retry the existing target once, without resetting or overlapping automatic retries."
        case .setResolution: purpose = "Ask for local App approval for a session-only fixed resolution or Match Window."
        case .releaseInput: purpose = "Release mouse and keyboard capture in the current tab."
        case .disconnect: purpose = "Ask for local App approval to gracefully disconnect the current tab only."
        case .reconnect: purpose = "Ask for local App approval to choose a fresh .vv manually for a disconnected tab."
        }
        var props: [String: Any] = [
            "session_id": ["type": "string", "format": "uuid", "description": "Live opaque ID from list_sessions."],
            "request_id": ["type": "string", "format": "uuid", "description": "Unique UUID for this action; never reuse."]
        ]
        var schema: [String: Any] = ["type": "object", "required": ["session_id", "request_id"], "additionalProperties": false]
        if self == .setResolution {
            props["mode"] = ["type": "string", "enum": ["fixed", "match_window"]]
            props["width"] = ["type": "integer", "minimum": GuestResolutionPolicy.minimumWidth,
                              "maximum": GuestResolutionPolicy.maximumDimension, "multipleOf": 2]
            props["height"] = ["type": "integer", "minimum": GuestResolutionPolicy.minimumHeight,
                               "maximum": GuestResolutionPolicy.maximumDimension, "multipleOf": 2]
            schema["oneOf"] = [
                ["required": ["mode", "width", "height"], "properties": ["mode": ["const": "fixed"]]],
                ["required": ["mode"], "properties": ["mode": ["const": "match_window"]], "not": ["anyOf": [
                    ["required": ["width"]], ["required": ["height"]]
                ]]]
            ] as [[String: Any]]
        }
        schema["properties"] = props
        return ["name": rawValue, "description": purpose + " Requires the current foreground tab and explicit App opt-in.",
                "inputSchema": schema, "annotations": ["readOnlyHint": false, "openWorldHint": false,
                                                       "destructiveHint": needsConfirmation, "idempotentHint": false]]
    }
}

enum MCPResolutionMode: String, Sendable, Codable { case fixed, matchWindow = "match_window" }

struct MCPActionRequest: Sendable, Codable, Equatable {
    let kind: MCPActionKind
    let requestID: UUID
    let sessionID: UUID
    var mode: MCPResolutionMode?
    var width: Int?
    var height: Int?

    var isValid: Bool {
        guard kind == .setResolution else { return mode == nil && width == nil && height == nil }
        if mode == .matchWindow { return width == nil && height == nil }
        guard mode == .fixed, let width, let height,
              (GuestResolutionPolicy.minimumWidth...GuestResolutionPolicy.maximumDimension).contains(width),
              (GuestResolutionPolicy.minimumHeight...GuestResolutionPolicy.maximumDimension).contains(height),
              width % 2 == 0, height % 2 == 0 else { return false }
        return width * height <= 3840 * 2160
    }
}

enum MCPActionCode: String, Sendable, Codable, Equatable {
    case operationsUnavailable = "operations_unavailable"
    case invalidRequest = "invalid_request"
    case notForeground = "not_foreground"
    case staleTarget = "stale_target"
    case duplicateRequest = "duplicate_request"
    case rateLimited = "rate_limited"
    case busy, declined, expired, cancelled
    case staleApproval = "stale_approval"
    case agentUnavailable = "agent_unavailable"
    case noTarget = "no_current_target"
    case retryInProgress = "retry_in_progress"
    case canvasUnavailable = "canvas_unavailable"
    case submitted, alreadyMatched = "already_matched"
    case released, disconnected
    case pickerOpened = "picker_opened"

    var isSuccess: Bool {
        switch self {
        case .submitted, .alreadyMatched, .released, .disconnected, .pickerOpened: true
        default: false
        }
    }

    var guidance: String {
        switch self {
        case .operationsUnavailable: "Enable Allow MCP Operations in the open App. Diagnostics can remain read-only."
        case .invalidRequest: "Check tool parameters; use an opaque session and a fresh request UUID."
        case .notForeground: "Bring Mac Remote Viewer and the intended workspace to the foreground."
        case .staleTarget: "The selected session or connection generation changed, or its state does not permit this action."
        case .duplicateRequest: "This request UUID was already seen. No action was repeated."
        case .rateLimited: "Wait before requesting another operation. No action was taken."
        case .busy: "Another local operation or confirmation is already pending."
        case .declined: "The user declined in the App. No action was taken."
        case .expired: "The local confirmation or transport deadline passed. Read session status before trying again."
        case .cancelled: "The request was cancelled or the App context was revoked."
        case .staleApproval: "This local approval is no longer pending."
        case .agentUnavailable: "The guest does not currently advertise monitor configuration support."
        case .noTarget: "No valid resolution target or display is available."
        case .retryInProgress: "An existing resize request or automatic retry is still pending."
        case .canvasUnavailable: "The current tab has no available remote input canvas."
        case .submitted: "The App submitted the request. Use get_resolution_status for the later guest-reported dimensions."
        case .alreadyMatched: "The last guest-reported dimensions already match."
        case .released: "The App released input capture in the current tab."
        case .disconnected: "The App initiated graceful disconnect and closed the local connection state; remote acknowledgement is not reported."
        case .pickerOpened: "The App opened a .vv picker. The user still needs to choose a fresh connection file; no reconnect is confirmed."
        }
    }
}

struct MCPActionOutcome: Sendable, Codable, Equatable {
    let code: MCPActionCode
    var requested: MCPDimensions?
    var reported: MCPDimensions?
}

struct MCPActionContext: Sendable, Equatable {
    let enabled: Bool
    let foreground: Bool
    let selectedID: UUID?
    let phase: MCPSessionObservation.Phase?
}

struct MCPActionApproval: Sendable, Equatable {
    let token: UUID
    let request: MCPActionRequest
    let expiresAt: UInt64
    let context: MCPActionContext
}

struct MCPActionGate {
    enum Start: Equatable { case direct, confirm(MCPActionApproval), deny(MCPActionCode) }
    enum Finish: Equatable { case execute(MCPActionRequest), deny(MCPActionCode) }

    static let approvalMilliseconds: UInt64 = 15_000
    private(set) var pending: MCPActionApproval?
    private var seen = Set<UUID>()
    private var recent: [(id: UUID, at: UInt64)] = []

    mutating func begin(_ request: MCPActionRequest, in context: MCPActionContext, now: UInt64) -> Start {
        guard request.isValid else { return .deny(.invalidRequest) }
        if let fail = rejection(request, in: context) { return .deny(fail) }
        if seen.contains(request.requestID) { return .deny(.duplicateRequest) }
        guard seen.count < 2048 else { return .deny(.rateLimited) }
        seen.insert(request.requestID)
        if pending != nil { return .deny(.busy) }
        recent.removeAll { $0.at <= now && now - $0.at >= 10_000 }
        guard recent.count < 3,
              !recent.contains(where: { $0.id == request.sessionID && ($0.at > now || now - $0.at < 5_000) }) else {
            return .deny(.rateLimited)
        }
        recent.append((request.sessionID, now))
        guard request.kind.needsConfirmation else { return .direct }
        let approval = MCPActionApproval(token: UUID(), request: request,
                                         expiresAt: now + Self.approvalMilliseconds, context: context)
        pending = approval
        return .confirm(approval)
    }

    mutating func finish(token: UUID, approved: Bool, in context: MCPActionContext, now: UInt64) -> Finish {
        guard let pending, token == pending.token else { return .deny(.staleApproval) }
        self.pending = nil
        guard now < pending.expiresAt else { return .deny(.expired) }
        guard approved else { return .deny(.declined) }
        if let fail = rejection(pending.request, in: context) { return .deny(fail) }
        guard context == pending.context else { return .deny(.staleTarget) }
        return .execute(pending.request)
    }

    mutating func cancel() { pending = nil }

    private func rejection(_ request: MCPActionRequest, in context: MCPActionContext) -> MCPActionCode? {
        guard context.enabled else { return .operationsUnavailable }
        guard context.foreground else { return .notForeground }
        guard context.selectedID == request.sessionID else { return .staleTarget }
        let permitted = request.kind == .reconnect ? context.phase == .disconnected || context.phase == .failed : context.phase == .connected
        return permitted ? nil : .staleTarget
    }
}
