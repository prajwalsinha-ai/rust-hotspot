# rust-hotspot

Find the slowest function in your app, rebuild it fast, and only switch it
on when every recorded result matches.

Most apps are slow because of one or two hot functions, not everything.
rust-hotspot profiles your Python file, ranks functions by time and by how
easy each is to port, records real calls, transpiles a simple numeric
function to Rust source, generates an optimized Python version that runs
anywhere, and verifies both against your recorded calls. Every fifth
recorded call is held out and never shown in the porting brief, so a port
cannot cheat the test set.

Python standard library only.

## Use

```bash
python3 hotspot.py profile app.py                  # slowest functions, ranked
python3 hotspot.py port app.py slow_function       # Rust source + fast Python
python3 hotspot.py verify app.py slow_function     # every recorded call matches?
python3 hotspot.py bench app.py slow_function      # original vs fast timing
python3 hotspot.py toggle slow_function on         # switch on, per function
python3 hotspot.py toggle slow_function off
python3 hotspot.py demo                            # end to end on a slow example
```

Recording real calls from your own code:

```python
from hotspot import Recorder
rec = Recorder(slow_function)
# run your app normally, calling rec(...) instead
rec.save("hotspot-records.json")   # every 5th call marked held out
print(rec.brief())                 # what a porting agent may see, no held-out calls
```

## How it works

1. Profile with cProfile. Each function gets total time, call count, a
   portability score (pure numeric loops score high, imports and library
   calls score low) and a priority ranking.
2. Record real calls. The held-out fifth is the secret test set.
3. Port. The transpiler covers simple numeric Python: arithmetic, comparisons,
   if/else, for-range loops, while loops, recursion, abs/min/max. It writes
   a Rust file plus a Cargo.toml. It also writes a fast Python version using
   memoization, which is where repeat-call wins usually are.
4. Verify runs original vs fast on every recorded call, held-out included.
   One mismatch and switching on is refused.
5. Toggle per function in `hotspot.json`, so the rest of your code is
   untouched.

Demo result on recursive fib: hotspot found automatically, 20 calls
recorded, 4 held out, verify passed, about 5x faster on the recorded calls
in the demo run. Your numbers will differ.

## Honest limits

This does not port any function in any language. Profiling and recording are
Python today. The Rust transpiler covers simple numeric functions and says
so when it cannot; building the Rust crate needs cargo installed, which the
demo environment did not have, so the Rust output is verified as source
shape by tests, not compiled here. The fast Python version wins on repeated
calls through memoization, it will not speed up a function that never
repeats inputs. Claims like 100x depend entirely on the function. Verify is
the gate, always run it before toggling on.

## Tests

```bash
pip install pytest
python -m pytest -q
```

12 tests: profiling, held-out recording, Rust transpilation, unsupported
code refusal, verify catching a wrong port, bench, toggle, CLI, demo.

MIT license.
