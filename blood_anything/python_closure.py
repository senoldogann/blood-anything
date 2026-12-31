"""Read-only, byte-exact selected dependency closure extraction.

This does not import, compile, execute, modify, or publish source code. It
creates a fresh declaration-only artifact, NOT a reconstruction of the mutable
state or effects of the original module.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, asdict
from hashlib import sha256
from io import BytesIO
import symtable
import tokenize

from .data_ir import Program
from .python_data import parse_python_data
from .python_source import UnsupportedSource


MAX_BYTES = 65536
MAX_LINES = 4096
MAX_NODES = 4096
MAX_DEPTH = 64
MAX_DECLARATIONS = 256
_BUILTINS = frozenset(("int", "format", "zip", "max"))
_CONTEXT_BINDINGS = frozenset(("__builtins__", "__name__", "__package__", "__spec__",
                               "__loader__", "__file__", "__cached__", "__doc__"))


class ExtractionError(UnsupportedSource):
    """The snapshot or selected closure is outside the extraction contract."""


@dataclass(frozen=True, slots=True)
class Span:
    kind: str
    names: tuple[str, ...]
    start_line: int
    end_line: int
    byte_start: int
    byte_end: int
    sha256: str
    selected: bool
    reason: str
    dependencies: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Closure:
    source: bytes
    source_sha256: str
    extracted_sha256: str
    root: str
    inventory: tuple[Span, ...]
    program: Program

    def manifest(self) -> dict[str, object]:
        return {
            "schema_version": 1,
            "root": self.root,
            "source_sha256": self.source_sha256,
            "extracted_sha256": self.extracted_sha256,
            "extraction_separator": "LF",
            "module_initialized": False,
            "source_executed": False,
            "spans": [dict(asdict(span), names=list(span.names), dependencies=list(span.dependencies))
                      for span in self.inventory],
        }


@dataclass(frozen=True, slots=True)
class _Declaration:
    kind: str
    node: ast.stmt
    names: tuple[str, ...]
    dependencies: tuple[str, ...] = ()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ExtractionError(message)


def _digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def _parse(raw: bytes) -> tuple[ast.Module, symtable.SymbolTable, tuple[int, ...]]:
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES and raw.endswith(b"\n"),
             "source must be a nonempty bounded LF-terminated byte snapshot")
    _require(all(c == 9 or c == 10 or 32 <= c <= 126 for c in raw),
             "source must be canonical LF ASCII without control bytes")
    _require(raw.count(b"\n") <= MAX_LINES, "source line count exceeds bound")
    try:
        encoding, _ = tokenize.detect_encoding(BytesIO(raw).readline)
        _require(encoding == "utf-8", "source must use UTF-8")
        source = raw.decode("ascii")
        tree = ast.parse(source, feature_version=(3, 12), type_comments=True)
        symbols = symtable.symtable(source, "<snapshot>", "exec")
    except (SyntaxError, UnicodeError, LookupError, RecursionError) as error:
        raise ExtractionError("invalid or excessively complex source syntax") from error
    _require(not tree.type_ignores, "type-ignore declarations outside extraction contract")
    stack: list[tuple[ast.AST, int]] = [(tree, 1)]
    count = 0
    while stack:
        node, depth = stack.pop()
        count += 1
        _require(count <= MAX_NODES and depth <= MAX_DEPTH, "source AST exceeds size or depth bound")
        stack.extend((child, depth + 1) for child in ast.iter_child_nodes(node))
    offsets = (0,) + tuple(i + 1 for i, c in enumerate(raw) if c == 10)
    _require(0 < len(tree.body) <= MAX_DECLARATIONS, "module declaration count exceeds bound")
    return tree, symbols, offsets


def _literal(node: ast.expr) -> bool:
    match node:
        case ast.Constant(value=value):
            return type(value) in (str, int, bool, type(None))
        case ast.UnaryOp(op=ast.UAdd() | ast.USub(), operand=ast.Constant(value=value)):
            return type(value) is int
        case ast.Tuple(elts=items) | ast.List(elts=items):
            return all(_literal(item) for item in items)
    return False


def _inert_header(node: ast.FunctionDef) -> bool:
    args = node.args
    parameters = (*args.posonlyargs, *args.args, *args.kwonlyargs,
                  *((args.vararg,) if args.vararg else ()),
                  *((args.kwarg,) if args.kwarg else ()))
    return (not node.decorator_list and node.returns is None and not node.type_params
            and node.type_comment is None and not args.defaults
            and all(value is None for value in args.kw_defaults)
            and all(arg.annotation is None and arg.type_comment is None for arg in parameters))


def _main_guard(node: ast.stmt) -> bool:
    match node:
        case ast.If(
            test=ast.Compare(left=ast.Name(id="__name__"), ops=[ast.Eq()],
                             comparators=[ast.Constant(value="__main__")]),
            orelse=[],
        ):
            return True
    return False


def _globals(table: symtable.SymbolTable) -> tuple[str, ...]:
    # Includes nested lexical scopes without mistaking a comprehension binder
    # for a module dependency. The selected artifact is independently checked
    # again by the bounded source adapter before execution is considered.
    names = set()
    stack = [table]
    while stack:
        current = stack.pop()
        names.update(symbol.get_name() for symbol in current.get_symbols()
                     if symbol.is_global() and symbol.is_referenced())
        stack.extend(current.get_children())
    return tuple(sorted(names))


def _catalog(tree: ast.Module, symbols: symtable.SymbolTable) -> tuple[_Declaration, ...]:
    tables = {(table.get_name(), table.get_lineno()): table
              for table in symbols.get_children() if table.get_type() == "function"}
    declarations = []
    previous_end = 0
    for ordinal, node in enumerate(tree.body):
        # Complete physical lines may not contain two independently selectable
        # statements. In particular, never extract bytes past a semicolon into
        # another declaration or effect.
        _require(node.col_offset == 0 and node.lineno > previous_end and node.end_lineno is not None,
                 "overlapping or non-top-level physical declaration spans")
        previous_end = node.end_lineno
        match node:
            case ast.Expr(value=ast.Constant(value=value)) if ordinal == 0 and type(value) is str:
                item = _Declaration("module_docstring", node, ())
            case ast.Import(names=aliases):
                names = tuple(alias.asname or alias.name.split(".")[0] for alias in aliases)
                item = _Declaration("import", node, names)
            case ast.ImportFrom(module="__future__", level=0, names=aliases):
                _require(all(alias.name == "print_function" and alias.asname is None for alias in aliases),
                         "future directive outside extraction contract")
                item = _Declaration("future_import", node, tuple(alias.name for alias in aliases))
            case ast.ImportFrom(names=aliases):
                _require(all(alias.name != "*" for alias in aliases), "wildcard import may shadow bindings")
                item = _Declaration("import", node, tuple(alias.asname or alias.name for alias in aliases))
            case ast.Assign(targets=targets, value=value, type_comment=None):
                _require(bool(targets) and all(type(target) is ast.Name for target in targets) and _literal(value),
                         "top-level binding must be a literal assigned to names")
                item = _Declaration("literal_binding", node, tuple(target.id for target in targets))
            case ast.FunctionDef(name=name):
                _require(_inert_header(node), "excluded or selected function header may evaluate code")
                table = tables.get((name, node.lineno))
                _require(table is not None, "function symbol table missing")
                assert table is not None
                item = _Declaration("function", node, (name,), _globals(table))
            case _ if ordinal == len(tree.body) - 1 and _main_guard(node):
                item = _Declaration("main_guard", node, ())
            case _:
                raise ExtractionError("top-level effect or declaration outside extraction contract")
        declarations.append(item)
    return tuple(declarations)


def extract_python_closure(raw: bytes, function: str, domains: tuple[tuple[int, int], ...]) -> Closure:
    """Extract exact dependency slices and prove their bounded pure behavior.

    Acceptance is not equivalence to the original initialized module.
    """
    root = function
    _require(type(root) is str and root.isascii() and root.isidentifier(), "root must be an identifier")
    tree, symbols, offsets = _parse(raw)
    declarations = _catalog(tree, symbols)
    bindings: dict[str, int] = {}
    for index, declaration in enumerate(declarations):
        for name in declaration.names:
            _require(name not in _CONTEXT_BINDINGS, "module execution-context binding is not admissible")
            _require(name not in bindings, "duplicate, ambiguous or rebound module declaration")
            bindings[name] = index
    _require(root in bindings and declarations[bindings[root]].kind == "function",
             "selected root must name a unique plain function")
    chosen: set[int] = set()
    active: set[str] = set()

    def visit(name: str) -> None:
        _require(name not in _BUILTINS, "selected declaration would shadow an admitted builtin")
        index = bindings.get(name)
        _require(index is not None, f"unresolved global dependency: {name}")
        assert index is not None
        declaration = declarations[index]
        _require(declaration.kind in ("function", "literal_binding"),
                 f"selected dependency is not a plain function or literal: {name}")
        _require(name not in active, "recursive selected dependency closure")
        if index in chosen:
            return
        active.add(name)
        for dependency in declaration.dependencies:
            if dependency in _BUILTINS and dependency not in bindings:
                continue
            visit(dependency)
        active.remove(name)
        chosen.add(index)

    visit(root)
    inventory: list[Span] = []

    def span(kind: str, names: tuple[str, ...], start: int, end: int,
             selected: bool, reason: str, dependencies: tuple[str, ...] = ()) -> None:
        byte_start, byte_end = offsets[start - 1], offsets[end]
        chunk = raw[byte_start:byte_end]
        inventory.append(Span(kind, names, start, end, byte_start, byte_end, _digest(chunk),
                              selected, reason, dependencies))

    line = 1
    for index, declaration in enumerate(declarations):
        start, end = declaration.node.lineno, declaration.node.end_lineno
        assert end is not None
        if start > line:
            span("trivia", (), line, start - 1, False, "outside AST declaration")
        selected = index in chosen
        reason = ("selected root" if selected and root in declaration.names else
                  "selected dependency" if selected else "not part of fresh selected dependency closure")
        span(declaration.kind, declaration.names, start, end, selected, reason, declaration.dependencies)
        line = end + 1
    if line < len(offsets):
        span("trivia", (), line, len(offsets) - 1, False, "outside AST declaration")
    parts = [raw[item.byte_start:item.byte_end] for item in inventory if item.selected]
    source = b"\n".join(parts)
    program = parse_python_data(source.decode("ascii"), root, domains)
    return Closure(source, _digest(raw), _digest(source), root, tuple(inventory), program)
