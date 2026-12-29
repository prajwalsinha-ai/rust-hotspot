import json, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import hotspot as hs

ROOT = Path(__file__).parent
SLOW = ("def fib(n):\n    if n < 2:\n        return n\n"
        "    return fib(n - 1) + fib(n - 2)\n\n"
        "def total_upto(n):\n    total = 0\n    for i in range(n):\n"
        "        total += i * i\n    return total\n\n"
        "if __name__ == '__main__':\n    print(fib(18), total_upto(1000))\n")


def make(tmp_path):
    p = tmp_path / 'slow.py'; p.write_text(SLOW); return p


def recorded(tmp_path):
    p = make(tmp_path)
    fn, _ = hs.load_function(p, 'fib')
    rec = hs.Recorder(fn)
    for n in range(5, 25):
        rec(n)
    rec.save(str(tmp_path / 'records.json'))
    return p, rec


def test_profile_ranks_hotspot(tmp_path):
    out = hs.profile_file(make(tmp_path))
    assert out['recommendation'] in ('fib', 'total_upto')
    assert out['hotspots'][0]['calls'] >= 1
    assert all('portability' in h for h in out['hotspots'])


def test_recorder_holds_out_every_fifth(tmp_path):
    _, rec = recorded(tmp_path)
    assert len(rec.calls) == 20
    assert sum(c['held_out'] for c in rec.calls) == 4
    brief = rec.brief()
    assert len(brief['visible_calls']) == 16 and brief['held_out_hidden'] == 4


def test_transpile_rust_loop_and_recursion(tmp_path):
    p = make(tmp_path)
    rust = hs.transpile_rust(p, 'total_upto')
    assert 'pub fn total_upto(n: i64) -> i64' in rust and 'for i in 0..n' in rust
    assert 'fib((n - 1))' in hs.transpile_rust(p, 'fib')


def test_transpile_rejects_unsupported(tmp_path):
    p = tmp_path / 'x.py'
    p.write_text("def f(xs):\n    return [x * 2 for x in xs]\n")
    try:
        hs.transpile_rust(p, 'f'); assert False
    except hs.PortError:
        pass


def test_port_writes_rust_cargo_and_fast_python(tmp_path):
    p = make(tmp_path)
    out = hs.port(p, 'fib', str(tmp_path / 'out'))
    assert Path(out['rust']).exists() and Path(out['python_fast']).exists()
    assert (tmp_path / 'out' / 'Cargo.toml').exists()


def test_verify_matches_including_held_out(tmp_path):
    p, _ = recorded(tmp_path)
    hs.port(p, 'fib', str(tmp_path / 'out'))
    v = hs.verify(p, 'fib', str(tmp_path / 'records.json'), str(tmp_path / 'out'))
    assert v['ok'] and v['calls_checked'] == 20 and v['held_out_checked'] == 4
    assert v['switch_on_allowed']


def test_verify_catches_wrong_port(tmp_path):
    p, _ = recorded(tmp_path)
    out = tmp_path / 'out'; out.mkdir()
    (out / 'fib_fast.py').write_text("def fib_fast(n):\n    return n + 1\n")
    v = hs.verify(p, 'fib', str(tmp_path / 'records.json'), str(out))
    assert not v['ok'] and v['mismatches'] and not v['switch_on_allowed']


def test_bench_speedup(tmp_path):
    p, _ = recorded(tmp_path)
    hs.port(p, 'fib', str(tmp_path / 'out'))
    b = hs.bench(p, 'fib', str(tmp_path / 'records.json'), str(tmp_path / 'out'),
                 repeats=3)
    assert b['speedup'] > 2


def test_toggle_per_function(tmp_path):
    cfg = str(tmp_path / 'hotspot.json')
    assert not hs.is_enabled('fib', cfg)
    hs.toggle('fib', True, cfg); hs.toggle('other', False, cfg)
    assert hs.is_enabled('fib', cfg) and not hs.is_enabled('other', cfg)
    hs.toggle('fib', False, cfg)
    assert not hs.is_enabled('fib', cfg)


def test_demo_end_to_end():
    d = hs.demo()
    assert d['verify_ok'] and d['recorded'] == 20 and d['held_out'] == 4
    assert d['speedup'] > 2


def test_cli_profile_and_demo(tmp_path):
    p = make(tmp_path)
    for args in [['profile', str(p)], ['demo']]:
        r = subprocess.run([sys.executable, 'hotspot.py'] + args, cwd=ROOT,
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        json.loads(r.stdout)


def test_cli_port_verify_bench_toggle(tmp_path):
    p, _ = recorded(tmp_path)
    out = str(tmp_path / 'out'); records = str(tmp_path / 'records.json')
    for args in [['port', str(p), 'fib', '--out', out],
                 ['verify', str(p), 'fib', '--records', records, '--out', out],
                 ['bench', str(p), 'fib', '--records', records, '--out', out],
                 ['toggle', 'fib', 'on', '--config', str(tmp_path / 'c.json')]]:
        r = subprocess.run([sys.executable, 'hotspot.py'] + args, cwd=ROOT,
                           capture_output=True, text=True)
        assert r.returncode == 0, (args, r.stdout, r.stderr)
