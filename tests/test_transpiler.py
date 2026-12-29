import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
from rust_hotspot import PortError, generate_crate, transpile_source


def rust(src, name="f"):
    return transpile_source(src, name)


def test_float_annotations():
    out = rust("def f(x: float) -> float:\n    return x * 1.5 + 2\n")
    assert "pub fn f(x: f64) -> f64" in out
    assert "(x * 1.5)" in out


def test_int_float_mix_casts():
    out = rust("def f(n):\n    return n / 2\n")
    assert "-> f64" in out and "(n as f64)" in out


def test_bool_return_and_logic():
    out = rust("def f(n):\n    return n > 0 and n < 10\n")
    assert "-> bool" in out and "&&" in out


def test_chained_comparison():
    out = rust("def f(n):\n    return 0 <= n < 10\n")
    assert out.count("&&") == 1 and "(0 <= n)" in out and "(n < 10)" in out


def test_elif_chain():
    src = ("def f(n):\n    if n < 0:\n        return -1\n"
           "    elif n == 0:\n        return 0\n    return 1\n")
    assert "} else if" in rust(src)


def test_ternary():
    assert "if (n > 0)" in rust("def f(n):\n    return n if n > 0 else -n\n")


def test_while_break_continue():
    src = ("def f(n):\n    total = 0\n    i = 0\n    while i < n:\n"
           "        i += 1\n        if i == 3:\n            continue\n"
           "        if i > 9:\n            break\n        total += i\n"
           "    return total\n")
    out = rust(src)
    assert "while" in out and "break;" in out and "continue;" in out


def test_range_with_step():
    out = rust("def f(n):\n    t = 0\n    for i in range(0, n, 2):\n"
               "        t += i\n    return t\n")
    assert "while" in out and "i += 2" in out


def test_range_negative_step():
    out = rust("def f(n):\n    t = 0\n    for i in range(n, 0, -1):\n"
               "        t += i\n    return t\n")
    assert "i > 0" in out


def test_list_param_inferred_slice():
    out = rust("def f(xs):\n    total = 0\n    for x in xs:\n"
               "        total += x\n    return total\n")
    assert "xs: &[i64]" in out and "xs.iter().copied()" in out


def test_list_annotation_float():
    out = rust("def f(xs: list[float]) -> float:\n    return sum(xs)\n")
    assert "xs: &[f64]" in out and "sum::<f64>()" in out


def test_list_literal_and_append_and_return():
    src = ("def f(n):\n    out = []\n    for i in range(n):\n"
           "        out.append(i * 2)\n    return out\n")
    out = rust(src)
    assert "-> Vec<i64>" in out and "out.push(" in out
    assert "let mut out: Vec<i64>" in out


def test_indexing_and_len():
    out = rust("def f(xs):\n    return xs[0] + xs[-1] + len(xs)\n")
    assert "xs[(0) as usize]" in out and "xs.len() as i64" in out


def test_index_assignment():
    src = ("def f(xs):\n    ys = [0, 0, 0]\n    ys[1] = xs[0]\n"
           "    return ys\n")
    assert "ys[(1) as usize] =" in rust(src)


def test_min_max_abs_sum():
    out = rust("def f(a, b):\n    return max(a, b) + abs(a - b)\n")
    assert ".max(" in out and ".abs()" in out
    assert ".min().unwrap_or(0)" in rust("def f(xs):\n    return min(xs)\n")


def test_mod_and_floordiv_python_style():
    out = rust("def f(a, b):\n    return a % b + a // b\n")
    assert "rem_euclid" in out and "div_euclid" in out


def test_pow_int_and_float():
    assert ".pow(" in rust("def f(n):\n    return n ** 2\n")
    assert ".powf(" in rust("def f(x: float) -> float:\n    return x ** 2.0\n")


def test_bit_ops():
    out = rust("def f(n):\n    return (n << 1) | (n & 3) ^ (n >> 1)\n")
    assert "<<" in out and "&" in out and ">>" in out


def test_recursion_and_helper_included():
    src = ("def double(n):\n    return n * 2\n\n"
           "def f(n):\n    if n <= 0:\n        return 0\n"
           "    return double(n) + f(n - 1)\n")
    out = rust(src)
    assert out.index("pub fn double") < out.index("pub fn f")


def test_reassignment_not_redeclared():
    out = rust("def f(n):\n    x = n\n    x = x + 1\n    return x\n")
    assert out.count("let mut x") == 1


def test_unsupported_string_rejected():
    with pytest.raises(PortError):
        rust("def f(n):\n    return 'hi'\n")


def test_unsupported_import_rejected():
    with pytest.raises(PortError):
        rust("def f(n):\n    import math\n    return n\n")


def test_unsupported_dict_rejected():
    with pytest.raises(PortError):
        rust("def f(n):\n    return {'a': n}\n")


def test_unknown_call_rejected():
    with pytest.raises(PortError):
        rust("def f(n):\n    return print(n)\n")


def test_missing_function_rejected():
    with pytest.raises(PortError):
        rust("def g(n):\n    return n\n", "f")


@pytest.mark.skipif(not shutil.which("cargo"), reason="cargo not installed")
def test_generated_crate_compiles_and_matches(tmp_path):
    src = tmp_path / "slow.py"
    src.write_text(
        "def total_upto(n):\n    total = 0\n    for i in range(n):\n"
        "        total += i * i\n    return total\n")
    crate = generate_crate(src, "total_upto", tmp_path / "crate",
                           [[10], [100]])
    proc = subprocess.run(["cargo", "run", "--quiet"],
                          cwd=crate["crate_dir"], capture_output=True,
                          text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.split() == ["285", "328350"]
