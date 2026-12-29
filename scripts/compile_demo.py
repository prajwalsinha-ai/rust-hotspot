#!/usr/bin/env python3
"""Compile generated Rust for the examples and compare with Python.

Used by CI, where cargo is installed. Exits non-zero if cargo is
missing or any Rust output differs from the Python result.
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from rust_hotspot import build_and_run_crate, generate_crate, load_function

ROOT = Path(__file__).parent.parent
CASES = [
    ("examples/slow.py", "fib", [[10], [15], [20]]),
    ("examples/slow.py", "total_upto", [[10], [100]]),
    ("examples/lists.py", "sum_squares", [[[1, 2, 3, 4]], [[5, 5]]]),
    ("examples/lists.py", "count_even", [[[1, 2, 3, 4]], [[7, 9]]]),
    ("examples/lists.py", "evens", [[10], [7]]),
    ("examples/floats.py", "clamp", [[12.5, 0.0, 10.0], [-1.0, 0.0, 10.0]]),
    ("examples/floats.py", "average", [[[1.0, 2.0, 3.0]]]),
]


def python_expected(path, name, calls):
    fn, _ = load_function(path, name)
    out = []
    for args in calls:
        value = fn(*args)
        if isinstance(value, list):
            out.append("[" + ", ".join(str(v) for v in value) + "]")
        elif isinstance(value, float):
            out.append(repr(value))
        else:
            out.append(str(value))
    return out


def main():
    results = []
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        for rel, name, calls in CASES:
            path = ROOT / rel
            crate = generate_crate(path, name, Path(tmp) / name, calls)
            run = build_and_run_crate(crate["crate_dir"])
            expected = python_expected(path, name, calls)
            got = run.get("stdout", "").splitlines() if run.get("ok") else []
            match = got == expected
            ok = ok and match
            results.append({"function": name, "expected": expected,
                            "rust": got, "matches": match,
                            "error": None if run.get("ok")
                            else run.get("error") or run.get("stderr")})
    print(json.dumps({"ok": ok, "cases": results}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
