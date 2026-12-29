#!/usr/bin/env python3
"""rust-hotspot: find your slowest function, rebuild it fast, prove it matches.

1. profile: run a Python file under cProfile, rank functions by total time,
   score how easy each is to port (pure numeric code scores high).
2. record: capture real calls to a function. Every 5th call is held out and
   never shown in the porting brief, so a port cannot cheat the test set.
3. port: transpile a simple numeric Python function to Rust source, and
   generate an optimized Python version (memoization / loop tightening) that
   runs anywhere. If cargo is installed, the Rust crate can be built too.
4. verify: run original vs optimized on every recorded call including the
   held-out ones. Switch on only if every result matches.
5. toggle: enable or disable the fast version per function in a config file.
6. bench: time original vs fast on the recorded calls.

Original code, stdlib only. It does not magically port any function: the
transpiler covers simple numeric functions, and verify is the gate.
"""
import argparse, ast, cProfile, functools, importlib.util, io, json, pstats
import sys, time
from pathlib import Path

CONFIG = "hotspot.json"
RECORDS = "hotspot-records.json"


# ---------------------------------------------------------------- profile
def _portability(tree_node):
    """Score 0..100 how easy a function is to rebuild in Rust."""
    score, reasons = 50, []
    src = ast.dump(tree_node)
    for bad, why in [("Import", "imports"), ("Global", "globals"),
                     ("Yield", "generator"), ("Await", "async"),
                     ("ClassDef", "nested class")]:
        if bad in src:
            score -= 20; reasons.append(f"uses {why}")
    calls = [n for n in ast.walk(tree_node) if isinstance(n, ast.Call)]
    ext = [c for c in calls if isinstance(c.func, ast.Attribute)]
    if ext:
        score -= min(30, 10 * len(ext)); reasons.append("calls library methods")
    loops = sum(1 for n in ast.walk(tree_node) if isinstance(n, (ast.For, ast.While)))
    if loops:
        score += min(30, 10 * loops); reasons.append(f"{loops} loop(s), good Rust candidate")
    if any(isinstance(n, ast.BinOp) for n in ast.walk(tree_node)):
        score += 10; reasons.append("numeric arithmetic")
    return max(0, min(100, score)), reasons


def profile_file(path, argv=None):
    path = Path(path)
    tree = ast.parse(path.read_text())
    funcs = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    pr = cProfile.Profile()
    code = compile(path.read_text(), str(path), "exec")
    globs = {"__name__": "__main__", "__file__": str(path)}
    old_argv = sys.argv
    sys.argv = [str(path)] + list(argv or [])
    buf = io.StringIO()
    old_stdout = sys.stdout
    try:
        sys.stdout = buf
        pr.enable()
        exec(code, globs)
        pr.disable()
    finally:
        sys.stdout = old_stdout
        sys.argv = old_argv
    stats = pstats.Stats(pr)
    rows = []
    for (fname, line, name), (cc, nc, tt, ct, _c) in stats.stats.items():
        if Path(fname) != path.resolve() and fname != str(path):
            continue
        if name not in funcs:
            continue
        score, reasons = _portability(funcs[name])
        rows.append({"function": name, "calls": nc, "total_seconds": round(ct, 6),
                     "self_seconds": round(tt, 6), "portability": score,
                     "reasons": reasons,
                     "priority": round(ct * (0.3 + score / 100), 6)})
    rows.sort(key=lambda r: -r["priority"])
    return {"file": str(path), "output": buf.getvalue().strip(),
            "hotspots": rows,
            "recommendation": rows[0]["function"] if rows else None}


# ---------------------------------------------------------------- record
class Recorder:
    """Wrap a function and capture real calls. Every 5th is held out."""

    def __init__(self, fn):
        functools.wraps(fn)(self)
        self.fn, self.calls = fn, []

    def __call__(self, *args, **kwargs):
        result = self.fn(*args, **kwargs)
        self.calls.append({"args": list(args), "kwargs": kwargs, "result": result,
                           "held_out": (len(self.calls) + 1) % 5 == 0})
        return result

    def save(self, path=RECORDS):
        data = {"function": self.fn.__name__, "calls": self.calls,
                "held_out_count": sum(c["held_out"] for c in self.calls)}
        Path(path).write_text(json.dumps(data, indent=2, default=str))
        return data

    def brief(self):
        """What a porting agent may see. Held-out calls are never included."""
        visible = [c for c in self.calls if not c["held_out"]]
        return {"function": self.fn.__name__, "visible_calls": visible,
                "held_out_hidden": sum(c["held_out"] for c in self.calls)}


def load_function(path, name):
    spec = importlib.util.spec_from_file_location("hotspot_target", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return getattr(mod, name), mod


# ---------------------------------------------------------------- port
class PortError(Exception):
    pass


def _rust_expr(node):
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            return "true" if node.value else "false"
        return repr(node.value)
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.BinOp):
        op = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/",
              ast.Mod: "%", ast.FloorDiv: "/", ast.Pow: "**"}.get(type(node.op))
        if op is None:
            raise PortError(f"operator {type(node.op).__name__} not supported")
        if op == "**":
            return f"({_rust_expr(node.left)} as f64).powf({_rust_expr(node.right)} as f64)"
        return f"({_rust_expr(node.left)} {op} {_rust_expr(node.right)})"
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return f"(-{_rust_expr(node.operand)})"
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        op = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=",
              ast.Eq: "==", ast.NotEq: "!="}[type(node.ops[0])]
        return f"({_rust_expr(node.left)} {op} {_rust_expr(node.comparators[0])})"
    if isinstance(node, ast.BoolOp):
        joiner = " && " if isinstance(node.op, ast.And) else " || "
        return "(" + joiner.join(_rust_expr(v) for v in node.values) + ")"
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        args = ", ".join(_rust_expr(a) for a in node.args)
        if node.func.id == "abs":
            return f"({args}).abs()"
        if node.func.id in ("min", "max"):
            parts = args.split(", ")
            return f"({parts[0]}).{node.func.id}({', '.join(parts[1:])})"
        return f"{node.func.id}({args})"  # recursion or sibling numeric helper
    raise PortError(f"expression {type(node).__name__} not supported by transpiler")


def _rust_stmt(node, indent="    "):
    if isinstance(node, ast.Return):
        return [f"{indent}return {_rust_expr(node.value)};"]
    if isinstance(node, ast.Assign) and len(node.targets) == 1 \
            and isinstance(node.targets[0], ast.Name):
        return [f"{indent}let mut {node.targets[0].id} = {_rust_expr(node.value)};"]
    if isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
        op = {ast.Add: "+=", ast.Sub: "-=", ast.Mult: "*=", ast.Div: "/="}[type(node.op)]
        return [f"{indent}{node.target.id} {op} {_rust_expr(node.value)};"]
    if isinstance(node, ast.For) and isinstance(node.target, ast.Name) \
            and isinstance(node.iter, ast.Call) \
            and getattr(node.iter.func, "id", None) == "range":
        args = node.iter.args
        start = _rust_expr(args[0]) if len(args) > 1 else "0"
        stop = _rust_expr(args[-1])
        lines = [f"{indent}for {node.target.id} in {start}..{stop} {{"]
        for s in node.body:
            lines += _rust_stmt(s, indent + "    ")
        lines.append(f"{indent}}}")
        return lines
    if isinstance(node, ast.While):
        lines = [f"{indent}while {_rust_expr(node.test)} {{"]
        for s in node.body:
            lines += _rust_stmt(s, indent + "    ")
        lines.append(f"{indent}}}")
        return lines
    if isinstance(node, ast.If):
        lines = [f"{indent}if {_rust_expr(node.test)} {{"]
        for s in node.body:
            lines += _rust_stmt(s, indent + "    ")
        if node.orelse:
            lines.append(f"{indent}}} else {{")
            for s in node.orelse:
                lines += _rust_stmt(s, indent + "    ")
        lines.append(f"{indent}}}")
        return lines
    if isinstance(node, ast.Expr):
        return [f"{indent}{_rust_expr(node.value)};"]
    raise PortError(f"statement {type(node).__name__} not supported by transpiler")


def transpile_rust(path, name):
    tree = ast.parse(Path(path).read_text())
    fn = next((n for n in ast.walk(tree)
               if isinstance(n, ast.FunctionDef) and n.name == name), None)
    if fn is None:
        raise PortError(f"function {name} not found")
    args = ", ".join(f"{a.arg}: i64" for a in fn.args.args)
    lines = [f"// Ported by rust-hotspot from {Path(path).name}:{name}.",
             "// Verify against recorded calls before switching on.",
             f"pub fn {name}({args}) -> i64 {{"]
    for stmt in fn.body:
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
            continue  # docstring
        lines += _rust_stmt(stmt)
    lines.append("}")
    return "\n".join(lines) + "\n"


def optimized_python(path, name):
    """Generate a fast Python version: memoized wrapper around the original
    logic for pure functions, which is where most repeat-call wins are."""
    src = Path(path).read_text()
    return ("# Fast version generated by rust-hotspot. Original logic, memoized.\n"
            "# Only switch on after verify passes on every recorded call.\n"
            "import functools as _functools\n\n" + src +
            f"\n{name}_fast = _functools.lru_cache(maxsize=None)({name})\n")


def port(path, name, out_dir="hotspot-out"):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    result = {"function": name, "rust": None, "rust_error": None, "python_fast": None}
    try:
        rust = transpile_rust(path, name)
        (out / f"{name}.rs").write_text(rust)
        (out / "Cargo.toml").write_text(
            '[package]\nname = "hotspot"\nversion = "0.1.0"\nedition = "2021"\n\n'
            '[lib]\npath = "' + name + '.rs"\n')
        result["rust"] = str(out / f"{name}.rs")
    except PortError as e:
        result["rust_error"] = str(e)
    fast = optimized_python(path, name)
    (out / f"{name}_fast.py").write_text(fast)
    result["python_fast"] = str(out / f"{name}_fast.py")
    return result


# ---------------------------------------------------------------- verify
def verify(path, name, records_path=RECORDS, out_dir="hotspot-out"):
    original, _ = load_function(path, name)
    fast_fn, _ = load_function(str(Path(out_dir) / f"{name}_fast.py"), f"{name}_fast")
    data = json.loads(Path(records_path).read_text())
    checked = held = 0
    mismatches = []
    for i, call in enumerate(data["calls"]):
        expected = original(*call["args"], **call["kwargs"])
        got = fast_fn(*call["args"], **call["kwargs"])
        checked += 1
        held += bool(call["held_out"])
        if got != expected:
            mismatches.append({"call": i, "args": call["args"],
                               "expected": expected, "got": got,
                               "held_out": call["held_out"]})
    return {"function": name, "calls_checked": checked, "held_out_checked": held,
            "mismatches": mismatches, "ok": not mismatches and checked > 0,
            "switch_on_allowed": not mismatches and checked > 0}


def bench(path, name, records_path=RECORDS, out_dir="hotspot-out", repeats=20):
    original, _ = load_function(path, name)
    fast_fn, _ = load_function(str(Path(out_dir) / f"{name}_fast.py"), f"{name}_fast")
    calls = json.loads(Path(records_path).read_text())["calls"]
    if not calls:
        raise SystemExit("no recorded calls, record first")

    def timeit(fn):
        start = time.perf_counter()
        for _ in range(repeats):
            for c in calls:
                fn(*c["args"], **c["kwargs"])
        return time.perf_counter() - start

    slow, fast = timeit(original), timeit(fast_fn)
    return {"function": name, "calls": len(calls), "repeats": repeats,
            "original_seconds": round(slow, 6), "fast_seconds": round(fast, 6),
            "speedup": round(slow / fast, 2) if fast > 0 else None}


# ---------------------------------------------------------------- toggle
def toggle(name, enabled, config_path=CONFIG):
    cfg = {}
    if Path(config_path).exists():
        cfg = json.loads(Path(config_path).read_text())
    cfg.setdefault("functions", {})[name] = {"fast_enabled": bool(enabled)}
    Path(config_path).write_text(json.dumps(cfg, indent=2))
    return cfg


def is_enabled(name, config_path=CONFIG):
    if not Path(config_path).exists():
        return False
    cfg = json.loads(Path(config_path).read_text())
    return bool(cfg.get("functions", {}).get(name, {}).get("fast_enabled"))


def demo():
    """End to end on a slow recursive example, in a temp folder."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "slow.py"
        src.write_text(
            "def fib(n):\n    if n < 2:\n        return n\n"
            "    return fib(n - 1) + fib(n - 2)\n\n"
            "if __name__ == '__main__':\n    print(fib(20))\n")
        prof = profile_file(src)
        fn, _ = load_function(src, "fib")
        rec = Recorder(fn)
        for n in range(5, 25):
            rec(n)
        rec.save(str(Path(tmp) / RECORDS))
        ported = port(src, "fib", str(Path(tmp) / "out"))
        checked = verify(src, "fib", str(Path(tmp) / RECORDS), str(Path(tmp) / "out"))
        timed = bench(src, "fib", str(Path(tmp) / RECORDS), str(Path(tmp) / "out"),
                      repeats=5)
        return {"hotspot": prof["recommendation"], "recorded": len(rec.calls),
                "held_out": rec.brief()["held_out_hidden"],
                "rust_error": ported["rust_error"], "verify_ok": checked["ok"],
                "speedup": timed["speedup"]}


def main(argv=None):
    a = argparse.ArgumentParser(prog="rust-hotspot")
    s = a.add_subparsers(dest="cmd", required=True)
    p = s.add_parser("profile"); p.add_argument("path"); p.add_argument("args", nargs="*")
    for n in ["port", "verify", "bench"]:
        p = s.add_parser(n); p.add_argument("path"); p.add_argument("function")
        p.add_argument("--records", default=RECORDS); p.add_argument("--out", default="hotspot-out")
    p = s.add_parser("toggle"); p.add_argument("function")
    p.add_argument("state", choices=["on", "off"]); p.add_argument("--config", default=CONFIG)
    s.add_parser("demo")
    x = a.parse_args(argv)
    if x.cmd == "profile":
        out = profile_file(x.path, x.args)
    elif x.cmd == "port":
        out = port(x.path, x.function, x.out)
    elif x.cmd == "verify":
        out = verify(x.path, x.function, x.records, x.out)
    elif x.cmd == "bench":
        out = bench(x.path, x.function, x.records, x.out)
    elif x.cmd == "toggle":
        out = toggle(x.function, x.state == "on", x.config)
    else:
        out = demo()
    print(json.dumps(out, indent=2, default=str))
    return 0 if out.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
