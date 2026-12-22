# Local read-only MCP diagnostics

Approved scope: six local tools: `get_app_info`, `list_sessions`, `get_connection_status`, `get_resolution_status`, `get_recent_events`, `diagnose_session`. No guest control, HTTP/TCP listener, command execution, arbitrary paths, clipboard reads, screenshot capture, hostnames/IPs, ticket data, titles, profile contents or raw log access. No behavior changes to connection, rendering, resize, retry, guest, or clipboard. Ship behind a persisted, default-off setting; managed activation and client configuration remain manual.

## Data and transport

An opt-in App publisher samples the workspace and emits only bounded value types, takes note of meaningful state transitions into an in-memory ring, and clears them on disable. Opaque UUIDs are generated exclusively here; app instance handles expire on restart, and closed session IDs/records disappear. Requested size means the most recently sent dimensions, not the viewport target; reported size and first rendered frame are separate. Retry status reflects the existing controller. Events are sampled diagnostics, not a lossless event log or persistent history. Diagnosis uses static recommendations with evidence, not authoritative root cause claims.

The production executable accepts exactly `--mcp` to run a JSON-RPC stdio server instead of AppKit. No separate installer, storage of snapshot data on disk, or new dependency. It reads a fresh single reply from the App on a private Unix-domain socket, with no input processed by the publisher. Socket data is limited, validated, and associated with the same user via kernel peer credentials. Fail closed if disabled, stale, gone, malformed, wrong owner/type/permissions, or session unknown. No claim to protect against malicious code already running under the same macOS user. The local AI client may send tool results to its model provider; the socket itself does not.

MCP supports stateless `2026-07-28` discovery and request metadata plus the `2025-11-25` / `2025-06-18` / `2025-03-26` initialize handshake for older clients. The schema and response are size-limited. Future additions are out of scope.
