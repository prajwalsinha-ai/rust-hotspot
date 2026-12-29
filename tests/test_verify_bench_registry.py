import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import rust_hotspot as hs


def calls_of(fn, values):
    rec = hs.record_calls(fn, [(v,) for v in values])
    return rec.calls


def test_verify_float_tolerance():
    calls = calls_of(lambda x: x / 3, [1, 2, 3, 4, 5])
    report = hs.verify_callable(lambda x: x / 3,
                                lambda x: x * 0.3333333333333333, calls)
    assert report["ok"]


def test_verify_list_results():
    calls = calls_of(lambda n: [n, n + 1], range(10))
    assert hs.verify_callable(lambda n: [n, n + 1],
                              lambda n: [n, n + 1], calls)["ok"]
    bad = hs.verify_callable(lambda n: [n, n + 1], lambda n: [n], calls)
    assert not bad["ok"]


def test_verify_exception_matching():
    def orig(n):
        if n == 0:
            raise ValueError("zero")
        return 10 // n

    calls = []
    rec = hs.Recorder(orig)
    for n in [1, 2, 0, 5, 10]:
        try:
            rec(n)
        except ValueError:
            pass
    calls = rec.calls
    assert hs.verify_callable(orig, orig, calls)["ok"]
    wrong = hs.verify_callable(orig, lambda n: 0, calls)
    assert not wrong["ok"]


def test_verify_reports_held_out_split():
    calls = calls_of(lambda n: n, range(20))
    report = hs.verify_callable(lambda n: n, lambda n: n + 1, calls)
    assert report["held_out_checked"] == 4
    assert report["visible_checked"] == 16
    assert report["held_out_mismatches"] == 4


def test_verify_empty_calls_not_ok():
    report = hs.verify_callable(lambda n: n, lambda n: n, [])
    assert not report["ok"] and not report["switch_on_allowed"]


def test_results_match_nested():
    assert hs.results_match([1.0, [2.0]], [1.0, [2.0]])
    assert not hs.results_match([1], [1, 2])


def test_bench_stats_shape():
    calls = calls_of(lambda n: sum(range(n)), [100, 200])
    report = hs.bench_callable(lambda n: sum(range(n)),
                               hs.make_fast(lambda n: sum(range(n))),
                               calls, repeats=5, rounds=3)
    for key in ("median_seconds", "mean_seconds", "p95_seconds",
                "stdev_seconds"):
        assert key in report["original"]
    assert report["speedup"] > 1
    assert report["verdict"] in ("faster", "slower", "about the same")


def test_bench_empty_calls_raises():
    with pytest.raises(ValueError):
        hs.bench_callable(lambda n: n, lambda n: n, [])


def test_summarize():
    stats = hs.summarize([1.0, 2.0, 3.0, 4.0])
    assert stats["median_seconds"] == 2.5
    assert stats["min_seconds"] == 1.0


def test_make_fast_memoizes():
    seen = []

    def fn(n):
        seen.append(n)
        return n * 2

    fast = hs.make_fast(fn)
    assert fast(3) == 6 and fast(3) == 6
    assert seen == [3]
    assert fast.cache_info().hits == 1


def test_optimized_python_strategies(tmp_path):
    src = tmp_path / "a.py"
    src.write_text("def f(n):\n    return n + 1\n")
    assert "lru_cache" in hs.optimized_python(src, "f")
    assert "lru_cache" not in hs.optimized_python(src, "f", strategy="none")
    with pytest.raises(ValueError):
        hs.optimized_python(src, "f", strategy="magic")


def test_registry_gated_enable(tmp_path):
    registry = hs.ToggleRegistry(str(tmp_path / "hotspot.json"))
    with pytest.raises(hs.VerifyError):
        registry.enable("fib", require_verify=True)
    with pytest.raises(hs.VerifyError):
        registry.enable("fib", verify_report={"switch_on_allowed": False},
                        require_verify=True)
    registry.enable("fib",
                    verify_report={"switch_on_allowed": True,
                                   "calls_checked": 20,
                                   "held_out_checked": 4},
                    require_verify=True)
    assert registry.is_enabled("fib")
    assert registry.list()["fib"]["verified_calls"] == 20


def test_registry_choose_and_dispatch(tmp_path):
    registry = hs.ToggleRegistry(str(tmp_path / "hotspot.json"))
    assert registry.choose("f", "orig", "fast") == "orig"
    registry.enable("f")
    assert registry.choose("f", "orig", "fast") == "fast"
    run = registry.dispatch("f", lambda n: n + 1, lambda n: n + 100)
    assert run(1) == 101
    registry.disable("f")
    assert run(1) == 2


def test_registry_remove_and_persist(tmp_path):
    path = str(tmp_path / "hotspot.json")
    hs.ToggleRegistry(path).enable("a")
    assert hs.is_enabled("a", path)
    registry = hs.ToggleRegistry(path)
    registry.remove("a")
    assert not hs.is_enabled("a", path)
    assert registry.list() == {}
