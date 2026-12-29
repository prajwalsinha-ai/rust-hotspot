"""rust-hotspot: find your slowest function, rebuild it fast, prove it.

Profile with cProfile or sampling, record real calls with a held-out
slice, transpile simple numeric Python to Rust, generate an optimized
Python version, verify on every recorded call, bench with statistics,
and toggle per function only when verification passes.
"""
from .bench import bench, bench_callable, summarize, time_rounds
from .demo import demo, demo_rust
from .errors import HotspotError, PortError, RegistryError, VerifyError
from .loader import find_function_node, load_function, load_module
from .optimized import make_fast, optimized_python, port
from .profiler import (SamplingProfiler, portability, profile_callable,
                       profile_file, sample_file)
from .recorder import RECORDS, Recorder, load_records, record_calls
from .registry import CONFIG, ToggleRegistry, is_enabled, toggle
from .transpiler import (build_and_run_crate, find_cargo, generate_crate,
                         supported_constructs, transpile_rust,
                         transpile_source)
from .verify import results_match, verify, verify_callable

__version__ = "0.2.0"

__all__ = [
    "CONFIG", "RECORDS", "HotspotError", "PortError", "Recorder",
    "RegistryError", "SamplingProfiler", "ToggleRegistry", "VerifyError",
    "bench", "bench_callable", "build_and_run_crate", "demo", "demo_rust",
    "find_cargo", "find_function_node", "generate_crate", "is_enabled",
    "load_function", "load_module", "load_records", "make_fast",
    "optimized_python", "port", "portability", "profile_callable",
    "profile_file", "record_calls", "results_match", "sample_file",
    "summarize", "supported_constructs", "time_rounds", "toggle",
    "transpile_rust", "transpile_source", "verify", "verify_callable",
]
