import Dispatch
import Foundation
import XCTest
@testable import MacRemoteViewerCore

final class MCPStdioTests: XCTestCase {
    func testSyntheticSocketThroughRealStdioPipes() throws {
        let folder = "/private/tmp/mrv-stdio-" + UUID().uuidString.prefix(8)
        defer { try? FileManager.default.removeItem(atPath: folder) }
        let endpoint = MCPSocketEndpoint(directory: folder)
        let publisher = try MCPDiagnosticsSocket(endpoint: endpoint)
        defer { publisher.stop() }
        let id = UUID()
        let now = MCPDiagnosticsSnapshot.now
        var state = MCPDiagnosticsJournal()
        state.update([.init(id: id, phase: .connected, firstFrame: .delayed, agent: .monitorsSupported,
                            retry: .exhausted, requested: .init(width: 1920, height: 1080),
                            reported: .init(width: 1280, height: 720))], at: now)
        publisher.publish(state.snapshot(at: now))
        let input = Pipe(), output = Pipe()
        let done = DispatchSemaphore(value: 0)
        DispatchQueue.global().async {
            var rpc = MCPStdio(endpoint: endpoint)
            rpc.run(input: input.fileHandleForReading, output: output.fileHandleForWriting)
            try? output.fileHandleForWriting.close()
            done.signal()
        }
        func request(_ id: Int, _ method: String, _ params: [String: Any] = [:]) -> [String: Any] {
            ["jsonrpc": "2.0", "id": id, "method": method, "params": params]
        }
        let meta: [String: Any] = ["io.modelcontextprotocol/protocolVersion": "2026-07-28",
                                  "io.modelcontextprotocol/clientCapabilities": [:]]
        var all = [
            request(1, "server/discover", ["_meta": meta]),
            request(2, "tools/list", ["_meta": meta]),
            request(3, "tools/call", ["_meta": meta, "name": "diagnose_session",
                                    "arguments": ["session_id": id.uuidString]]),
            request(4, "tools/call", ["_meta": meta, "name": "get_recent_events",
                                    "arguments": ["limit": true]]),
            request(5, "tools/call", ["_meta": meta, "name": "get_resolution_status",
                                    "arguments": ["session_id": UUID().uuidString]]),
            request(6, "tools/call", ["_meta": meta, "name": "list_sessions",
                                    "arguments": ["path": "/tmp/DO_NOT_ECHO_TEST"]]),
            request(7, "tools/call", ["_meta": meta, "name": "exec"]),
            request(8, "initialize", ["protocolVersion": "2025-03-26", "capabilities": [:],
                                      "clientInfo": ["name": "test", "version": "1"]]),
            ["jsonrpc": "2.0", "method": "notifications/initialized"],
            request(9, "tools/list"), request(10, "ping")
        ]
        all.append(request(11, "tools/list", ["_meta": ["io.modelcontextprotocol/protocolVersion": "1900-01-01"]]))
        all.append(request(12, "tools/list", ["_meta": ["io.modelcontextprotocol/protocolVersion": "2026-07-28"]]))
        all.append(request(13, "server/discover", ["_meta": meta, "path": "/tmp/DO_NOT_ECHO_TEST"]))
        let checks = ["get_app_info", "list_sessions", "get_connection_status", "get_resolution_status", "get_recent_events"]
        for (index, name) in checks.enumerated() {
            all.append(request(14 + index, "tools/call", ["_meta": meta, "name": name,
                               "arguments": index < 2 ? [:] : ["session_id": id.uuidString]]))
        }
        var requests = Data()
        for item in all {
            requests.append(try JSONSerialization.data(withJSONObject: item))
            requests.append(10)
        }
        requests.append(Data(repeating: 97, count: 32_769))
        requests.append(10)
        let requestBytes = requests
        DispatchQueue.global().async {
            try? input.fileHandleForWriting.write(contentsOf: requestBytes)
            try? input.fileHandleForWriting.close()
        }
        let data = output.fileHandleForReading.readDataToEndOfFile()
        XCTAssertEqual(done.wait(timeout: .now() + 2), .success)
        XCTAssertFalse(String(decoding: data, as: UTF8.self).contains("DO_NOT_ECHO_TEST"))
        let replies = try data.split(separator: 10).map { try XCTUnwrap(JSONSerialization.jsonObject(with: Data($0)) as? [String: Any]) }
        XCTAssertEqual(replies.count, 19)
        guard replies.count == 19 else { return }
        let discovery = try XCTUnwrap(replies[0]["result"] as? [String: Any])
        XCTAssertEqual(discovery["supportedVersions"] as? [String], ["2026-07-28"])
        let catalog = try XCTUnwrap(replies[1]["result"] as? [String: Any])
        let tools = try XCTUnwrap(catalog["tools"] as? [[String: Any]])
        XCTAssertEqual(Set(tools.compactMap { $0["name"] as? String }),
                       ["get_app_info", "list_sessions", "get_connection_status", "get_resolution_status",
                        "get_recent_events", "diagnose_session"])
        let diagnosis = try XCTUnwrap((replies[2]["result"] as? [String: Any])?["structuredContent"] as? [String: Any])
        XCTAssertEqual((diagnosis["possible_causes"] as? [[String: String]])?.map { $0["code"] },
                       ["resolutionNotApplied", "firstFrameDelayed"])
        XCTAssertEqual((replies[3]["error"] as? [String: Any])?["code"] as? Int, -32602)
        XCTAssertEqual((replies[4]["result"] as? [String: Any])?["isError"] as? Bool, true)
        XCTAssertEqual((replies[5]["error"] as? [String: Any])?["code"] as? Int, -32602)
        XCTAssertEqual((replies[6]["error"] as? [String: Any])?["code"] as? Int, -32602)
        XCTAssertEqual((replies[7]["result"] as? [String: Any])?["protocolVersion"] as? String, "2025-03-26")
        XCTAssertEqual((replies[10]["error"] as? [String: Any])?["code"] as? Int, -32022)
        XCTAssertEqual((replies[11]["error"] as? [String: Any])?["code"] as? Int, -32602)
        XCTAssertEqual((replies[12]["error"] as? [String: Any])?["code"] as? Int, -32602)
        func payload(_ index: Int) throws -> [String: Any] {
            try XCTUnwrap((replies[index]["result"] as? [String: Any])?["structuredContent"] as? [String: Any])
        }
        XCTAssertEqual(try payload(13)["diagnostics"] as? String, "live")
        XCTAssertEqual((try payload(14)["sessions"] as? [[String: String]])?.first?["session_id"], id.uuidString)
        XCTAssertEqual(try payload(15)["first_frame"] as? String, "delayed")
        XCTAssertEqual((try payload(16)["guest_reported"] as? [String: Int])?["width"], 1280)
        XCTAssertEqual((try payload(16)["requested"] as? [String: Int])?["width"], 1920)
        XCTAssertTrue((try payload(17)["events"] as? [[String: Any]])?.contains {
            ($0["dimensions"] as? [String: Int])?["width"] == 1920
        } == true)
        XCTAssertEqual((replies[18]["error"] as? [String: Any])?["code"] as? Int, -32700)
    }
}
