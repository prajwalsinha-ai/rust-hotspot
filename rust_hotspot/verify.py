"""Verification: the gate before anything is switched on.

Runs original vs fast on every recorded call, held-out included. One
mismatch and switching on is refused. Floats compare with a tolerance,
exceptions must match by type, and the report separates visible from
held-out results so a port that only fits the visible calls is obvious.
"""
import math
from pathlib import Path

from .loader import load_function
from .recorder import RECORDS, load_records


def results_match(expected, got, rel_tol=1e-9, abs_tol=1e-12):
    if isinstance(expected, float) or isinstance(got, float):
        try:
            return math.isclose(float(expected), float(got),
                                rel_tol=rel_tol, abs_tol=abs_tol)
        except (TypeError, ValueError):
            return False
    if isinstance(expected, (list, tuple)) and isinstance(got, (list, tuple)):
        return len(expected) == len(got) and all(
            results_match(e, g, rel_tol, abs_tol)
            for e, g in zip(expected, got))
    return expected == got


def verify_callable(original, fast, calls, rel_tol=1e-9, max_mismatches=20):
    checked = held = held_failed = 0
    mismatches = []
    for i, call in enumerate(calls):
        args = call.get("args", [])
        kwargs = call.get("kwargs", {})
        held_out = bool(call.get("held_out"))
        checked += 1
        held += held_out
        try:
            expected = original(*args, **kwargs)
            expected_error = None
        except Exception as exc:  # noqa: BLE001, comparing behaviour
            expected, expected_error = None, type(exc).__name__
        try:
            got = fast(*args, **kwargs)
            got_error = None
        except Exception as exc:  # noqa: BLE001
            got, got_error = None, type(exc).__name__
        if expected_error or got_error:
            ok = expected_error == got_error
        else:
            ok = results_match(expected, got, rel_tol=rel_tol)
        if not ok:
            held_failed += held_out
            if len(mismatches) < max_mismatches:
                mismatches.append({
                    "call": i, "args": args, "kwargs": kwargs,
                    "expected": expected, "got": got,
                    "expected_error": expected_error, "got_error": got_error,
                    "held_out": held_out,
                })
    failed = len(mismatches)
    return {
        "calls_checked": checked,
        "held_out_checked": held,
        "visible_checked": checked - held,
        "mismatches": mismatches,
        "mismatch_count": failed,
        "held_out_mismatches": held_failed,
        "ok": failed == 0 and checked > 0,
        "switch_on_allowed": failed == 0 and checked > 0,
    }


def verify(path, name, records_path=RECORDS, out_dir="hotspot-out",
           rel_tol=1e-9):
    original, _ = load_function(path, name)
    fast_fn, _ = load_function(str(Path(out_dir) / f"{name}_fast.py"),
                               f"{name}_fast")
    data = load_records(records_path)
    report = verify_callable(original, fast_fn, data["calls"],
                             rel_tol=rel_tol)
    report["function"] = name
    return report
