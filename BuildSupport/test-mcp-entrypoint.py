#!/usr/bin/env python3
"""Launch the packaged binary as a real local stdio client would. No GUI or VM."""
import argparse
import json
import subprocess
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--binary", type=Path, required=True)
args = parser.parse_args()
binary = str(args.binary.resolve(strict=True))

def rpc(seq, method, params=None):
    item = {"jsonrpc": "2.0", "id": seq, "method": method}
    if params is not None:
        item["params"] = params
    return item

def exchange(messages):
    result = subprocess.run([binary, "--mcp"], input="".join(json.dumps(m) + "\n" for m in messages),
                            encoding="utf-8", capture_output=True, timeout=8, check=True)
    assert not result.stderr.strip(), "Unexpected stderr from MCP executable"
    return [json.loads(line) for line in result.stdout.splitlines()]

names = {"get_app_info", "list_sessions", "get_connection_status", "get_resolution_status",
         "get_recent_events", "diagnose_session"}

modern = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {}}
discovery, catalog = exchange([rpc(1, "server/discover", {"_meta": modern}), rpc(2, "tools/list", {"_meta": modern})])
assert discovery["result"]["supportedVersions"] == ["2026-07-28"]
assert {tool["name"] for tool in catalog["result"]["tools"]} == names

legacy = {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "smoke", "version": "1"}}
ready = {"jsonrpc": "2.0", "method": "notifications/initialized"}
handshake, status, invalid = exchange([rpc(1, "initialize", legacy), ready,
                                     rpc(2, "tools/call", {"name": "get_app_info"}),
                                     rpc(3, "tools/call", {"name": "list_sessions", "arguments": {"path": "/etc/passwd"}})])
assert handshake["result"]["protocolVersion"] == "2025-11-25"
assert status["result"]["structuredContent"]["schema_version"] == 1
assert invalid["error"]["code"] == -32602
print("MRV_MCP_ENTRYPOINT_OK")
