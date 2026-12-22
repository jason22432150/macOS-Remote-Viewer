import Darwin
import MacRemoteViewerCore

guard CommandLine.arguments.dropFirst().elementsEqual(["--mcp"]) else { exit(64) }
MCPDiagnosticsCommand.run(version: nil)
