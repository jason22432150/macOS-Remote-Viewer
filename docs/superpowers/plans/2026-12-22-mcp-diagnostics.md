# Implementation plan: local MCP diagnostics

1. Test sanitized session fields with synthetic fixtures, default-off decoding, bounded events, closed IDs, stale heartbeat, and deterministic diagnosis. Implement `MCPDiagnostics.swift` as value types and a MainActor sampler.
2. Test Unix-socket round trips and rejection of bad permissions, symlinks, FIFOs, malformed snapshots and stale heartbeat. Implement `MCPDiagnosticsSocket.swift` with a fixed endpoint, private directory, UID checks, finite I/O, process lock and no request listener/parser.
3. Exercise the server over NDJSON stdio with a synthetic publisher. Verify modern discovery, legacy initialization, all six tools, scope, shape, ID/limit validation, JSON-RPC errors, oversized input, EOF, and that injected data/paths do not cross the trust boundary. Implement `MCPStdio.swift`; keep package development launch and actual App launch on that entry.
4. Integrate the default-off preference, localized opt-in UI, App-only publish lifecycle and sanitized controller sampling. Add only source references needed by App target. Add packaged-native entry-point smoke to existing App CI, preserving release gating and audit steps. Document Codex/Claude usage and limits.
5. Run native Swift tests and standalone stdio acceptance, validate the packaged executable in CI, review the diff and publish a draft PR only.
