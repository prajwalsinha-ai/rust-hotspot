import io
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import rust_hotspot as hs
from rust_hotspot import cli, mcp_server

ROOT = Path(__file__).parent.parent
SLOW = ("def fib(n):\n    if n < 2:\n        return n\n"
        "    return fib(n - 1) + fib(n - 2)\n\n"
        "if __name__ == '__main__':\n    print(fib(18))\n")


def make(tmp_path):
    p = tmp_path / "slow.py"
    p.write_text(SLOW)
    return p


def run_cli(capsys, argv):
    code = cli.main(argv)
    return code, json.loads(capsys.readouterr().out)


def test_cli_transpile_and_supported(tmp_path, capsys):
    code, out = run_cli(capsys, ["transpile", str(make(tmp_path)), "fib"])
    assert code == 0 and "pub fn fib" in out["rust"]
    code, out = run_cli(capsys, ["supported"])
    assert code == 0 and out["supported"]


def test_cli_sample_and_list(tmp_path, capsys):
    code, out = run_cli(capsys, ["sample", str(make(tmp_path))])
    assert code == 0 and out["method"] == "sampling"
    cfg = str(tmp_path / "c.json")
    run_cli(capsys, ["toggle", "fib", "on", "--config", cfg])
    code, out = run_cli(capsys, ["list", "--config", cfg])
    assert out["fib"]["fast_enabled"] is True


def test_cli_unknown_function_errors(tmp_path, capsys):
    code, out = run_cli(capsys, ["transpile", str(make(tmp_path)), "nope"])
    assert code == 1 and "error" in out


def test_cli_module_entrypoint(tmp_path):
    proc = subprocess.run([sys.executable, "-m", "rust_hotspot", "demo"],
                          cwd=ROOT, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["verify_ok"]


def test_mcp_initialize_and_tools_list():
    resp = mcp_server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert resp["result"]["serverInfo"]["name"] == "rust-hotspot"
    resp = mcp_server.handle_message(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = [t["name"] for t in resp["result"]["tools"]]
    assert {"profile", "port", "verify", "bench", "toggle"} <= set(names)


def test_mcp_tool_call_transpile(tmp_path):
    resp = mcp_server.handle_message({
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "transpile",
                   "arguments": {"path": str(make(tmp_path)),
                                 "function": "fib"}}})
    assert resp["result"]["isError"] is False
    payload = json.loads(resp["result"]["content"][0]["text"])
    assert "pub fn fib" in payload["rust"]


def test_mcp_toggle_requires_verify(tmp_path):
    resp = mcp_server.handle_message({
        "jsonrpc": "2.0", "id": 4, "method": "tools/call",
        "params": {"name": "toggle",
                   "arguments": {"function": "fib", "enabled": True,
                                 "config": str(tmp_path / "c.json")}}})
    assert resp["result"]["isError"] is True


def test_mcp_unknown_method_and_notification():
    resp = mcp_server.handle_message(
        {"jsonrpc": "2.0", "id": 5, "method": "nope/nope"})
    assert resp["error"]["code"] == -32601
    assert mcp_server.handle_message(
        {"method": "notifications/initialized"}) is None


def test_mcp_serve_stdio_roundtrip():
    lines = "\n".join(json.dumps(m) for m in [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "ping"},
    ]) + "\n"
    out = io.StringIO()
    assert mcp_server.serve(io.StringIO(lines), out) == 0
    responses = [json.loads(line) for line in out.getvalue().splitlines()]
    assert [r["id"] for r in responses] == [1, 2]


def test_demo_rust_without_cargo_is_honest(tmp_path, monkeypatch):
    monkeypatch.setattr("rust_hotspot.transpiler.shutil.which",
                        lambda name: None)
    result = hs.demo_rust(str(tmp_path / "demo"))
    assert result["ok"] is False
    assert "cargo not found" in result["error"]
    assert result["expected"] == ["55", "610", "6765"]
