import Foundation
import XCTest
@testable import MacRemoteViewerCore

final class MCPSetupGuideTests: XCTestCase {
    func testAllClientsHaveLocalizedStepsAndCorrectDestinations() {
        XCTAssertEqual(MCPSetupGuide.Client.allCases, [.codex, .cursor, .claude])
        let guide = MCPSetupGuide(executablePath: nil)
        for client in MCPSetupGuide.Client.allCases {
            let code = guide.snippets(for: client)
            XCTAssertFalse(code.isEmpty)
            XCTAssertTrue(code.allSatisfy { $0.text.contains("--mcp") })
            let zh = L10n.string(client.steps, language: .zhHant)
            let english = L10n.string(client.steps, language: .english)
            XCTAssertNotEqual(zh, english)
            XCTAssertTrue(zh.contains("get_app_info"))
            XCTAssertTrue(english.contains("get_app_info"))
            XCTAssertEqual(client.docs.first?.url.scheme, "https")
        }
        XCTAssertEqual(guide.snippets(for: .codex).map(\.id), [.codexCLI, .codexTOML])
        XCTAssertEqual(guide.snippets(for: .cursor).map(\.id), [.cursorJSON])
        XCTAssertEqual(guide.snippets(for: .claude).map(\.id), [.claudeCode, .claudeDesktop])
        XCTAssertTrue(guide.snippets(for: .codex).last!.text.contains("~/.codex/config.toml") == false)
        XCTAssertTrue(guide.snippets(for: .cursor).first!.destination.contains("~/.cursor/mcp.json"))
        XCTAssertTrue(guide.snippets(for: .claude).last!.destination.contains("claude_desktop_config.json"))
        XCTAssertEqual(guide.executablePath, MCPSetupGuide.defaultExecutable)
    }

    func testPathEscapesForShellAndRoundTripsInJSON() throws {
        let path = "/Applications/O'Brien \"Test\" \\ $beta/Mac Remote Viewer"
        let guide = MCPSetupGuide(executablePath: path)
        let cli = guide.snippets(for: .codex)[0].text
        XCTAssertTrue(cli.contains("codex mcp add mac_remote_viewer -- "))
        XCTAssertTrue(cli.contains("'\\''"))
        XCTAssertTrue(cli.contains(" --mcp"))
        let claude = guide.snippets(for: .claude)[0].text
        XCTAssertTrue(claude.hasPrefix("claude mcp add --transport stdio --scope local mac-remote-viewer -- "))
        for text in [guide.snippets(for: .cursor)[0].text, guide.snippets(for: .claude)[1].text] {
            let root = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any])
            let servers = try XCTUnwrap(root["mcpServers"] as? [String: [String: Any]])
            let server = try XCTUnwrap(servers["mac-remote-viewer"])
            XCTAssertEqual(server["command"] as? String, path)
            XCTAssertEqual(server["args"] as? [String], ["--mcp"])
        }
        let toml = guide.snippets(for: .codex)[1].text
        XCTAssertTrue(toml.contains("[mcp_servers.mac_remote_viewer]"))
        XCTAssertTrue(toml.contains("args = [\"--mcp\"]"))
        XCTAssertTrue(toml.contains("\\\"Test\\\""))
    }

    func testNoRelativeOrMalformedExecutablePath() {
        for path in ["", "~/.local/bin", "relative", "/tmp/name\nargs"] {
            XCTAssertEqual(MCPSetupGuide(executablePath: path).executablePath, MCPSetupGuide.defaultExecutable)
        }
    }
}
