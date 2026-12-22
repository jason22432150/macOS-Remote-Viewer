import Foundation

/// Documentation only: no process execution, preferences, or client config writes.
struct MCPSetupGuide {
    static let defaultExecutable = "/Applications/Mac Remote Viewer.app/Contents/MacOS/Mac Remote Viewer"
    // The existing guide is linked by a commit that remains valid if the draft branch is later deleted.
    static let detailedGuide = URL(string: "https://github.com/jason22432150/macOS-Remote-Viewer/blob/b82345c886c6054aa4f0639ec413fb26f6413f85/docs/mcp-installation.md")!

    enum Client: String, CaseIterable, Identifiable {
        case codex = "Codex", cursor = "Cursor", claude = "Claude"
        var id: Self { self }

        var steps: L10nKey {
            switch self {
            case .codex: .mcpGuideCodexSteps
            case .cursor: .mcpGuideCursorSteps
            case .claude: .mcpGuideClaudeSteps
            }
        }

        var docs: [Doc] {
            switch self {
            case .codex:
                [.init(id: "Codex", url: URL(string: "https://learn.chatgpt.com/docs/extend/mcp?surface=cli")!)]
            case .cursor:
                [.init(id: "Cursor", url: URL(string: "https://cursor.com/zh-Hant/guides/coding-agent-mcp")!)]
            case .claude:
                [.init(id: "Claude Code", url: URL(string: "https://code.claude.com/docs/en/mcp")!),
                 .init(id: "Claude Desktop", url: URL(string: "https://modelcontextprotocol.io/docs/2026-07-28/develop/connect-local-servers")!)]
            }
        }
    }

    struct Doc: Identifiable {
        let id: String
        let url: URL
    }

    struct Snippet: Identifiable {
        enum ID: String {
            case codexCLI, codexTOML, cursorJSON, claudeCode, claudeDesktop
        }

        let id: ID
        let title: String
        let destination: String
        let text: String
    }

    let executablePath: String

    init(executablePath: String?) {
        if let executablePath, executablePath.hasPrefix("/"),
           !executablePath.unicodeScalars.contains(where: { CharacterSet.controlCharacters.contains($0) }) {
            self.executablePath = executablePath
        } else {
            self.executablePath = Self.defaultExecutable
        }
    }

    func snippets(for client: Client) -> [Snippet] {
        let shell = "'" + executablePath.replacingOccurrences(of: "'", with: "'\\''") + "'"
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.withoutEscapingSlashes]
        let encoded = (try? encoder.encode(executablePath))
            ?? Data((String(reflecting: Self.defaultExecutable)).utf8)
        let quoted = String(decoding: encoded, as: UTF8.self)
        let json = """
            {
              "mcpServers": {
                "mac-remote-viewer": {
                  "command": \(quoted),
                  "args": ["--mcp"]
                }
              }
            }
            """
        switch client {
        case .codex:
            return [
                .init(id: .codexCLI, title: "Codex CLI", destination: "Terminal",
                      text: "codex mcp add mac_remote_viewer -- \(shell) --mcp"),
                .init(id: .codexTOML, title: "Codex TOML", destination: "~/.codex/config.toml",
                      text: """
                        [mcp_servers.mac_remote_viewer]
                        command = \(quoted)
                        args = ["--mcp"]
                        """)
            ]
        case .cursor:
            return [.init(id: .cursorJSON, title: "Cursor JSON",
                          destination: "~/.cursor/mcp.json  /  .cursor/mcp.json", text: json)]
        case .claude:
            return [
                .init(id: .claudeCode, title: "Claude Code", destination: "Terminal",
                      text: "claude mcp add --transport stdio --scope local mac-remote-viewer -- \(shell) --mcp"),
                .init(id: .claudeDesktop, title: "Claude Desktop JSON",
                      destination: "~/Library/Application Support/Claude/claude_desktop_config.json", text: json)
            ]
        }
    }
}
