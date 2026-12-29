import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import rust_hotspot as hs

SLOW = ("def fib(n):\n    if n < 2:\n        return n\n"
        "    return fib(n - 1) + fib(n - 2)\n\n"
        "def total_upto(n):\n    total = 0\n    for i in range(n):\n"
        "        total += i * i\n    return total\n\n"
        "if __name__ == '__main__':\n    print(fib(18), total_upto(1000))\n")


def make(tmp_path):
    p = tmp_path / "slow.py"
    p.write_text(SLOW)
    return p


def test_profile_has_share_and_priority(tmp_path):
    out = hs.profile_file(make(tmp_path))
    assert out["method"] == "cprofile"
    assert all("share" in h and "priority" in h for h in out["hotspots"])
    assert out["output"]


def test_portability_scores_loops_high():
    import ast
    tree = ast.parse(SLOW)
    funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    score, reasons = hs.portability(funcs["total_upto"])
    assert score >= 70 and reasons


def test_portability_penalises_imports():
    import ast
    node = ast.parse("def f(n):\n    import os\n    return os.getpid()\n").body[0]
    score, reasons = hs.portability(node)
    assert score < 50


def test_profile_callable():
    result, report = hs.profile_callable(lambda n: sum(range(n)), 1000)
    assert result == 499500
    assert report["functions"]


def test_sampling_profiler_context_manager():
    def busy():
        total = 0
        end = time.perf_counter() + 0.15
        while time.perf_counter() < end:
            total += 1
        return total

    with hs.SamplingProfiler(interval=0.002) as profiler:
        busy()
    report = profiler.report()
    assert report["total_samples"] > 0
    assert report["hotspots"][0]["function"] == "busy"


def test_sample_file(tmp_path):
    out = hs.sample_file(make(tmp_path), interval=0.001)
    assert out["method"] == "sampling"
    assert out["recommendation"] in ("fib", "total_upto", None)


def test_recorder_custom_held_out_every():
    rec = hs.record_calls(lambda n: n * 2, [(i,) for i in range(9)],
                          held_out_every=3)
    assert rec.held_out_count == 3
    assert len(rec.visible_calls) == 6


def test_recorder_rejects_bad_held_out():
    with pytest.raises(ValueError):
        hs.Recorder(lambda n: n, held_out_every=1)


def test_recorder_records_exceptions_and_reraises():
    def boom(n):
        raise ValueError("nope")

    rec = hs.Recorder(boom)
    with pytest.raises(ValueError):
        rec(1)
    assert rec.calls[0]["error"].startswith("ValueError")
    assert rec.stats()["errors"] == 1


def test_recorder_stats_unique_args():
    rec = hs.record_calls(lambda n: n, [(1,), (1,), (2,)])
    assert rec.stats()["unique_arg_sets"] == 2


def test_recorder_save_and_load_roundtrip(tmp_path):
    rec = hs.record_calls(lambda n: n + 1, [(i,) for i in range(10)])
    path = tmp_path / "records.json"
    rec.save(str(path))
    data = hs.load_records(str(path))
    assert len(data["calls"]) == 10 and data["held_out_count"] == 2


def test_brief_never_leaks_held_out():
    rec = hs.record_calls(lambda n: n * 100, [(i,) for i in range(20)])
    brief = rec.brief()
    visible_args = [c["args"][0] for c in brief["visible_calls"]]
    assert 4 not in visible_args and 9 not in visible_args
    assert brief["held_out_hidden"] == 4
