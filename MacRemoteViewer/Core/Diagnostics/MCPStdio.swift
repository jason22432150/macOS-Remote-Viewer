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

struct MCPStdio {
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
                    let response = overLimit ? failure(nil, -32700, "Input exceeds 32 KiB") : process(line)
                    if let response {
                        guard var data = try? JSONSerialization.data(withJSONObject: response, options: [.sortedKeys]),
                              data.count <= Self.maxLine else { return }
                        data.append(10)
                        do { try output.write(contentsOf: data) } catch { return }
                    }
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

    private mutating func process(_ line: Data) -> [String: Any]? {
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
        if let id, !Self.validID(id) { return failure(nil, -32600, "Invalid request ID") }
        if let params = rpc["params"], !(params is [String: Any]) {
            return id.map { failure($0, -32602, "Invalid parameters") }
        }
        let params = rpc["params"] as? [String: Any] ?? [:]
        if id == nil {
            if method == "notifications/initialized", initialized { legacyReady = true }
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
            return success(id, ["tools": Tool.allCases.map(\.specification)], modern: modern)
        case "tools/call":
            guard Set(params.keys).isSubset(of: ["name", "arguments", "_meta"]),
                  let name = params["name"] as? String, let tool = Tool(rawValue: name),
                  params["arguments"] == nil || params["arguments"] is [String: Any],
                  let args = validateArguments(params["arguments"] as? [String: Any] ?? [:], for: tool) else {
                return failure(id, -32602, "Unknown tool or invalid arguments")
            }
            return success(id, call(tool, sessionID: args.id, limit: args.limit), modern: modern)
        default: return failure(id, -32601, "Method not found")
        }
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
                               "privacy": "Read-only, same-user diagnostics. No raw logs or guest inputs."])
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
                "retry": session.retry.rawValue, "retry_count": session.retryCount, "resize_mode": session.resize.rawValue]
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

    private static func validID(_ id: Any) -> Bool {
        if let text = id as? String { return text.utf8.count <= 256 }
        guard let n = id as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() else { return false }
        let v = n.doubleValue
        return v.isFinite && v.rounded(.towardZero) == v && abs(v) <= 9_007_199_254_740_991
    }
}
