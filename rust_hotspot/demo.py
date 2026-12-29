"""End to end demo on a slow recursive example, in a temp folder."""
import tempfile
from pathlib import Path

from .bench import bench
from .loader import load_function
from .optimized import port
from .profiler import profile_file
from .recorder import RECORDS, Recorder
from .transpiler import build_and_run_crate, generate_crate
from .verify import verify

DEMO_SOURCE = (
    "def fib(n):\n    if n < 2:\n        return n\n"
    "    return fib(n - 1) + fib(n - 2)\n\n"
    "def sum_squares(xs):\n    total = 0\n"
    "    for x in xs:\n        total += x * x\n    return total\n\n"
    "if __name__ == '__main__':\n    print(fib(20), sum_squares([1, 2, 3]))\n")


def demo():
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "slow.py"
        src.write_text(DEMO_SOURCE, encoding="utf-8")
        prof = profile_file(src)
        fn, _ = load_function(src, "fib")
        rec = Recorder(fn)
        for n in range(5, 25):
            rec(n)
        rec.save(str(Path(tmp) / RECORDS))
        ported = port(src, "fib", str(Path(tmp) / "out"),
                      demo_calls=[[10], [15], [20]])
        checked = verify(src, "fib", str(Path(tmp) / RECORDS),
                         str(Path(tmp) / "out"))
        timed = bench(src, "fib", str(Path(tmp) / RECORDS),
                      str(Path(tmp) / "out"), repeats=5, rounds=3)
        return {"hotspot": prof["recommendation"],
                "recorded": len(rec.calls),
                "held_out": rec.brief()["held_out_hidden"],
                "rust_error": ported["rust_error"],
                "verify_ok": checked["ok"],
                "speedup": timed["speedup"]}


def demo_rust(out_dir="hotspot-rust-demo"):
    """Generate the demo crate and compile it if cargo is available.

    Compares the Rust binary output with Python for the same inputs.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    src = out / "slow.py"
    src.write_text(DEMO_SOURCE, encoding="utf-8")
    fib_calls = [[10], [15], [20]]
    crate = generate_crate(src, "fib", out / "crate", fib_calls)
    fn, _ = load_function(src, "fib")
    expected = [str(fn(*args)) for args in fib_calls]
    run = build_and_run_crate(crate["crate_dir"])
    got = run.get("stdout", "").splitlines() if run.get("ok") else []
    return {"crate_dir": crate["crate_dir"], "expected": expected,
            "rust_output": got, "matches": got == expected,
            "cargo": run.get("cargo"), "ok": bool(run.get("ok")),
            "error": None if run.get("ok") else
            (run.get("error") or run.get("stderr") or None)}
