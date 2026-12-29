"""Command line interface. Every command prints JSON."""
import argparse
import json

from .bench import bench
from .demo import demo, demo_rust
from .errors import HotspotError
from .optimized import port
from .profiler import profile_file, sample_file
from .recorder import RECORDS
from .registry import CONFIG, ToggleRegistry, toggle
from .transpiler import (build_and_run_crate, generate_crate,
                         supported_constructs, transpile_rust)
from .verify import verify


def build_parser():
    parser = argparse.ArgumentParser(
        prog="rust-hotspot",
        description="Find the slowest function, rebuild it fast, "
                    "switch it on only when every recorded call matches.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("profile", help="rank hotspots with cProfile")
    p.add_argument("path")
    p.add_argument("args", nargs="*")

    p = sub.add_parser("sample", help="rank hotspots by sampling")
    p.add_argument("path")
    p.add_argument("--interval", type=float, default=0.002)
    p.add_argument("args", nargs="*")

    p = sub.add_parser("transpile", help="print Rust source for a function")
    p.add_argument("path")
    p.add_argument("function")

    for name, help_text in [
            ("port", "write Rust, a cargo crate and fast Python"),
            ("verify", "check fast vs original on recorded calls"),
            ("bench", "time original vs fast with statistics")]:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("path")
        p.add_argument("function")
        p.add_argument("--records", default=RECORDS)
        p.add_argument("--out", default="hotspot-out")
        if name == "bench":
            p.add_argument("--repeats", type=int, default=20)
            p.add_argument("--rounds", type=int, default=5)

    p = sub.add_parser("compile", help="generate a crate and cargo run it")
    p.add_argument("path")
    p.add_argument("function")
    p.add_argument("--out", default="hotspot-out/crate")
    p.add_argument("--call", action="append", default=[],
                   help="demo call as JSON list, repeatable, e.g. '[20]'")

    p = sub.add_parser("toggle", help="switch a function on or off")
    p.add_argument("function")
    p.add_argument("state", choices=["on", "off"])
    p.add_argument("--config", default=CONFIG)

    p = sub.add_parser("list", help="show the toggle registry")
    p.add_argument("--config", default=CONFIG)

    sub.add_parser("supported", help="what the transpiler supports")
    sub.add_parser("demo", help="end to end demo")
    p = sub.add_parser("demo-rust", help="generate and compile the demo crate")
    p.add_argument("--out", default="hotspot-rust-demo")
    sub.add_parser("mcp", help="run the MCP server on stdio")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.cmd == "mcp":
        from .mcp_server import serve
        return serve()
    try:
        if args.cmd == "profile":
            out = profile_file(args.path, args.args)
        elif args.cmd == "sample":
            out = sample_file(args.path, args.args, interval=args.interval)
        elif args.cmd == "transpile":
            out = {"function": args.function,
                   "rust": transpile_rust(args.path, args.function)}
        elif args.cmd == "port":
            out = port(args.path, args.function, args.out)
        elif args.cmd == "verify":
            out = verify(args.path, args.function, args.records, args.out)
        elif args.cmd == "bench":
            out = bench(args.path, args.function, args.records, args.out,
                        repeats=args.repeats, rounds=args.rounds)
        elif args.cmd == "compile":
            calls = [json.loads(c) for c in args.call]
            crate = generate_crate(args.path, args.function, args.out, calls)
            run = build_and_run_crate(crate["crate_dir"])
            out = {"crate_dir": crate["crate_dir"], "demo_calls": calls,
                   **run}
        elif args.cmd == "toggle":
            out = toggle(args.function, args.state == "on", args.config)
        elif args.cmd == "list":
            out = ToggleRegistry(args.config).list()
        elif args.cmd == "supported":
            out = {"supported": supported_constructs()}
        elif args.cmd == "demo-rust":
            out = demo_rust(args.out)
        else:
            out = demo()
    except HotspotError as exc:
        print(json.dumps({"error": str(exc)}, indent=2))
        return 1
    print(json.dumps(out, indent=2, default=str))
    if isinstance(out, dict) and out.get("ok") is False:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
