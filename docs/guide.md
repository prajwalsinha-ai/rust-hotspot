# Guide

The workflow is always the same five steps. Skipping verify is how a
fast wrong answer ships, so the tool makes that hard.

## 1. Profile

```bash
python3 -m rust_hotspot profile app.py
python3 -m rust_hotspot sample app.py
```

`profile` runs the file under cProfile and gives exact call counts and
times. `sample` uses a timer thread that looks at what each thread is
doing every few milliseconds. Sampling is rougher but barely slows the
program down, which matters when the hot function runs millions of
times.

Both rank by total time weighted by portability. A slow pure numeric
loop scores high. A slow function full of imports and library calls
scores low, because porting it to Rust would mostly move the waiting.

## 2. Record real calls

```python
from rust_hotspot import Recorder
rec = Recorder(slow_function)
# run your app normally, calling rec(...) instead
rec.save("hotspot-records.json")
print(rec.brief())
```

Every fifth call is held out. The brief never contains held-out calls,
so whoever writes the port cannot tune to the exact test set. Change
the rate with `Recorder(fn, held_out_every=4)` if you want.

## 3. Port

```bash
python3 -m rust_hotspot port app.py slow_function
python3 -m rust_hotspot transpile app.py slow_function
python3 -m rust_hotspot compile app.py slow_function --call '[20]'
```

`port` writes the Rust source, a cargo crate under `hotspot-out/crate`,
and an optimized Python version. `compile` generates the crate and runs
it with cargo, printing one result per demo call so you can compare
against Python. See `docs/transpiler.md` for what is supported.

The optimized Python version is memoized original logic. It wins when
inputs repeat, which includes recursive functions whose subcalls repeat.
It does not help a function that never sees the same input twice. That
is what the Rust port is for, and bench will show which one you have.

## 4. Verify

```bash
python3 -m rust_hotspot verify app.py slow_function
```

Runs original vs fast on every recorded call, held-out included. Floats
compare with a tolerance, exceptions must match by type, and the report
separates visible from held-out mismatches. One mismatch and
`switch_on_allowed` is false.

## 5. Bench and toggle

```bash
python3 -m rust_hotspot bench app.py slow_function
python3 -m rust_hotspot toggle slow_function on
python3 -m rust_hotspot list
```

Bench runs several rounds after a warmup and reports median, mean, min,
p95 and stdev. Speedup is the ratio of medians, so one background
hiccup does not decide the result.

Toggle state lives in `hotspot.json`, one entry per function. In code:

```python
from rust_hotspot import ToggleRegistry
registry = ToggleRegistry()
run = registry.dispatch("slow_function", slow_function, slow_function_fast)
```

`dispatch` re-reads the file on every call, so flipping the toggle from
the CLI takes effect without a restart. Switching on through the MCP
server or `registry.enable(..., require_verify=True)` refuses unless a
passing verify report is supplied.
