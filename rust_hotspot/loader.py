"""Loading target code: functions from files, and their AST nodes."""
import ast
import importlib.util
import itertools
from pathlib import Path

from .errors import PortError

_counter = itertools.count()


def read_source(path):
    return Path(path).read_text(encoding="utf-8")


def parse_source(source):
    return ast.parse(source)


def top_level_functions(tree):
    """Map name -> FunctionDef for plain top level functions only."""
    return {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}


def find_function_node(path, name):
    tree = parse_source(read_source(path))
    fn = top_level_functions(tree).get(name)
    if fn is None:
        # fall back to any nested definition so the error message is honest
        fn = next((n for n in ast.walk(tree)
                   if isinstance(n, ast.FunctionDef) and n.name == name), None)
    if fn is None:
        raise PortError(f"function {name} not found in {path}")
    return fn


def load_module(path):
    """Import a .py file by path under a unique module name."""
    path = Path(path)
    mod_name = f"hotspot_target_{next(_counter)}"
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise PortError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_function(path, name):
    """Return (callable, module) for `name` defined in the file at `path`."""
    mod = load_module(path)
    if not hasattr(mod, name):
        raise PortError(f"function {name} not found in {path}")
    return getattr(mod, name), mod
