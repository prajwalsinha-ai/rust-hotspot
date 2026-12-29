"""Benchmarking with real statistics, not one lucky timing.

Each side is timed over several rounds after a warmup. The report gives
median, mean, min, p95 and stdev per round, plus the speedup as the
ratio of medians. Medians are used because one background hiccup should
not decide whether a port is faster.
"""
import statistics
import time
from pathlib import Path

from .loader import load_function
from .recorder import RECORDS, load_records


def _percentile(sorted_values, pct):
    if not sorted_values:
        return 0.0
    index = min(len(sorted_values) - 1,
                max(0, int(round(pct / 100 * (len(sorted_values) - 1)))))
    return sorted_values[index]


def summarize(samples):
    ordered = sorted(samples)
    return {
        "rounds": len(samples),
        "median_seconds": round(statistics.median(samples), 6),
        "mean_seconds": round(statistics.fmean(samples), 6),
        "min_seconds": round(ordered[0], 6),
        "p95_seconds": round(_percentile(ordered, 95), 6),
        "stdev_seconds": round(statistics.pstdev(samples), 6)
        if len(samples) > 1 else 0.0,
    }


def time_rounds(fn, calls, repeats=20, rounds=5, warmup=1):
    """Time fn over the recorded calls, `rounds` times. Returns samples."""
    def one_round():
        start = time.perf_counter()
        for _ in range(repeats):
            for call in calls:
                fn(*call.get("args", []), **call.get("kwargs", {}))
        return time.perf_counter() - start

    for _ in range(warmup):
        one_round()
    return [one_round() for _ in range(rounds)]


def bench_callable(original, fast, calls, repeats=20, rounds=5, warmup=1):
    if not calls:
        raise ValueError("no recorded calls, record first")
    slow_samples = time_rounds(original, calls, repeats, rounds, warmup)
    fast_samples = time_rounds(fast, calls, repeats, rounds, warmup)
    slow = summarize(slow_samples)
    fast_stats = summarize(fast_samples)
    speedup = (slow["median_seconds"] / fast_stats["median_seconds"]
               if fast_stats["median_seconds"] > 0 else None)
    per_call = repeats * len(calls)
    return {
        "calls": len(calls), "repeats": repeats, "rounds": rounds,
        "original_seconds": slow["median_seconds"],
        "fast_seconds": fast_stats["median_seconds"],
        "original": slow, "fast": fast_stats,
        "original_per_call_us": round(slow["median_seconds"] / per_call * 1e6, 3),
        "fast_per_call_us": round(fast_stats["median_seconds"] / per_call * 1e6, 3),
        "speedup": round(speedup, 2) if speedup else None,
        "verdict": ("faster" if speedup and speedup > 1.05 else
                    "slower" if speedup and speedup < 0.95 else "about the same"),
    }


def bench(path, name, records_path=RECORDS, out_dir="hotspot-out",
          repeats=20, rounds=5):
    original, _ = load_function(path, name)
    fast_fn, _ = load_function(str(Path(out_dir) / f"{name}_fast.py"),
                               f"{name}_fast")
    calls = load_records(records_path)["calls"]
    report = bench_callable(original, fast_fn, calls, repeats=repeats,
                            rounds=rounds)
    report["function"] = name
    return report
