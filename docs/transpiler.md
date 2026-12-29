# Transpiler

The transpiler covers simple numeric Python and says so when it cannot.
Anything outside this list raises `PortError` naming the construct,
instead of emitting Rust that would not compile or would mean something
different.

## Supported

- `int`, `float` and `bool` arguments and returns. Annotations are
  honoured, simple inference fills the rest. A function that divides
  returns `f64`, a function that returns a comparison returns `bool`.
- Lists of numbers. `list[int]` and `list[float]` arguments become
  slices (`&[i64]`, `&[f64]`). A parameter that is indexed, iterated,
  passed to `len`/`sum` or appended to is inferred as a list. List
  literals become `vec![...]`, `.append` becomes `.push`, indexing and
  index assignment work, `xs[-1]` works, iterating a list works.
- Arithmetic: `+ - * / // % **`, bit operators and shifts. `//` and `%`
  use `div_euclid` and `rem_euclid` so negative numbers follow Python
  rules instead of Rust truncation. Integer `**` uses `.pow`, float
  `**` uses `.powf`.
- Comparisons, including chained ones like `0 <= n < 10`, plus
  `and`/`or`/`not` and ternary if expressions.
- `if`/`elif`/`else`, `for` over `range` with an optional step, `for`
  over a list, `while`, `break`, `continue`, augmented assignment.
- Recursion, and calls to sibling numeric helpers in the same file.
  Helpers are emitted before the function that uses them.
- `abs`, `min`, `max` (two arguments, or one list), `len`, `sum`,
  `int()` and `float()` casts.

## Not supported

Strings, dicts, sets, classes, imports inside the function, generators,
async, lambdas, comprehensions, keyword arguments, method calls other
than `.append`, and calling library functions. Port the numeric core
and keep the rest in Python.

## Generated crate

`generate_crate` writes `Cargo.toml`, `src/lib.rs` and a `src/main.rs`
that calls the function with demo arguments and prints one result per
line. `scripts/compile_demo.py` does this for every example, compiles
with cargo, and compares the Rust output with Python. CI runs it on
every push.

One honest detail: Python functions that fall off the end return
`None`. Rust needs a value on every path, so generated code returns the
zero value there. For numeric code that path is a bug in the original
anyway, and verify on recorded calls is what catches real differences.
