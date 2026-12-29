#!/usr/bin/env python3
"""Backwards compatible entry point.

The real code lives in the rust_hotspot package, split by job:
profiler, recorder, transpiler, optimized, verify, bench, registry,
cli and mcp_server. This file re-exports the public names so older
code doing ``import hotspot`` or ``python3 hotspot.py demo`` keeps
working exactly as before.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from rust_hotspot import *  # noqa: F401,F403
from rust_hotspot import __version__  # noqa: F401
from rust_hotspot.cli import main  # noqa: F401
from rust_hotspot.profiler import _portability  # noqa: F401

if __name__ == "__main__":
    raise SystemExit(main())
