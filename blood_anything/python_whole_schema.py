"""Whole-original-module admission for a finite declared argparse CLI.

The inventory proves why every top-level declaration can be initialized. A
selected AST projection is evidence for semantic lowering only: the source
observer must run the same original byte snapshot, never the projection.
"""

from __future__ import annotations

import ast
import warnings
from dataclasses import asdict, dataclass

from .cli_schema import CliSchema, parse_argparse_schema
from .data_ir import Program, VectorT
from .python_closure import Span, _CONTEXT_BINDINGS, _catalog, _digest, _parse
from .python_data import literal, plain_parameters, statements
from .python_schema_state import _parser_binding, _root_guard, _safe_local
from .python_source import UnsupportedSource
from .python_state import _immutable


MAX_BYTES = 16 * 1024
_BUILTINS = frozenset(("int", "format", "zip", "max", "print"))
_IMPORTS = frozenset(("sys", "argparse"))
_RESERVED = _CONTEXT_BINDINGS | _BUILTINS | _IMPORTS | {"print_function"}


class WholeSchemaError(UnsupportedSource):
    """Original module initialization or reachability is not proved."""


@dataclass(frozen=True, slots=True)
class WholeModule:
    source_sha256: str
    analysis_projection: bytes
    analysis_projection_sha256: str
    root: str
    owner: str
    initial: object
    owner_kind: VectorT
    declarations: dict[str, ast.FunctionDef]
    options: str
    blueprint: str
    schema: CliSchema
    inventory: tuple[Span, ...]

    def manifest(self) -> dict[str, object]:
        return {
            "schema_version": 1,
            "root": self.root,
            "owner": self.owner,
            "parser_blueprint": self.blueprint,
            "source_sha256": self.source_sha256,
            "analysis_projection_sha256": self.analysis_projection_sha256,
            "analysis_projection_separator": "LF",
            "execution_snapshot": "original",
            "source_executed": False,
            "spans": [dict(asdict(span), names=list(span.names), dependencies=list(span.dependencies))
                      for span in self.inventory],
        }


@dataclass(frozen=True, slots=True)
class WholePlan:
    program: Program
    schema: CliSchema
    module: WholeModule

    def manifest(self) -> dict[str, object]:
        return self.module.manifest()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise WholeSchemaError(message)


def _metadata(node: ast.expr) -> bool:
    """Only unused immutable scalars; never evaluate initializers."""
    match node:
        case ast.Constant(value=value):
            if type(value) is str:
                return len(value) <= 512 and all(32 <= ord(c) <= 126 for c in value)
            if type(value) is int:
                return -(2**31) <= value < 2**31
            return type(value) is bool or value is None
        case ast.UnaryOp(op=ast.UAdd() | ast.USub(), operand=ast.Constant(value=value)) if type(value) is int:
            signed = value if type(node.op) is ast.UAdd else -value
            return -(2**31) <= signed < 2**31
    return False


def inspect_whole_schema(raw: bytes) -> WholeModule:
    """Inventory and compile-check original bytes without executing the source."""
    # The original runner compiles all function bodies, including unreachable
    # ones. Parsing itself can also emit diagnostics (e.g. invalid escapes).
    # No compile warning may leak or hide behind the caller's warning filter.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        try:
            return _inspect_whole_schema(raw)
        except Warning as error:
            raise WholeSchemaError("whole original compile diagnostic") from error


def _inspect_whole_schema(raw: bytes) -> WholeModule:
    _require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES,
             "whole CLI source exceeds bounded 16 KiB size")
    # Shared canonical byte/span and bounded AST rules from declared-closure
    # extraction. Whole-file initialization uses additional restrictions below.
    tree, symbols, offsets = _parse(raw)
    catalog = _catalog(tree, symbols)
    root = _root_guard(tree.body[-1])
    bindings: dict[str, int] = {}
    kinds: list[str] = []
    imports: set[str] = set()
    declarations: dict[str, ast.FunctionDef] = {}
    owner: str | None = None
    initial: object | None = None
    owner_kind: VectorT | None = None
    initialization_started = False

    for index, item in enumerate(catalog):
        node = item.node
        kind = item.kind
        if kind == "import":
            _require(not initialization_started and type(node) is ast.Import and len(node.names) == 1
                     and node.names[0].name in _IMPORTS and node.names[0].asname is None,
                     "only reviewed ordinary sys/argparse imports may initialize whole module")
            imports.add(node.names[0].name)
            kind = "stdlib_import"
        elif kind == "future_import":
            # The shared catalog admits exactly unaliased print_function.
            # It is redundant on the pinned Python 3 observation lane.
            _require(not initialization_started, "future directive must precede initialization")
        elif kind == "literal_binding":
            assert type(node) is ast.Assign
            initialization_started = True
            if type(node.value) is ast.List:
                _require(owner is None and not declarations and len(item.names) == 1
                         and _safe_local(item.names[0]), "only one fresh literal vector owner is admitted")
                owner = item.names[0]
                initial, owner_kind = literal(node.value)
                _require(type(owner_kind) is VectorT and _immutable(owner_kind.item),
                         "owner rows must be immutable")
                kind = "literal_owner"
            else:
                _require(_metadata(node.value), "metadata initializer must be an inert bounded scalar")
                kind = "literal_metadata"
        elif kind == "function":
            assert type(node) is ast.FunctionDef
            initialization_started = True
            _require(owner is not None and _safe_local(node.name) and node.name != owner,
                     "functions require one preceding owner and distinct safe bindings")
            names = plain_parameters(node)
            _require(all(_safe_local(name) and name != owner for name in names),
                     "owner or reserved function parameter shadow")
            declarations[node.name] = node
        elif kind not in ("module_docstring", "main_guard"):
            raise WholeSchemaError("unsupported whole-module initialization")

        for name in item.names:
            _require(name not in bindings, "duplicate, ambiguous or rebound module declaration")
            if kind not in ("stdlib_import", "future_import"):
                _require(name not in _RESERVED, "reserved original-module binding")
            bindings[name] = index
        kinds.append(kind)

    _require(imports == _IMPORTS and owner is not None and owner_kind is not None
             and initial is not None and root in declarations,
             "incomplete original CLI module declarations")
    assert owner is not None and owner_kind is not None and initial is not None
    # The exact bounded raw snapshot, not an AST projection, must also form a
    # valid Python code object. This checks compiler-only syntax errors in
    # excluded bodies without importing, evaluating or executing any source.
    try:
        compile(raw, "<whole CLI static admission>", "exec", dont_inherit=True, optimize=0)
    except (SyntaxError, ValueError, TypeError, OverflowError, RecursionError) as error:
        raise WholeSchemaError("whole original does not compile") from error
    main = declarations[root]
    main_body = statements(main.body)
    _require(not plain_parameters(main) and len(main_body) >= 2, "main requires parser and terminal exit")
    options, blueprint = _parser_binding(main_body[0])
    _require(blueprint in declarations and blueprint != root and options != owner,
             "parser blueprint missing or ambiguous")
    schema = parse_argparse_schema(declarations[blueprint])

    reachable: set[str] = set()
    active: set[str] = set()

    def visit(name: str) -> None:
        _require(name not in active, "recursive selected CLI dependency closure")
        if name in reachable:
            return
        _require(name in declarations, "unknown direct CLI dependency")
        active.add(name)
        for dependency in catalog[bindings[name]].dependencies:
            if dependency in _BUILTINS:
                continue
            index = bindings.get(dependency)
            _require(index is not None, f"unresolved global CLI dependency: {dependency}")
            assert index is not None
            if kinds[index] == "function":
                visit(dependency)
            else:
                _require(kinds[index] in ("stdlib_import", "literal_owner"),
                         f"CLI depends on unadmitted metadata or declaration: {dependency}")
        active.remove(name)
        reachable.add(name)

    visit(root)
    _require(blueprint in reachable, "parser blueprint must be reachable")
    selected = {name: fn for name, fn in declarations.items() if name in reachable}

    inventory: list[Span] = []

    def span(kind: str, names: tuple[str, ...], start: int, end: int,
             included: bool, reason: str, dependencies: tuple[str, ...] = ()) -> None:
        byte_start, byte_end = offsets[start - 1], offsets[end]
        inventory.append(Span(kind, names, start, end, byte_start, byte_end,
                              _digest(raw[byte_start:byte_end]), included, reason, dependencies))

    line = 1
    for index, item in enumerate(catalog):
        start, end = item.node.lineno, item.node.end_lineno
        assert end is not None
        if start > line:
            span("trivia", (), line, start - 1, False, "outside AST declaration")
        kind = kinds[index]
        included = kind in ("stdlib_import", "literal_owner", "main_guard") or (
            kind == "function" and item.names[0] in reachable)
        if kind == "function":
            reason = ("reachable CLI root" if included and root in item.names else
                      "reachable CLI dependency" if included else "unreachable body, inert function definition")
        else:
            reason = {
                "module_docstring": "ordinary inert module docstring",
                "future_import": "redundant Python 3 print_function directive",
                "stdlib_import": "reviewed standard-library import",
                "literal_metadata": "inert unreferenced literal metadata",
                "literal_owner": "unique literal owner initializer",
                "main_guard": "exact original CLI entry guard",
            }[kind]
        span(kind, item.names, start, end, included, reason, item.dependencies)
        line = end + 1
    if line < len(offsets):
        span("trivia", (), line, len(offsets) - 1, False, "outside AST declaration")
    # This projection is only proof/audit evidence. All process observations
    # must execute the exact original source bytes, including initialized
    # declarations that are deliberately outside the runtime IR closure.
    projection = b"\n".join(raw[item.byte_start:item.byte_end] for item in inventory if item.selected)
    return WholeModule(_digest(raw), projection, _digest(projection), root, owner, initial, owner_kind,
                       selected, options, blueprint, schema, tuple(inventory))


def parse_whole_schema(raw: bytes, positional_domains: tuple[tuple[int, int], ...]) -> WholePlan:
    """Prove exact whole-module initialization and complete reachable CLI."""
    from .python_schema_state import lower_verified_schema_module

    module = inspect_whole_schema(raw)
    program = lower_verified_schema_module(
        module.owner, module.initial, module.owner_kind, module.declarations,
        module.root, module.options, module.blueprint, module.schema, positional_domains)
    return WholePlan(program, module.schema, module)
