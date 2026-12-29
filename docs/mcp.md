# MCP server

```bash
python3 -m rust_hotspot mcp
```

Stdio transport, newline delimited JSON-RPC 2.0, standard library only.
Point any MCP client at that command.

Tools: `profile`, `sample`, `transpile`, `port`, `verify`, `bench`,
`toggle`, `supported`, `demo`.

One safety rule is built in. The `toggle` tool refuses to switch a
function on unless the caller passes a `verify_report` with
`switch_on_allowed` true, which only a verify run with zero mismatches
on every recorded call, held-out included, produces. An agent cannot
skip the gate by forgetting to run verify.

Typical agent flow: `profile` the file, `port` the recommended
function, `verify` it, `bench` it, then `toggle` it on with the verify
report attached.
