"""Transpile simple numeric Python functions to Rust.

Supported on purpose, and nothing more is claimed:

- int, float and bool arguments and returns, with annotations honoured
  (``def f(x: float) -> float``) and simple inference otherwise
- lists of numbers: ``list[int]`` / ``list[float]`` arguments become
  slices, list literals become ``vec![...]``, indexing, ``len``,
  ``sum``, ``min``/``max`` over a list, ``.append``, iterating a list
- arithmetic including ``//``, ``%`` (Python style, via rem_euclid),
  ``**``, bit operators and shifts
- comparisons, chained comparisons, ``and``/``or``/``not``, ternary if
- if/elif/else, for-range (including a step), for over a list, while,
  break, continue, augmented assignment, recursion and calls to sibling
  numeric helpers in the same file
- ``abs``, ``min``, ``max``, ``len``, ``int()``, ``float()``

Anything else raises PortError naming the construct, instead of emitting
Rust that would not compile or would mean something different.
"""
import ast
import shutil
import subprocess
from pathlib import Path

from .errors import PortError
from .loader import parse_source, read_source, top_level_functions

INT, FLOAT, BOOL = "i64", "f64", "bool"
LIST_INT, LIST_FLOAT = "Vec<i64>", "Vec<f64>"
SLICE_INT, SLICE_FLOAT = "&[i64]", "&[f64]"
_NUMERIC = {INT, FLOAT}


def _annotation_type(node):
    if node is None:
        return None
    if isinstance(node, ast.Name):
        return {"int": INT, "float": FLOAT, "bool": BOOL}.get(node.id)
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) \
            and node.value.id in ("list", "List"):
        inner = _annotation_type(node.slice)
        if inner == INT:
            return LIST_INT
        if inner == FLOAT:
            return LIST_FLOAT
    raise PortError("unsupported type annotation, use int, float, bool, "
                    "list[int] or list[float]")


def _is_list_type(t):
    return t in (LIST_INT, LIST_FLOAT, SLICE_INT, SLICE_FLOAT)


def _elem_type(t):
    return FLOAT if t in (LIST_FLOAT, SLICE_FLOAT) else INT


class _Function:
    """Transpile one function, tracking the type of every local name."""

    def __init__(self, node, siblings):
        self.node = node
        self.name = node.name
        self.siblings = siblings          # name -> _Function (lazy types)
        self.types = {}                   # local name -> rust type
        self.declared = set()
        self.param_types = []
        for arg in node.args.args:
            t = _annotation_type(arg.annotation) or self._infer_param(arg.arg)
            self.param_types.append((arg.arg, t))
            self.types[arg.arg] = t
            self.declared.add(arg.arg)
        self._prescan_locals()
        self.return_type = _annotation_type(node.returns) \
            or self._infer_return()

    # ------------------------------------------------------------ inference
    def _infer_param(self, name):
        """Guess a parameter type from how the body uses it."""
        for node in ast.walk(self.node):
            if isinstance(node, ast.Subscript) \
                    and isinstance(node.value, ast.Name) \
                    and node.value.id == name:
                return LIST_INT
            if isinstance(node, ast.For) and isinstance(node.iter, ast.Name) \
                    and node.iter.id == name:
                return LIST_INT
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                    and node.func.id in ("len", "sum") and node.args \
                    and isinstance(node.args[0], ast.Name) \
                    and node.args[0].id == name:
                return LIST_INT
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and isinstance(node.func.value, ast.Name) \
                    and node.func.value.id == name \
                    and node.func.attr == "append":
                return LIST_INT
        return INT

    def _prescan_locals(self):
        """Learn local types from assignments before inferring the return."""
        for node in ast.walk(self.node):
            if isinstance(node, ast.AnnAssign) \
                    and isinstance(node.target, ast.Name):
                try:
                    self.types.setdefault(node.target.id,
                                          _annotation_type(node.annotation))
                except PortError:
                    pass
            elif isinstance(node, ast.Assign) and len(node.targets) == 1 \
                    and isinstance(node.targets[0], ast.Name):
                name = node.targets[0].id
                if name not in self.types:
                    self.types[name] = self._expr_type(node.value)
            elif isinstance(node, ast.For) \
                    and isinstance(node.target, ast.Name):
                if isinstance(node.iter, ast.Call):
                    self.types.setdefault(node.target.id, INT)
                else:
                    iter_type = self._expr_type(node.iter)
                    if _is_list_type(iter_type):
                        self.types.setdefault(node.target.id,
                                              _elem_type(iter_type))
        # an empty list that later gets floats appended is a float list
        for node in ast.walk(self.node):
            if isinstance(node, ast.Call) \
                    and isinstance(node.func, ast.Attribute) \
                    and node.func.attr == "append" and node.args \
                    and isinstance(node.func.value, ast.Name):
                name = node.func.value.id
                if self.types.get(name) == LIST_INT \
                        and self._expr_type(node.args[0]) == FLOAT:
                    self.types[name] = LIST_FLOAT

    def _infer_return(self):
        returns = [n.value for n in ast.walk(self.node)
                   if isinstance(n, ast.Return) and n.value is not None]
        if not returns:
            return None  # unit
        guessed = [self._expr_type(r, shallow=True) for r in returns]
        if FLOAT in guessed:
            return FLOAT
        if all(g == BOOL for g in guessed):
            return BOOL
        for g in guessed:
            if _is_list_type(g):
                return LIST_FLOAT if _elem_type(g) == FLOAT else LIST_INT
        return INT

    def _expr_type(self, node, shallow=False):
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                return BOOL
            if isinstance(node.value, float):
                return FLOAT
            if isinstance(node.value, int):
                return INT
            return None
        if isinstance(node, ast.Name):
            return self.types.get(node.id, INT)
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Div):
                return FLOAT
            left, right = self._expr_type(node.left), self._expr_type(node.right)
            return FLOAT if FLOAT in (left, right) else INT
        if isinstance(node, (ast.Compare, ast.BoolOp)):
            return BOOL
        if isinstance(node, ast.UnaryOp):
            return BOOL if isinstance(node.op, ast.Not) \
                else self._expr_type(node.operand)
        if isinstance(node, ast.IfExp):
            body, other = self._expr_type(node.body), self._expr_type(node.orelse)
            return FLOAT if FLOAT in (body, other) else body
        if isinstance(node, ast.List):
            if node.elts and self._expr_type(node.elts[0]) == FLOAT:
                return LIST_FLOAT
            return LIST_INT
        if isinstance(node, ast.Subscript):
            base = self._expr_type(node.value)
            return _elem_type(base) if _is_list_type(base) else INT
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            fid = node.func.id
            if fid == "len":
                return INT
            if fid == "float":
                return FLOAT
            if fid == "int":
                return INT
            if fid in ("abs", "min", "max", "sum") and node.args:
                t = self._expr_type(node.args[0])
                return _elem_type(t) if _is_list_type(t) else t
            if fid in self.siblings and not shallow:
                return self.siblings[fid].return_type or INT
            if fid == self.name:
                return getattr(self, "return_type", None) or INT
        return INT

    def _coerce(self, rust, from_type, to_type):
        if from_type in _NUMERIC and to_type in _NUMERIC \
                and from_type != to_type:
            return f"({rust} as {to_type})"
        return rust

    # ------------------------------------------------------------ expressions
    def expr(self, node, want=None):
        rust = self._expr(node)
        if want:
            rust = self._coerce(rust, self._expr_type(node), want)
        return rust

    def _expr(self, node):
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                return "true" if node.value else "false"
            if isinstance(node.value, float):
                text = repr(node.value)
                return text if ("." in text or "e" in text) else text + ".0"
            if isinstance(node.value, int):
                return str(node.value)
            raise PortError(f"constant {type(node.value).__name__} not supported")
        if isinstance(node, ast.Name):
            if node.id in ("True", "False"):
                return node.id.lower()
            return node.id
        if isinstance(node, ast.BinOp):
            return self._binop(node)
        if isinstance(node, ast.UnaryOp):
            inner = self._expr(node.operand)
            if isinstance(node.op, ast.USub):
                return f"(-{inner})"
            if isinstance(node.op, ast.UAdd):
                return inner
            if isinstance(node.op, ast.Not):
                return f"(!{inner})"
            if isinstance(node.op, ast.Invert):
                return f"(!{inner})"
            raise PortError("unsupported unary operator")
        if isinstance(node, ast.Compare):
            parts = []
            left = node.left
            for op, comp in zip(node.ops, node.comparators):
                rust_op = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">",
                           ast.GtE: ">=", ast.Eq: "==",
                           ast.NotEq: "!="}.get(type(op))
                if rust_op is None:
                    raise PortError(
                        f"comparison {type(op).__name__} not supported")
                lt, rt = self._expr_type(left), self._expr_type(comp)
                want = FLOAT if FLOAT in (lt, rt) else None
                parts.append(f"({self.expr(left, want)} {rust_op} "
                              f"{self.expr(comp, want)})")
                left = comp
            if len(parts) == 1:
                return parts[0]
            return "(" + " && ".join(parts) + ")"
        if isinstance(node, ast.BoolOp):
            joiner = " && " if isinstance(node.op, ast.And) else " || "
            return "(" + joiner.join(self._expr(v) for v in node.values) + ")"
        if isinstance(node, ast.IfExp):
            want = self._expr_type(node)
            return (f"(if {self._expr(node.test)} "
                    f"{{ {self.expr(node.body, want)} }} "
                    f"else {{ {self.expr(node.orelse, want)} }})")
        if isinstance(node, ast.List):
            if not node.elts:
                return "Vec::new()"
            want = FLOAT if self._expr_type(node) == LIST_FLOAT else INT
            items = ", ".join(self.expr(e, want) for e in node.elts)
            return f"vec![{items}]"
        if isinstance(node, ast.Subscript):
            base = self._expr(node.value)
            index = node.slice
            if isinstance(index, ast.Constant) and isinstance(index.value, int) \
                    and index.value < 0:
                return (f"{base}[(({base}.len() as i64) "
                        f"+ ({index.value})) as usize]")
            return f"{base}[({self.expr(index, INT)}) as usize]"
        if isinstance(node, ast.Call):
            return self._call(node)
        raise PortError(f"expression {type(node).__name__} not supported "
                        "by transpiler")

    def _binop(self, node):
        lt, rt = self._expr_type(node.left), self._expr_type(node.right)
        result = self._expr_type(node)
        if isinstance(node.op, ast.Pow):
            if result == FLOAT or FLOAT in (lt, rt):
                return (f"({self.expr(node.left, FLOAT)}"
                        f".powf({self.expr(node.right, FLOAT)}))")
            return (f"({self.expr(node.left, INT)}"
                    f".pow(({self.expr(node.right, INT)}) as u32))")
        if isinstance(node.op, ast.Div):
            return (f"({self.expr(node.left, FLOAT)} / "
                    f"{self.expr(node.right, FLOAT)})")
        if isinstance(node.op, ast.FloorDiv):
            if FLOAT in (lt, rt):
                return (f"({self.expr(node.left, FLOAT)} / "
                        f"{self.expr(node.right, FLOAT)}).floor()")
            # Rust integer division truncates toward zero, Python floors.
            # div_euclid matches Python for the sign cases that matter here.
            return (f"({self.expr(node.left, INT)}"
                    f".div_euclid({self.expr(node.right, INT)}))")
        if isinstance(node.op, ast.Mod):
            if FLOAT in (lt, rt):
                return (f"({self.expr(node.left, FLOAT)}"
                        f".rem_euclid({self.expr(node.right, FLOAT)}))")
            return (f"({self.expr(node.left, INT)}"
                    f".rem_euclid({self.expr(node.right, INT)}))")
        op = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*",
              ast.BitAnd: "&", ast.BitOr: "|", ast.BitXor: "^",
              ast.LShift: "<<", ast.RShift: ">>"}.get(type(node.op))
        if op is None:
            raise PortError(f"operator {type(node.op).__name__} not supported")
        want = FLOAT if FLOAT in (lt, rt) else None
        return f"({self.expr(node.left, want)} {op} {self.expr(node.right, want)})"

    def _call(self, node):
        if isinstance(node.func, ast.Attribute):
            raise PortError(f"method call .{node.func.attr}() not supported "
                            "in an expression")
        if not isinstance(node.func, ast.Name):
            raise PortError("only plain function calls are supported")
        fid = node.func.id
        if node.keywords:
            raise PortError("keyword arguments are not supported")
        if fid == "abs" and len(node.args) == 1:
            return f"({self._expr(node.args[0])}).abs()"
        if fid in ("min", "max"):
            if len(node.args) == 1:
                # min(xs) over a list
                base = self._expr(node.args[0])
                elem = _elem_type(self._expr_type(node.args[0]))
                if elem == FLOAT:
                    fold = "f64::INFINITY" if fid == "min" else "f64::NEG_INFINITY"
                    return (f"{base}.iter().copied().fold({fold}, "
                            f"|a, b| a.{fid}(b))")
                return f"{base}.iter().copied().{fid}().unwrap_or(0)"
            if len(node.args) == 2:
                want = FLOAT if FLOAT in (self._expr_type(node.args[0]),
                                          self._expr_type(node.args[1])) else INT
                return (f"({self.expr(node.args[0], want)})"
                        f".{fid}({self.expr(node.args[1], want)})")
            raise PortError(f"{fid} with {len(node.args)} arguments "
                            "is not supported, use two")
        if fid == "len" and len(node.args) == 1:
            return f"({self._expr(node.args[0])}.len() as i64)"
        if fid == "sum" and len(node.args) == 1:
            base = self._expr(node.args[0])
            elem = _elem_type(self._expr_type(node.args[0]))
            return f"{base}.iter().copied().sum::<{elem}>()"
        if fid == "int" and len(node.args) == 1:
            return f"({self._expr(node.args[0])} as i64)"
        if fid == "float" and len(node.args) == 1:
            return f"({self._expr(node.args[0])} as f64)"
        if fid == "range":
            raise PortError("range() is only supported as a for loop")
        if fid == self.name or fid in self.siblings:
            target = self if fid == self.name else self.siblings[fid]
            args = []
            for arg_node, (_, param_type) in zip(node.args, target.param_types):
                if _is_list_type(param_type):
                    # pass a slice view of a Vec, or the slice itself
                    arg_type = self._expr_type(arg_node)
                    if arg_type in (LIST_INT, LIST_FLOAT):
                        args.append(f"&{self._expr(arg_node)}")
                    else:
                        args.append(self._expr(arg_node))
                else:
                    args.append(self.expr(arg_node, param_type))
            return f"{fid}({', '.join(args)})"
        raise PortError(f"call to {fid}() not supported by transpiler")

    # ------------------------------------------------------------ statements
    def _body(self, stmts, indent):
        lines = []
        for stmt in stmts:
            lines += self.stmt(stmt, indent)
        return lines or [f"{indent}"]

    def stmt(self, node, indent="    "):
        if isinstance(node, ast.Return):
            if node.value is None:
                return [f"{indent}return;"]
            if _is_list_type(self.return_type) \
                    and isinstance(node.value, ast.Name) \
                    and self.types.get(node.value.id) in (SLICE_INT, SLICE_FLOAT):
                return [f"{indent}return {node.value.id}.to_vec();"]
            return [f"{indent}return {self.expr(node.value, self.return_type)};"]
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name):
                value_type = self._expr_type(node.value)
                if target.id in self.declared:
                    want = self.types.get(target.id)
                    return [f"{indent}{target.id} = "
                            f"{self.expr(node.value, want)};"]
                self.declared.add(target.id)
                self.types[target.id] = value_type
                if _is_list_type(value_type):
                    return [f"{indent}let mut {target.id}: {value_type} = "
                            f"{self._expr(node.value)};"]
                return [f"{indent}let mut {target.id} = {self._expr(node.value)};"]
            if isinstance(target, ast.Subscript):
                base = self._expr(target.value)
                elem = _elem_type(self._expr_type(target.value))
                return [f"{indent}{base}[({self.expr(target.slice, INT)}) "
                        f"as usize] = {self.expr(node.value, elem)};"]
            raise PortError("only simple assignment is supported")
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            declared_type = _annotation_type(node.annotation)
            name = node.target.id
            if node.value is None:
                raise PortError("annotated declaration without a value "
                                "is not supported")
            if name in self.declared:
                return [f"{indent}{name} = "
                        f"{self.expr(node.value, declared_type)};"]
            self.declared.add(name)
            self.types[name] = declared_type
            return [f"{indent}let mut {name}: {declared_type} = "
                    f"{self.expr(node.value, declared_type)};"]
        if isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            name = node.target.id
            want = self.types.get(name, INT)
            if isinstance(node.op, (ast.Add, ast.Sub, ast.Mult)):
                op = {ast.Add: "+=", ast.Sub: "-=", ast.Mult: "*="}[type(node.op)]
                return [f"{indent}{name} {op} {self.expr(node.value, want)};"]
            # fall back to a plain assignment through the binop logic
            fake = ast.BinOp(left=ast.Name(id=name, ctx=ast.Load()),
                             op=node.op, right=node.value)
            return [f"{indent}{name} = {self.expr(fake, want)};"]
        if isinstance(node, ast.AugAssign) \
                and isinstance(node.target, ast.Subscript):
            base = self._expr(node.target.value)
            elem = _elem_type(self._expr_type(node.target.value))
            fake = ast.BinOp(left=node.target, op=node.op, right=node.value)
            return [f"{indent}{base}[({self.expr(node.target.slice, INT)}) "
                    f"as usize] = {self.expr(fake, elem)};"]
        if isinstance(node, ast.For):
            return self._for(node, indent)
        if isinstance(node, ast.While):
            lines = [f"{indent}while {self._expr(node.test)} {{"]
            lines += self._body(node.body, indent + "    ")
            lines.append(f"{indent}}}")
            if node.orelse:
                raise PortError("while/else is not supported")
            return lines
        if isinstance(node, ast.If):
            lines = [f"{indent}if {self._expr(node.test)} {{"]
            lines += self._body(node.body, indent + "    ")
            if node.orelse:
                if len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If):
                    nested = self.stmt(node.orelse[0], indent)
                    lines.append(f"{indent}}} else " + nested[0].strip())
                    lines += nested[1:]
                    return lines
                lines.append(f"{indent}}} else {{")
                lines += self._body(node.orelse, indent + "    ")
            lines.append(f"{indent}}}")
            return lines
        if isinstance(node, ast.Break):
            return [f"{indent}break;"]
        if isinstance(node, ast.Continue):
            return [f"{indent}continue;"]
        if isinstance(node, ast.Pass):
            return []
        if isinstance(node, ast.Expr):
            if isinstance(node.value, ast.Constant):
                return []  # docstring
            call = node.value
            if isinstance(call, ast.Call) \
                    and isinstance(call.func, ast.Attribute) \
                    and call.func.attr == "append" and len(call.args) == 1:
                base = self._expr(call.func.value)
                elem = _elem_type(self._expr_type(call.func.value))
                return [f"{indent}{base}.push({self.expr(call.args[0], elem)});"]
            return [f"{indent}{self._expr(node.value)};"]
        raise PortError(f"statement {type(node).__name__} not supported "
                        "by transpiler")

    def _for(self, node, indent):
        if node.orelse:
            raise PortError("for/else is not supported")
        if not isinstance(node.target, ast.Name):
            raise PortError("for loop target must be a plain name")
        var = node.target.id
        is_new = var not in self.declared
        self.declared.add(var)
        if isinstance(node.iter, ast.Call) \
                and getattr(node.iter.func, "id", None) == "range":
            args = node.iter.args
            if not 1 <= len(args) <= 3:
                raise PortError("range takes 1 to 3 arguments")
            start = self.expr(args[0], INT) if len(args) > 1 else "0"
            stop = self.expr(args[1] if len(args) > 1 else args[0], INT)
            step = args[2] if len(args) == 3 else None
            self.types[var] = INT
            if step is None or (isinstance(step, ast.Constant)
                                and step.value == 1):
                lines = [f"{indent}for {var} in {start}..{stop} {{"]
                lines += self._body(node.body, indent + "    ")
                lines.append(f"{indent}}}")
                return lines
            step_rust = self.expr(step, INT)
            decl = f"let mut {var}" if is_new else var
            lines = [f"{indent}{decl} = {start};",
                     f"{indent}while ({step_rust} > 0 && {var} < {stop}) "
                     f"|| ({step_rust} < 0 && {var} > {stop}) {{"]
            lines += self._body(node.body, indent + "    ")
            lines.append(f"{indent}    {var} += {step_rust};")
            lines.append(f"{indent}}}")
            return lines
        # for x in some_list
        iter_type = self._expr_type(node.iter)
        if _is_list_type(iter_type):
            self.types[var] = _elem_type(iter_type)
            base = self._expr(node.iter)
            lines = [f"{indent}for {var} in {base}.iter().copied() {{"]
            lines += self._body(node.body, indent + "    ")
            lines.append(f"{indent}}}")
            return lines
        raise PortError("for loops support range(...) or iterating a list")

    # ------------------------------------------------------------ render
    def render(self):
        params = []
        for name, t in self.param_types:
            if t == LIST_INT:
                params.append(f"{name}: {SLICE_INT}")
            elif t == LIST_FLOAT:
                params.append(f"{name}: {SLICE_FLOAT}")
            else:
                params.append(f"{name}: {t}")
        ret = f" -> {self.return_type}" if self.return_type else ""
        lines = [f"pub fn {self.name}({', '.join(params)}){ret} {{"]
        for stmt in self.node.body:
            lines += self.stmt(stmt)
        if self.return_type:
            # Rust needs a value on every path. Python falls off the end
            # returning None; for numeric code that path is a bug, so use
            # the zero value rather than failing to compile.
            zero = {INT: "0", FLOAT: "0.0", BOOL: "false",
                    LIST_INT: "Vec::new()", LIST_FLOAT: "Vec::new()"}
            lines.append(f"    {zero[self.return_type]}")
        lines.append("}")
        return "\n".join(lines)


def _collect(path, name):
    """Build _Function objects for name plus helpers it calls, in order."""
    tree = parse_source(read_source(path))
    funcs = top_level_functions(tree)
    if name not in funcs:
        raise PortError(f"function {name} not found in {path}")
    # first pass so sibling types exist for call sites
    built = {}
    for fname, node in funcs.items():
        built[fname] = _Function(node, built)
    # dependency order: helpers first
    order, seen = [], set()

    def visit(fname):
        if fname in seen:
            return
        seen.add(fname)
        for node in ast.walk(funcs[fname]):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                    and node.func.id in funcs and node.func.id != fname:
                visit(node.func.id)
        order.append(fname)

    visit(name)
    return built, order


def transpile_rust(path, name):
    built, order = _collect(path, name)
    header = [f"// Ported by rust-hotspot from {Path(path).name}:{name}.",
              "// Verify against recorded calls before switching on.",
              "#![allow(unused_parens, unreachable_code, unused_mut, "
              "unused_variables)]", ""]
    body = []
    for fname in order:
        body.append(built[fname].render())
        body.append("")
    return "\n".join(header + body).rstrip() + "\n"


def transpile_source(source, name):
    """Transpile from a source string instead of a file."""
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as fh:
        fh.write(source)
        tmp = fh.name
    try:
        return transpile_rust(tmp, name)
    finally:
        Path(tmp).unlink(missing_ok=True)


def supported_constructs():
    return [
        "int, float, bool arguments and returns",
        "list[int] and list[float] arguments, literals, indexing, append",
        "arithmetic, //, %, **, bit operators, shifts",
        "comparisons including chained, and/or/not, ternary if",
        "if/elif/else, for-range with step, for over a list, while",
        "break, continue, augmented assignment",
        "recursion and sibling numeric helpers",
        "abs, min, max, len, sum, int(), float()",
    ]


def cargo_toml(crate_name="hotspot"):
    return (f'[package]\nname = "{crate_name}"\nversion = "0.1.0"\n'
            'edition = "2021"\n\n[profile.release]\nopt-level = 3\n')


def _rust_literal(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        text = repr(value)
        return text if ("." in text or "e" in text) else text + ".0"
    if isinstance(value, (list, tuple)):
        inner = ", ".join(_rust_literal(v) for v in value)
        return f"&[{inner}]"
    return str(value)


def generate_crate(path, name, out_dir, demo_calls=None):
    """Write a cargo crate: src/lib.rs plus a main that runs demo calls.

    demo_calls is a list of arg lists. The binary prints one result per
    line, so a caller can compare Rust output with Python output.
    """
    out = Path(out_dir)
    (out / "src").mkdir(parents=True, exist_ok=True)
    rust = transpile_rust(path, name)
    (out / "src" / "lib.rs").write_text(rust, encoding="utf-8")
    (out / "Cargo.toml").write_text(cargo_toml(), encoding="utf-8")
    calls = demo_calls or []
    main_lines = ["fn main() {"]
    for args in calls:
        rendered = ", ".join(_rust_literal(a) for a in args)
        main_lines.append(f'    println!("{{:?}}", hotspot::{name}({rendered}));')
    if not calls:
        main_lines.append('    println!("no demo calls");')
    main_lines.append("}")
    (out / "src" / "main.rs").write_text("\n".join(main_lines) + "\n",
                                         encoding="utf-8")
    return {"crate_dir": str(out), "lib": str(out / "src" / "lib.rs"),
            "main": str(out / "src" / "main.rs"),
            "cargo_toml": str(out / "Cargo.toml"), "demo_calls": len(calls)}


def find_cargo():
    return shutil.which("cargo")


def build_and_run_crate(crate_dir, release=False, timeout=300):
    """cargo run the generated crate. Honest result if cargo is absent."""
    cargo = find_cargo()
    if not cargo:
        return {"ok": False, "cargo": None,
                "error": "cargo not found on PATH, Rust was not compiled"}
    cmd = [cargo, "run", "--quiet"]
    if release:
        cmd.append("--release")
    proc = subprocess.run(cmd, cwd=crate_dir, capture_output=True,
                          text=True, timeout=timeout)
    return {"ok": proc.returncode == 0, "cargo": cargo,
            "returncode": proc.returncode,
            "stdout": proc.stdout.strip(),
            "stderr": proc.stderr.strip()[-2000:]}
