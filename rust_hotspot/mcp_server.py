"""MCP server over stdio, standard library only.

Speaks newline delimited JSON-RPC 2.0 the way MCP clients expect:
initialize, tools/list, tools/call, ping. Tools wrap the same functions
the CLI uses, so an agent can profile a file, port the hotspot, verify
against recorded calls and only then toggle it on.
"""
import json
import sys

from .bench import bench
from .demo import demo
from .errors import HotspotError
from .optimized import port
from .profiler import profile_file, sample_file
from .registry import ToggleRegistry
from .transpiler import supported_constructs, transpile_rust
from .verify import verify

TOOLS = [
    {"name": "profile",
     "description": "Profile a Python file with cProfile and rank hotspots",
     "inputSchema": {"type": "object", "required": ["path"],
                     "properties": {"path": {"type": "string"}}}},
    {"name": "sample",
     "description": "Profile a Python file with the sampling profiler",
     "inputSchema": {"type": "object", "required": ["path"],
                     "properties": {"path": {"type": "string"}}}},
    {"name": "transpile",
     "description": "Transpile one numeric Python function to Rust source",
     "inputSchema": {"type": "object", "required": ["path", "function"],
                     "properties": {"path": {"type": "string"},
                                    "function": {"type": "string"}}}},
    {"name": "port",
     "description": "Write Rust source, a cargo crate and fast Python",
     "inputSchema": {"type": "object", "required": ["path", "function"],
                     "properties": {"path": {"type": "string"},
                                    "function": {"type": "string"},
                                    "out_dir": {"type": "string"}}}},
    {"name": "verify",
     "description": "Check fast vs original on every recorded call, "
                    "held-out included",
     "inputSchema": {"type": "object", "required": ["path", "function"],
                     "properties": {"path": {"type": "string"},
                                    "function": {"type": "string"},
                                    "records": {"type": "string"},
                                    "out_dir": {"type": "string"}}}},
    {"name": "bench",
     "description": "Benchmark original vs fast with median statistics",
     "inputSchema": {"type": "object", "required": ["path", "function"],
                     "properties": {"path": {"type": "string"},
                                    "function": {"type": "string"},
                                    "records": {"type": "string"},
                                    "out_dir": {"type": "string"}}}},
    {"name": "toggle",
     "description": "Switch a function on or off in the registry. "
                    "Switching on requires a passing verify report "
                    "passed as verify_report.",
     "inputSchema": {"type": "object",
                     "required": ["function", "enabled"],
                     "properties": {"function": {"type": "string"},
                                    "enabled": {"type": "boolean"},
                                    "config": {"type": "string"},
                                    "verify_report": {"type": "object"}}}},
    {"name": "supported",
     "description": "List what the Rust transpiler supports",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "demo",
     "description": "Run the end to end demo",
     "inputSchema": {"type": "object", "properties": {}}},
]


def call_tool(name, arguments=None):
    args = arguments or {}
    if name == "profile":
        return profile_file(args["path"])
    if name == "sample":
        return sample_file(args["path"])
    if name == "transpile":
        return {"function": args["function"],
                "rust": transpile_rust(args["path"], args["function"])}
    if name == "port":
        return port(args["path"], args["function"],
                    args.get("out_dir", "hotspot-out"))
    if name == "verify":
        return verify(args["path"], args["function"],
                      args.get("records", "hotspot-records.json"),
                      args.get("out_dir", "hotspot-out"))
    if name == "bench":
        return bench(args["path"], args["function"],
                     args.get("records", "hotspot-records.json"),
                     args.get("out_dir", "hotspot-out"))
    if name == "toggle":
        registry = ToggleRegistry(args.get("config", "hotspot.json"))
        return registry.set(args["function"], bool(args["enabled"]),
                            verify_report=args.get("verify_report"),
                            require_verify=bool(args["enabled"]))
    if name == "supported":
        return {"supported": supported_constructs()}
    if name == "demo":
        return demo()
    raise HotspotError(f"unknown tool {name}")


def handle_message(message):
    """Handle one JSON-RPC message. Returns a response dict or None."""
    method = message.get("method", "")
    msg_id = message.get("id")
    params = message.get("params") or {}
    if method.startswith("notifications/"):
        return None
    try:
        if method == "initialize":
            result = {
                "protocolVersion": params.get("protocolVersion", "2024-11-05"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "rust-hotspot", "version": "0.2.0"},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            output = call_tool(params.get("name"), params.get("arguments"))
            result = {"content": [{"type": "text",
                                   "text": json.dumps(output, indent=2,
                                                      default=str)}],
                      "isError": False}
        else:
            return {"jsonrpc": "2.0", "id": msg_id,
                    "error": {"code": -32601,
                              "message": f"method not found: {method}"}}
    except Exception as exc:  # noqa: BLE001, reported back to the client
        if method == "tools/call":
            result = {"content": [{"type": "text", "text": str(exc)}],
                      "isError": True}
        else:
            return {"jsonrpc": "2.0", "id": msg_id,
                    "error": {"code": -32000, "message": str(exc)}}
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def serve(stdin=None, stdout=None):
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        response = handle_message(message)
        if response is not None:
            stdout.write(json.dumps(response) + "\n")
            stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(serve())
