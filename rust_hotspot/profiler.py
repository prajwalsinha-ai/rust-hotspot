"""Profiling: exact counts with cProfile, plus a sampling profiler.

cProfile tells you exact call counts and times but adds overhead to every
call. The sampling profiler instead wakes up on a timer, looks at what
each thread is doing, and counts samples per function. It is rougher but
barely slows the program down, which matters when the hot function is
called millions of times.

Both feed the same ranking: total time, weighted by how portable the
function looks. A slow function that is pure numeric loops is a great
Rust candidate. A slow function that mostly waits on the network is not.
"""
import ast
import cProfile
import io
import pstats
import sys
import threading
import time
from collections import Counter
from pathlib import Path

from .loader import parse_source, read_source, top_level_functions


def portability(tree_node):
    """Score 0..100 how easy a function is to rebuild in Rust."""
    score, reasons = 50, []
    src = ast.dump(tree_node)
    for bad, why in [("Import", "imports"), ("Global", "globals"),
                     ("Yield", "generator"), ("Await", "async"),
                     ("ClassDef", "nested class"), ("Lambda", "lambda")]:
        if bad in src:
            score -= 20
            reasons.append(f"uses {why}")
    calls = [n for n in ast.walk(tree_node) if isinstance(n, ast.Call)]
    ext = [c for c in calls if isinstance(c.func, ast.Attribute)]
    if ext:
        score -= min(30, 10 * len(ext))
        reasons.append("calls library methods")
    loops = sum(1 for n in ast.walk(tree_node)
                if isinstance(n, (ast.For, ast.While)))
    if loops:
        score += min(30, 10 * loops)
        reasons.append(f"{loops} loop(s), good Rust candidate")
    if any(isinstance(n, ast.BinOp) for n in ast.walk(tree_node)):
        score += 10
        reasons.append("numeric arithmetic")
    if any(isinstance(n, ast.Subscript) for n in ast.walk(tree_node)):
        score += 5
        reasons.append("indexes a list, portable")
    args = tree_node.args.args if isinstance(tree_node, ast.FunctionDef) else []
    if args and all(a.annotation is not None for a in args):
        score += 5
        reasons.append("typed arguments")
    return max(0, min(100, score)), reasons


# Backwards compatible private name from the single file version.
_portability = portability


def _run_file(path, argv=None):
    """Execute a file as __main__, capturing stdout. Returns the output."""
    path = Path(path)
    code = compile(read_source(path), str(path), "exec")
    globs = {"__name__": "__main__", "__file__": str(path)}
    old_argv, old_stdout = sys.argv, sys.stdout
    buf = io.StringIO()
    sys.argv = [str(path)] + list(argv or [])
    sys.stdout = buf
    try:
        exec(code, globs)
    finally:
        sys.stdout = old_stdout
        sys.argv = old_argv
    return buf.getvalue()


def _rank(rows):
    for row in rows:
        row["priority"] = round(
            row["total_seconds"] * (0.3 + row["portability"] / 100), 6)
    rows.sort(key=lambda r: -r["priority"])
    return rows


def profile_file(path, argv=None):
    """Run a file under cProfile and rank its own functions."""
    path = Path(path)
    funcs = top_level_functions(parse_source(read_source(path)))
    # also allow nested helpers to show up if they were called
    tree = parse_source(read_source(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            funcs.setdefault(node.name, node)
    pr = cProfile.Profile()
    output = ""
    code = compile(read_source(path), str(path), "exec")
    globs = {"__name__": "__main__", "__file__": str(path)}
    old_argv, old_stdout = sys.argv, sys.stdout
    buf = io.StringIO()
    sys.argv = [str(path)] + list(argv or [])
    sys.stdout = buf
    try:
        pr.enable()
        exec(code, globs)
        pr.disable()
    finally:
        sys.stdout = old_stdout
        sys.argv = old_argv
    output = buf.getvalue()
    stats = pstats.Stats(pr)
    rows = []
    for (fname, line, name), (cc, nc, tt, ct, _c) in stats.stats.items():
        if Path(fname).resolve() != path.resolve() and fname != str(path):
            continue
        if name not in funcs:
            continue
        score, reasons = portability(funcs[name])
        rows.append({"function": name, "calls": nc,
                     "total_seconds": round(ct, 6),
                     "self_seconds": round(tt, 6),
                     "portability": score, "reasons": reasons, "line": line})
    rows = _rank(rows)
    total = sum(r["self_seconds"] for r in rows) or 0.0
    for row in rows:
        row["share"] = round(row["self_seconds"] / total, 4) if total else 0.0
    return {"file": str(path), "method": "cprofile",
            "output": output.strip(), "hotspots": rows,
            "recommendation": rows[0]["function"] if rows else None}


def profile_callable(fn, *args, **kwargs):
    """Profile one callable call with cProfile. Returns (result, report)."""
    pr = cProfile.Profile()
    pr.enable()
    try:
        result = fn(*args, **kwargs)
    finally:
        pr.disable()
    stats = pstats.Stats(pr)
    rows = []
    for (fname, line, name), (cc, nc, tt, ct, _c) in stats.stats.items():
        rows.append({"function": name, "file": fname, "line": line,
                     "calls": nc, "total_seconds": round(ct, 6),
                     "self_seconds": round(tt, 6)})
    rows.sort(key=lambda r: -r["self_seconds"])
    return result, {"method": "cprofile", "functions": rows[:20]}


class SamplingProfiler:
    """Timer based sampling profiler.

    A background thread wakes every `interval` seconds and records the
    innermost frame of every other thread. Use as a context manager
    around the workload you care about.
    """

    def __init__(self, interval=0.005, only_file=None):
        self.interval = interval
        self.only_file = str(Path(only_file).resolve()) if only_file else None
        self.samples = Counter()
        self.total_samples = 0
        self._stop = threading.Event()
        self._thread = None
        self.elapsed = 0.0

    def _sample_once(self):
        me = threading.get_ident()
        for tid, frame in sys._current_frames().items():
            if tid == me:
                continue
            code = frame.f_code
            if self.only_file and str(Path(code.co_filename).resolve()) \
                    != self.only_file:
                continue
            self.samples[(code.co_filename, code.co_firstlineno,
                          code.co_name)] += 1
            self.total_samples += 1

    def _run(self):
        while not self._stop.wait(self.interval):
            self._sample_once()

    def start(self):
        self._started = time.perf_counter()
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="hotspot-sampler")
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        self.elapsed = time.perf_counter() - getattr(self, "_started",
                                                     time.perf_counter())
        return self.report()

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()
        return False

    def report(self):
        rows = []
        for (fname, line, name), count in self.samples.most_common():
            rows.append({
                "function": name, "file": fname, "line": line,
                "samples": count,
                "share": round(count / self.total_samples, 4)
                if self.total_samples else 0.0,
                "estimated_seconds": round(count * self.interval, 6),
            })
        return {"method": "sampling", "interval": self.interval,
                "total_samples": self.total_samples,
                "elapsed_seconds": round(self.elapsed, 6),
                "hotspots": rows,
                "recommendation": rows[0]["function"] if rows else None}


def sample_file(path, argv=None, interval=0.002):
    """Run a file while sampling it, then rank with portability scores."""
    path = Path(path)
    funcs = top_level_functions(parse_source(read_source(path)))
    profiler = SamplingProfiler(interval=interval, only_file=path)
    with profiler:
        output = _run_file(path, argv)
    report = profiler.report()
    rows = []
    for row in report["hotspots"]:
        if row["function"] not in funcs:
            continue
        score, reasons = portability(funcs[row["function"]])
        rows.append({"function": row["function"], "samples": row["samples"],
                     "share": row["share"],
                     "total_seconds": row["estimated_seconds"],
                     "self_seconds": row["estimated_seconds"],
                     "portability": score, "reasons": reasons,
                     "line": row["line"]})
    rows = _rank(rows)
    return {"file": str(path), "method": "sampling",
            "output": output.strip(), "hotspots": rows,
            "total_samples": report["total_samples"],
            "recommendation": rows[0]["function"] if rows else None}
