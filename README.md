# rust-hotspot

Find the slowest function in your app, rebuild it fast, and only switch
it on when every recorded result matches.

Most apps are slow because of one or two hot functions, not everything.
rust-hotspot profiles your Python file, ranks functions by time and by
how easy each is to port, records real calls, transpiles a simple
numeric function to Rust, generates an optimized Python version that
runs anywhere, and verifies both against your recorded calls. Every
fifth recorded call is held out and never shown in the porting brief, so
a port cannot cheat the test set.

Python standard library only. Cargo is needed only if you want to
compile the generated Rust.

## Use

```bash
python3 -m rust_hotspot profile app.py            # slowest functions, ranked
python3 -m rust_hotspot sample app.py             # same, sampling profiler
python3 -m rust_hotspot port app.py slow_function # Rust crate + fast Python
python3 -m rust_hotspot compile app.py slow_function --call '[20]'
python3 -m rust_hotspot verify app.py slow_function
python3 -m rust_hotspot bench app.py slow_function
python3 -m rust_hotspot toggle slow_function on
python3 -m rust_hotspot list
python3 -m rust_hotspot demo
python3 -m rust_hotspot demo-rust                 # compile the demo crate
python3 -m rust_hotspot mcp                       # MCP server on stdio
```

The old single file entry point still works: `python3 hotspot.py demo`,
and `import hotspot` re-exports the same names.

Recording real calls from your own code:

```python
from rust_hotspot import Recorder
rec = Recorder(slow_function)
# run your app normally, calling rec(...) instead
rec.save("hotspot-records.json")   # every 5th call marked held out
print(rec.brief())                 # what a porting agent may see
```

## How it works

1. Profile. cProfile for exact counts, or the sampling profiler when
   overhead matters. Each function gets total time, call count or sample
   share, a portability score (pure numeric loops score high, imports
   and library calls score low) and a priority ranking.
2. Record real calls. The held-out fifth is the secret test set.
3. Port. The transpiler covers numeric Python: int, float and bool,
   lists of numbers, arithmetic including `//`, `%` and `**`,
   comparisons including chained ones, if/elif/else, for-range with a
   step, for over a list, while, break and continue, recursion and
   sibling helpers, abs/min/max/len/sum. It writes Rust source plus a
   cargo crate whose binary runs demo calls, so Rust output can be
   compared with Python. It also writes a fast Python version using
   memoization, which is where repeat-call wins usually are.
4. Verify runs original vs fast on every recorded call, held-out
   included. Floats compare with a tolerance and exceptions must match
   by type. One mismatch and switching on is refused.
5. Bench runs several rounds after a warmup and reports median, mean,
   min, p95 and stdev. Speedup is the ratio of medians.
6. Toggle per function in `hotspot.json`, so the rest of your code is
   untouched. `ToggleRegistry.dispatch` re-reads the file per call, and
   gated enabling refuses without a passing verify report.

The generated Rust is actually compiled and checked, not just eyeballed.
`scripts/compile_demo.py` generates crates for all three examples
(recursion, loops, lists, floats), compiles them with cargo, runs them,
and compares every result with Python. CI installs Rust and runs that
script plus the full test suite on every push. Locally the demo crate
printed 55, 610, 6765 for fib(10), fib(15), fib(20), matching Python.

## Layout

```
rust_hotspot/
  profiler.py    cProfile and sampling profilers, portability scoring
  recorder.py    held-out call recording
  transpiler.py  Python numeric code to Rust, crate generation, cargo run
  optimized.py   memoized fast Python, port orchestration
  verify.py      the switch-on gate
  bench.py       timing statistics
  registry.py    per-function toggle registry
  cli.py         command line interface
  mcp_server.py  MCP tools over stdio
  demo.py        end to end demo, compiled Rust demo
examples/        slow.py, lists.py, floats.py
docs/            guide, transpiler reference, MCP notes
```

## MCP

`python3 -m rust_hotspot mcp` serves tools for profile, sample,
transpile, port, verify, bench, toggle, supported and demo. The toggle
tool refuses to switch a function on without a passing verify report,
so an agent cannot skip the gate. Details in `docs/mcp.md`.

## Honest limits

This does not port any function in any language. Profiling and
recording are Python today. The Rust transpiler covers simple numeric
functions and raises a clear error for the rest: no strings, dicts,
classes, comprehensions or library calls. The fast Python version wins
on repeated calls through memoization, it will not speed up a function
that never repeats inputs. Claims like 100x depend entirely on the
function. Verify is the gate, always run it before toggling on.

## Tests

```bash
pip install pytest
python -m pytest -q
python scripts/compile_demo.py   # needs cargo
```

74 tests: profiling, sampling, held-out recording, Rust transpilation
for loops, recursion, lists and floats, unsupported code refusal,
generated crate compilation when cargo is present, verify including
float tolerance and exception matching, bench statistics, the toggle
registry and its verify gate, CLI, and the MCP server.

MIT license.
