import CoreFoundation
import Darwin
import Foundation

/// The only service entry point: local MCP over UTF-8 NDJSON, read-only tools.
public enum MCPDiagnosticsCommand {
    public static func run(version: String?) {
        var rpc = MCPStdio(version: version)
        rpc.run(input: .standardInput, output: .standardOutput)
    }
}

private enum MCPRPCIdentity: Sendable, Equatable {
    case string(String), number(Int64)

    init?(_ input: Any?) {
        guard let input else { return nil }
        if let text = input as? String, text.utf8.count <= 256 { self = .string(text); return }
        guard let n = input as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() else { return nil }
        let v = n.doubleValue
        guard v.isFinite, v.rounded(.towardZero) == v, abs(v) <= 9_007_199_254_740_991 else { return nil }
        self = .number(Int64(v))
    }

    var json: Any {
        switch self { case .string(let value): value; case .number(let value): value }
    }
}

private final class MCPStdioOutput: @unchecked Sendable {
    private let lock = NSLock()
    private let output: FileHandle

    init(_ output: FileHandle) { self.output = output }
    func send(_ response: [String: Any]) -> Bool {
        lock.withLock {
            guard var data = try? JSONSerialization.data(withJSONObject: response, options: [.sortedKeys]),
                  data.count <= 32 * 1024 else { return false }
            data.append(10)
            do { try output.write(contentsOf: data); return true } catch { return false }
        }
    }
}

private final class MCPStdioActions: @unchecked Sendable {
    private struct Active: Sendable {
        let id: MCPRPCIdentity
        let flag: MCPActionCancellation
    }

    private let lock = NSLock()
    private let queue = DispatchQueue(label: "mrv-mcp-stdio-action")
    private let client: MCPActionClient
    private var active: Active?

    init(endpoint: MCPSocketEndpoint) { client = MCPActionClient(endpoint: endpoint) }

    func begin(_ request: MCPActionRequest, id: MCPRPCIdentity,
               onReply: @escaping @Sendable (MCPActionOutcome) -> Void) -> Bool {
        let invocation = Active(id: id, flag: MCPActionCancellation())
        let accepted = lock.withLock {
            guard active == nil else { return false }
            active = invocation
            return true
        }
        guard accepted else { return false }
        queue.async { [self] in
            let result = client.invoke(request, cancellation: invocation.flag)
            let reply = lock.withLock {
                guard active?.flag === invocation.flag else { return false }
                active = nil
                return !invocation.flag.isCancelled
            }
            if reply { onReply(result) }
        }
        return true
    }

    func cancel(id: MCPRPCIdentity? = nil) {
        lock.withLock {
            guard let active, id == nil || active.id == id else { return }
            active.flag.cancel()
        }
    }
}

struct MCPStdio: Sendable {
    private enum Tool: String, CaseIterable {
        case getAppInfo = "get_app_info"
        case listSessions = "list_sessions"
        case getConnectionStatus = "get_connection_status"
        case getResolutionStatus = "get_resolution_status"
        case getRecentEvents = "get_recent_events"
        case diagnoseSession = "diagnose_session"

        var needsID: Bool { self == .getConnectionStatus || self == .getResolutionStatus || self == .diagnoseSession }

        var specification: [String: Any] {
            let info: String
            switch self {
            case .getAppInfo: info = "Report MCP schema and whether live App diagnostics are available."
            case .listSessions: info = "List bounded opaque session IDs and connection states."
            case .getConnectionStatus: info = "Read connection, categorized failure and first-frame status."
            case .getResolutionStatus: info = "Compare sent and guest-reported sizes, Agent support and retry state."
            case .getRecentEvents: info = "Read a bounded, sampled event list, optionally for one session."
            case .diagnoseSession: info = "Read possible causes and troubleshooting suggestions backed by current evidence."
            }
            var props: [String: Any] = [:]
            if needsID || self == .getRecentEvents {
                props["session_id"] = ["type": "string", "format": "uuid", "maxLength": 36,
                                       "description": "Opaque ID from list_sessions."]
            }
            if self == .getRecentEvents { props["limit"] = ["type": "integer", "minimum": 1, "maximum": 64, "default": 20] }
            var schema: [String: Any] = ["type": "object", "properties": props, "additionalProperties": false]
            if needsID { schema["required"] = ["session_id"] }
            return ["name": rawValue, "description": info, "inputSchema": schema,
                    "annotations": ["readOnlyHint": true, "destructiveHint": false,
                                    "idempotentHint": true, "openWorldHint": false]]
        }
    }

    private static let modern = "2026-07-28"
    private static let legacy = ["2025-11-25", "2025-06-18", "2025-03-26"]
    private static let clientCapabilitiesKey = "io.modelcontextprotocol/clientCapabilities"
    private static let versionKey = "io.modelcontextprotocol/protocolVersion"
    private static let serverInfoKey = "io.modelcontextprotocol/serverInfo"
    private static let maxLine = 32 * 1024
    private let endpoint: MCPSocketEndpoint
    private let version: String
    private var initialized = false
    private var legacyReady = false
    private var serverInfo: [String: String] { ["name": "macos-remote-viewer", "version": version] }
    private var capabilities: [String: [String: Bool]] { ["tools": ["listChanged": false]] }

    init(endpoint: MCPSocketEndpoint = .local, version: String? = nil) {
        self.endpoint = endpoint
        if let version, !version.isEmpty, version.utf8.count <= 32,
           version.utf8.allSatisfy({ (48...57).contains($0) || $0 == 46 }) {
            self.version = version
        } else { self.version = "0" }
    }

    mutating func run(input: FileHandle, output: FileHandle) {
        let writer = MCPStdioOutput(output)
        let actions = MCPStdioActions(endpoint: .init(directory: endpoint.directory, channel: .operations))
        defer { actions.cancel() }
        var chunk = [UInt8](repeating: 0, count: 4096)
        var line = Data()
        var overLimit = false
        while true {
            let n = Darwin.read(input.fileDescriptor, &chunk, chunk.count)
            if n == 0 { return }
            if n < 0 {
                if errno == EINTR { continue }
                return
            }
            for byte in chunk.prefix(n) {
                if byte == 10 {
                    let response = overLimit ? failure(nil, -32700, "Input exceeds 32 KiB")
                        : process(line, actions: actions, writer: writer)
                    if let response, !writer.send(response) { return }
                    overLimit = false
                    line.removeAll(keepingCapacity: true)
                } else if !overLimit {
                    if line.count >= Self.maxLine {
                        overLimit = true
                        line.removeAll(keepingCapacity: true)
                    } else { line.append(byte) }
                }
            }
        }
    }

    private mutating func process(_ line: Data, actions: MCPStdioActions, writer: MCPStdioOutput) -> [String: Any]? {
        // JSONSerialization may also accept UTF-16/32; stdio permits UTF-8 only.
        guard String(data: line, encoding: .utf8) != nil, !line.contains(0),
              let json = try? JSONSerialization.jsonObject(with: line, options: .fragmentsAllowed) else {
            return failure(nil, -32700, "Malformed JSON")
        }
        guard let rpc = json as? [String: Any], rpc["jsonrpc"] as? String == "2.0",
              let method = rpc["method"] as? String else {
            return failure(nil, -32600, "Invalid request")
        }
        let id = rpc["id"]
        if let id, MCPRPCIdentity(id) == nil { return failure(nil, -32600, "Invalid request ID") }
        if let params = rpc["params"], !(params is [String: Any]) {
            return id.map { failure($0, -32602, "Invalid parameters") }
        }
        let params = rpc["params"] as? [String: Any] ?? [:]
        if id == nil {
            if method == "notifications/initialized", initialized { legacyReady = true }
            if method == "notifications/cancelled", let cancelled = MCPRPCIdentity(params["requestId"]) {
                actions.cancel(id: cancelled)
            }
            return nil
        }
        if method == "initialize" {
            guard !initialized, let requested = params["protocolVersion"] as? String,
                  params["capabilities"] is [String: Any], params["clientInfo"] is [String: Any] else {
                return failure(id, -32602, "Invalid initialize parameters")
            }
            initialized = true
            return success(id, ["protocolVersion": Self.legacy.contains(requested) ? requested : Self.legacy[0],
                                "capabilities": capabilities, "serverInfo": serverInfo])
        }
        let meta = params["_meta"] as? [String: Any]
        if params["_meta"] != nil && meta == nil { return failure(id, -32602, "Invalid request metadata") }
        let modern = meta?[Self.versionKey] as? String == Self.modern
        if let metadata = meta?[Self.versionKey], !modern {
            guard metadata is String else { return failure(id, -32602, "Invalid protocol version metadata") }
            var error: [String: Any] = ["supported": [Self.modern]]
            if let requested = metadata as? String, requested.utf8.count == 10,
               requested.utf8.allSatisfy({ (48...57).contains($0) || $0 == 45 }) { error["requested"] = requested }
            return failure(id, -32022, "Unsupported protocol version", data: error)
        }
        if modern && !(meta?[Self.clientCapabilitiesKey] is [String: Any]) {
            return failure(id, -32602, "Modern requests require clientCapabilities metadata")
        }
        if method == "server/discover" {
            guard modern, Set(params.keys) == ["_meta"] else {
                return failure(id, -32602, "Discovery requires only standard request metadata")
            }
            return success(id, ["supportedVersions": [Self.modern], "capabilities": capabilities,
                                "ttlMs": 0, "cacheScope": "private"], modern: true)
        }
        if method == "ping" { return success(id, [:], modern: modern) }
        guard modern || legacyReady else { return failure(id, -32602, "Initialize or declare a supported protocol version") }

        switch method {
        case "tools/list":
            guard Set(params.keys).isSubset(of: ["_meta"]) else { return failure(id, -32602, "Invalid tools/list parameters") }
            return success(id, ["tools": Tool.allCases.map(\.specification) + MCPActionKind.allCases.map(\.tool)], modern: modern)
        case "tools/call":
            guard Set(params.keys).isSubset(of: ["name", "arguments", "_meta"]),
                  let name = params["name"] as? String,
                  params["arguments"] == nil || params["arguments"] is [String: Any] else {
                return failure(id, -32602, "Unknown tool or invalid arguments")
            }
            let values = params["arguments"] as? [String: Any] ?? [:]
            if let tool = Tool(rawValue: name), let args = validateArguments(values, for: tool) {
                return success(id, call(tool, sessionID: args.id, limit: args.limit), modern: modern)
            }
            if let kind = MCPActionKind(rawValue: name), let request = actionRequest(kind, values),
               let requestIdentity = MCPRPCIdentity(id) {
                let protocolState = self
                if actions.begin(request, id: requestIdentity, onReply: { reply in
                    _ = writer.send(protocolState.success(requestIdentity.json, protocolState.actionResult(reply), modern: modern))
                }) { return nil }
                return success(id, actionResult(.init(code: .busy)), modern: modern)
            }
            return failure(id, -32602, "Unknown tool or invalid arguments")
        default: return failure(id, -32601, "Method not found")
        }
    }

    private func actionRequest(_ kind: MCPActionKind, _ args: [String: Any]) -> MCPActionRequest? {
        let keys: Set<String> = kind == .setResolution ? ["session_id", "request_id", "mode", "width", "height"] : ["session_id", "request_id"]
        guard Set(args.keys).isSubset(of: keys),
              let session = args["session_id"] as? String, session.utf8.count == 36, let sessionID = UUID(uuidString: session),
              let request = args["request_id"] as? String, request.utf8.count == 36, let requestID = UUID(uuidString: request) else { return nil }
        var value = MCPActionRequest(kind: kind, requestID: requestID, sessionID: sessionID)
        if kind == .setResolution {
            guard let mode = args["mode"] as? String, let parsed = MCPResolutionMode(rawValue: mode) else { return nil }
            value.mode = parsed
            for name in ["width", "height"] where args[name] != nil {
                guard let num = args[name] as? NSNumber, CFGetTypeID(num) != CFBooleanGetTypeID(),
                      (1...GuestResolutionPolicy.maximumDimension).contains(num.intValue),
                      num.doubleValue == Double(num.intValue) else { return nil }
                if name == "width" { value.width = num.intValue } else { value.height = num.intValue }
            }
        }
        return value.isValid ? value : nil
    }

    private func actionResult(_ reply: MCPActionOutcome) -> [String: Any] {
        toolResult(["outcome": reply.code.rawValue, "message": reply.code.guidance,
                    "requested": dimensions(reply.requested), "guest_reported": dimensions(reply.reported)],
                   error: !reply.code.isSuccess)
    }

    private func validateArguments(_ values: [String: Any], for tool: Tool) -> (id: UUID?, limit: Int)? {
        let permitted: Set<String> = tool == .getRecentEvents ? ["session_id", "limit"] : tool.needsID ? ["session_id"] : []
        guard Set(values.keys).isSubset(of: permitted) else { return nil }
        var id: UUID?
        if let value = values["session_id"] {
            guard let text = value as? String, text.utf8.count == 36, let uuid = UUID(uuidString: text) else { return nil }
            id = uuid
        }
        if tool.needsID && id == nil { return nil }
        var limit = 20
        if let number = values["limit"] {
            guard let n = number as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID(),
                  (1...64).contains(n.intValue), n.doubleValue == Double(n.intValue) else { return nil }
            limit = n.intValue
        }
        return (id, limit)
    }

    private func call(_ tool: Tool, sessionID: UUID?, limit: Int) -> [String: Any] {
        let snapshot = endpoint.read()
        if tool == .getAppInfo {
            return toolResult(["app": "Mac Remote Viewer", "mcp_server_version": version, "schema_version": 1,
                               "diagnostics": snapshot == nil ? "unavailable" : "live",
                               "operations_enabled": snapshot?.operationsEnabled ?? false,
                               "privacy": "Same-user diagnostics without raw logs or guest inputs. Operations require App opt-in."])
        }
        guard let snapshot else {
            return toolError("diagnostics_unavailable",
                             "Open Mac Remote Viewer and enable Local MCP Diagnostics in Settings. A disabled, stale, or stopped App shares nothing.")
        }
        let session = snapshot.sessions.first { $0.id == sessionID }
        if sessionID != nil && session == nil {
            return toolError("session_not_found", "Refresh list_sessions; this session is closed or not in the current snapshot.")
        }
        let age = MCPDiagnosticsSnapshot.now - snapshot.capturedAt
        switch tool {
        case .listSessions:
            return toolResult(["age_ms": age, "truncated": snapshot.sessionsTruncated, "sessions": snapshot.sessions.map {
                ["session_id": $0.id.uuidString, "state": $0.phase.rawValue]
            }])
        case .getRecentEvents:
            let events = snapshot.events.reversed().filter { sessionID == nil || $0.sessionID == sessionID }
            return toolResult(["age_ms": age, "events": events.prefix(limit).map {
                let event = $0
                var entry: [String: Any] = ["session_id": event.sessionID.uuidString, "event": event.kind.rawValue,
                                            "age_ms": age + snapshot.capturedAt - event.at]
                switch event.kind {
                case .sessionState: entry["state"] = event.phase?.rawValue
                case .agentState: entry["agent"] = event.agent?.rawValue
                case .firstFrame: entry["first_frame"] = event.firstFrame?.rawValue
                case .retry: entry["retry"] = event.retry?.rawValue
                case .displayReported, .resolutionRequest: entry["dimensions"] = dimensions(event.dimensions)
                case .resolutionDelivery:
                    entry["dimensions"] = dimensions(event.dimensions)
                    entry["delivery_stage"] = event.deliveryStage?.rawValue
                    entry["delivery_rejection"] = event.deliveryRejection?.rawValue
                }
                return entry
            }, "sampled": true])
        case .getConnectionStatus:
            guard let session else { return toolError("session_not_found", "Refresh list_sessions.") }
            return toolResult(connection(session).merging(["age_ms": age]) { lhs, _ in lhs })
        case .getResolutionStatus:
            guard let session else { return toolError("session_not_found", "Refresh list_sessions.") }
            return toolResult(resolution(session).merging(["age_ms": age]) { lhs, _ in lhs })
        case .diagnoseSession:
            guard let session else { return toolError("session_not_found", "Refresh list_sessions.") }
            let causes = MCPDiagnosis(session).causes.map { ["code": $0.rawValue, "next_step": $0.nextStep] }
            return toolResult(["age_ms": age, "possible_causes": causes,
                               "connection_evidence": connection(session), "resolution_evidence": resolution(session)])
        case .getAppInfo:
            return toolError("diagnostics_unavailable", "Diagnostics unavailable.")
        }
    }

    private func connection(_ session: MCPSessionObservation) -> [String: Any] {
        ["session_id": session.id.uuidString, "state": session.phase.rawValue, "first_frame": session.firstFrame.rawValue,
         "first_frame_ms": session.firstFrameMilliseconds as Any? ?? NSNull(), "failure": session.failure?.rawValue as Any? ?? NSNull()]
    }

    private func dimensions(_ value: MCPDimensions?) -> Any {
        guard let value else { return NSNull() }
        return ["width": value.width, "height": value.height]
    }

    private func resolution(_ session: MCPSessionObservation) -> [String: Any] {
        ["session_id": session.id.uuidString, "state": session.phase.rawValue,
                "requested": dimensions(session.requested), "guest_reported": dimensions(session.reported),
                "first_frame": session.firstFrame.rawValue, "agent": session.agent.rawValue,
                "retry": session.retry.rawValue, "retry_count": session.retryCount, "resize_mode": session.resize.rawValue,
                "delivery": delivery(session.resolutionDelivery)]
    }

    private func delivery(_ value: MCPResolutionDelivery?) -> Any {
        guard let value else { return NSNull() }
        return ["stage": value.stage.rawValue, "target": dimensions(value.target), "attempt": value.attempt,
                "native_outcome": value.nativeOutcome?.rawValue as Any? ?? NSNull(),
                "rejection": value.rejection?.rawValue as Any? ?? NSNull(),
                "display_channel_id": value.displayChannelID as Any? ?? NSNull(),
                "monitor_id": value.monitorID as Any? ?? NSNull(),
                "agent_connected_at_dispatch": value.agentConnected as Any? ?? NSNull(),
                "monitors_config_at_dispatch": value.monitorsCapable as Any? ?? NSNull()] as [String: Any]
    }

    private func toolResult(_ payload: [String: Any], error: Bool = false) -> [String: Any] {
        // Include compact text for legacy clients, in addition to structured results.
        let data = (try? JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys])) ?? Data("{}".utf8)
        return ["isError": error, "structuredContent": payload,
                "content": [["type": "text", "text": String(decoding: data, as: UTF8.self)]]]
    }

    private func toolError(_ code: String, _ message: String) -> [String: Any] {
        toolResult(["code": code, "message": message], error: true)
    }

    private func success(_ id: Any?, _ result: [String: Any], modern: Bool = false) -> [String: Any] {
        var value = result
        if modern {
            value["_meta"] = [Self.serverInfoKey: serverInfo]
            value["resultType"] = "complete"
        }
        return ["jsonrpc": "2.0", "id": id ?? NSNull(), "result": value]
    }

    private func failure(_ id: Any?, _ code: Int, _ message: String, data: [String: Any]? = nil) -> [String: Any] {
        var result: [String: Any] = ["code": code, "message": message]
        result["data"] = data
        return ["jsonrpc": "2.0", "id": id ?? NSNull(), "error": result]
    }

}
