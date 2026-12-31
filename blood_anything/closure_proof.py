"""Independently verify original-byte provenance of a selected Python closure.

This module never executes or imports the source. It independently derives
reachable module bindings from the admitted lexical AST grammar, checks every
reported inventory span, reconstructs exact extracted bytes, and then checks
the extracted declaration-only module with the pure-function frontend.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import symtable
import tokenize

from .python_data import parse_python_data
from .python_source import UnsupportedSource

_MAX_BYTES = 65536
_MAX_LINES = 4096
_MAX_AST_NODES = 4096
_MAX_AST_DEPTH = 64
_MAX_DECLARATIONS = 256
_PURE_BUILTINS = frozenset({"format", "int", "zip", "max"})
_CONTEXT_NAMES = frozenset({"__builtins__", "__name__", "__package__", "__spec__",
                            "__loader__", "__file__", "__cached__", "__doc__"})


class ClosureProofError(UnsupportedSource):
    """The selected-closure manifest is not a faithful source-byte proof."""


def _need(condition: bool, message: str) -> None:
    if not condition:
        raise ClosureProofError(message)


def _sha(data: bytes) -> str:
    return sha256(data).hexdigest()


def _module(raw: bytes) -> ast.Module:
    _need(type(raw) is bytes and 0 < len(raw) <= _MAX_BYTES and raw[-1:] == b"\n",
          "invalid bounded LF source snapshot")
    _need(raw.count(b"\n") <= _MAX_LINES and all(v in (9,10) or 32 <= v <= 126 for v in raw),
          "source not canonical ASCII/LF")
    try:
        encoding,_=tokenize.detect_encoding(BytesIO(raw).readline)
        _need(encoding=="utf-8","source not UTF-8")
        tree=ast.parse(raw.decode("ascii"),feature_version=(3,12),type_comments=True)
    except (SyntaxError,UnicodeError,LookupError,RecursionError) as error:
        raise ClosureProofError("invalid bounded source syntax") from error
    _need(not tree.type_ignores and 0 < len(tree.body) <= _MAX_DECLARATIONS,
          "invalid module declaration inventory")
    pending=[(tree,1)]
    count=0
    while pending:
        node,depth=pending.pop()
        count+=1
        _need(count<=_MAX_AST_NODES and depth<=_MAX_AST_DEPTH,"module AST outside proof budget")
        pending.extend((child,depth+1) for child in ast.iter_child_nodes(node))
    return tree


def _literal_syntax(node: ast.AST) -> bool:
    # No evaluation, including for omitted literal bindings.
    if type(node) is ast.Constant:
        return type(node.value) in (str,int,bool,type(None))
    if type(node) is ast.UnaryOp:
        return (type(node.op) in (ast.UAdd,ast.USub) and type(node.operand) is ast.Constant
                and type(node.operand.value) is int)
    if type(node) in (ast.Tuple,ast.List):
        return all(_literal_syntax(child) for child in node.elts)
    return False


def _inert_header(fn: ast.FunctionDef) -> bool:
    args=fn.args
    bindings=list(args.posonlyargs)+list(args.args)+list(args.kwonlyargs)
    if args.vararg is not None: bindings.append(args.vararg)
    if args.kwarg is not None: bindings.append(args.kwarg)
    return (not fn.decorator_list and fn.returns is None and not fn.type_params
            and fn.type_comment is None and not args.defaults
            and all(default is None for default in args.kw_defaults)
            and all(arg.annotation is None and arg.type_comment is None for arg in bindings))


def _is_main_guard(stmt: ast.AST) -> bool:
    if type(stmt) is not ast.If or stmt.orelse:
        return False
    match stmt.test:
        case ast.Compare(left=ast.Name(id="__name__"),ops=[ast.Eq()],
                         comparators=[ast.Constant(value="__main__")]):
            return True
    return False


@dataclass(frozen=True)
class _Declaration:
    node: ast.stmt
    kind: str
    names: tuple[str,...]


def _declarations(tree: ast.Module) -> tuple[_Declaration,...]:
    catalog=[]
    previous_end=0
    for ordinal,statement in enumerate(tree.body):
        _need(statement.col_offset==0 and statement.lineno>previous_end
              and statement.end_lineno is not None, "overlapping original statement line spans")
        previous_end=statement.end_lineno
        match statement:
            case ast.Expr(value=ast.Constant(value=value)) if ordinal==0 and type(value) is str:
                kind,names="module_docstring",()
            case ast.Import(names=aliases):
                kind,names="import",tuple(alias.asname or alias.name.split(".",1)[0] for alias in aliases)
            case ast.ImportFrom(module="__future__",level=0,names=aliases):
                _need(all(a.name=="print_function" and a.asname is None for a in aliases),
                      "unknown future semantics")
                kind,names="future_import",tuple(a.name for a in aliases)
            case ast.ImportFrom(names=aliases):
                _need(all(a.name!="*" for a in aliases),"ambiguous wildcard bindings")
                kind,names="import",tuple(a.asname or a.name for a in aliases)
            case ast.Assign(targets=targets,value=value,type_comment=None):
                _need(bool(targets) and all(type(t) is ast.Name for t in targets)
                      and _literal_syntax(value),"nonliteral module initialization")
                kind,names="literal_binding",tuple(t.id for t in targets)
            case ast.FunctionDef(name=name):
                _need(_inert_header(statement),"function header may execute code")
                kind,names="function",(name,)
            case _ if ordinal==len(tree.body)-1 and _is_main_guard(statement):
                kind,names="main_guard",()
            case _:
                raise ClosureProofError("unknown module-level effect")
        catalog.append(_Declaration(statement,kind,names))
    return tuple(catalog)


def _bound_lexically(fn: ast.FunctionDef) -> set[str]:
    """Collect original function locals before evaluating any reference."""
    local={p.arg for p in fn.args.args+fn.args.posonlyargs+fn.args.kwonlyargs}
    if fn.args.vararg is not None: local.add(fn.args.vararg.arg)
    if fn.args.kwarg is not None: local.add(fn.args.kwarg.arg)
    pending=list(fn.body)
    while pending:
        stmt=pending.pop()
        # The strict extracted frontend checks the full selected grammar.
        # Limit the independent proof to that grammar rather than infer
        # semantics for unsupported assignment or scope constructs.
        if type(stmt) is ast.Assign:
            _need(len(stmt.targets)==1 and type(stmt.targets[0]) is ast.Name,
                  "selected function assignment outside lexical proof")
            local.add(stmt.targets[0].id)
        elif type(stmt) is ast.If:
            pending.extend(stmt.body)
            pending.extend(stmt.orelse)
        elif type(stmt) is ast.Return:
            pass
        elif (stmt is fn.body[0] and type(stmt) is ast.Expr
              and type(stmt.value) is ast.Constant and type(stmt.value.value) is str):
            pass
        else:
            raise ClosureProofError("selected function statement outside lexical proof")
    return local


def _binder_names(node: ast.AST) -> set[str]:
    if type(node) is ast.Name:
        return {node.id}
    if type(node) is ast.Tuple and node.elts and all(type(item) is ast.Name for item in node.elts):
        names={item.id for item in node.elts}
        _need(len(names)==len(node.elts),"duplicate comprehension binding")
        return names
    raise ClosureProofError("unknown comprehension binding")


def _lexical_globals(fn: ast.FunctionDef) -> tuple[str,...]:
    """Independent AST reference traversal; no symbol-table closure algorithm."""
    globals_: set[str]=set()
    locals_=_bound_lexically(fn)

    def visit(node: ast.AST, scope: set[str]) -> None:
        if type(node) is ast.Name:
            if type(node.ctx) is ast.Load and node.id not in scope:
                globals_.add(node.id)
            return
        if type(node) is ast.ListComp:
            # Iterator is evaluated in the enclosing scope BEFORE the target
            # binding shadows it. Each filter/element sees the new binding.
            inner=scope.copy()
            for generator in node.generators:
                visit(generator.iter,inner)
                inner.update(_binder_names(generator.target))
                for condition in generator.ifs: visit(condition,inner)
            visit(node.elt,inner)
            return
        for child in ast.iter_child_nodes(node):
            visit(child,scope)

    for statement in fn.body:
        visit(statement,locals_)
    return tuple(sorted(globals_))


def _excluded_symbol_inventory(raw: bytes) -> dict[tuple[str,int],tuple[str,...]]:
    """Cross-check diagnostic refs on omitted definitions (not selection)."""
    try:
        module=symtable.symtable(raw.decode("ascii"),"<original inventory>","exec")
    except (SyntaxError,RecursionError) as error:
        raise ClosureProofError("original symbol inventory invalid") from error
    result={}
    for table in module.get_children():
        if table.get_type()!="function":
            continue
        pending=[table]
        names=set()
        while pending:
            child=pending.pop()
            names.update(s.get_name() for s in child.get_symbols() if s.is_global() and s.is_referenced())
            pending.extend(child.get_children())
        result[(table.get_name(),table.get_lineno())]=tuple(sorted(names))
    return result


def _names_field(value: object,expected: tuple[str,...]) -> bool:
    return type(value) in (list,tuple) and len(value)==len(expected) and all(
        type(item) is str and item==name for item,name in zip(value,expected,strict=True))


def _span_row(row: object, *, kind: str, names: tuple[str,...], dependencies: tuple[str,...],
              start: int, end: int, selected: bool, reason: str, raw: bytes, offsets: list[int]) -> None:
    keys={"kind","names","dependencies","start_line","end_line","byte_start","byte_end",
          "selected","reason","sha256"}
    _need(type(row) is dict and set(row)==keys,"invalid inventory span fields")
    byte_start,byte_end=offsets[start-1],offsets[end]
    _need(type(row["kind"]) is str and row["kind"]==kind
          and _names_field(row["names"],names)
          and _names_field(row["dependencies"],dependencies)
          and all(type(row[field]) is int and row[field]==value for field,value in
                  (("start_line",start),("end_line",end),("byte_start",byte_start),("byte_end",byte_end)))
          and type(row["selected"]) is bool and row["selected"]==selected
          and type(row["reason"]) is str and row["reason"]==reason
          and type(row["sha256"]) is str and row["sha256"]==_sha(raw[byte_start:byte_end]),
          "inventory span does not match original declaration or exact bytes")


def verify_python_closure(raw: bytes, extracted: bytes, manifest: dict, domains: tuple, *, function: str):
    """Return a checked pure-value Program only after independent proof checks.

    The proof concerns the fresh selected declarations, never execution or
    mutated/module-initialized state of the omitted application. It has no
    knowledge of a project name, file digest allowlist or expected output.
    """
    required={"schema_version","root","source_sha256","extracted_sha256",
              "extraction_separator","module_initialized","source_executed","spans"}
    _need(type(manifest) is dict and set(manifest)==required,"invalid extraction manifest fields")
    _need(type(manifest["schema_version"]) is int and manifest["schema_version"]==1
          and type(manifest["root"]) is str and manifest["root"].isascii()
          and manifest["root"].isidentifier() and manifest["root"]==function
          and type(function) is str and type(manifest["extraction_separator"]) is str
          and manifest["extraction_separator"]=="LF"
          and manifest["module_initialized"] is False and manifest["source_executed"] is False
          and type(manifest["spans"]) is list,
          "invalid extraction proof scope or schema")
    original=_module(raw)
    candidate=_module(extracted)
    _need(type(manifest["source_sha256"]) is str and manifest["source_sha256"]==_sha(raw)
          and type(manifest["extracted_sha256"]) is str and manifest["extracted_sha256"]==_sha(extracted),
          "source/extracted snapshot digest mismatch")
    root=manifest["root"]
    declarations=_declarations(original)
    bindings={}
    for index,decl in enumerate(declarations):
        for name in decl.names:
            _need(name not in bindings and name not in _CONTEXT_NAMES,
                  "duplicate or execution-context module binding")
            bindings[name]=index
    _need(root in bindings and declarations[bindings[root]].kind=="function",
          "selected root is not a declared function")
    chosen=set()
    active=set()
    selected_edges={}

    def select(index: int) -> None:
        _need(index not in active,"recursive selected dependency")
        if index in chosen: return
        item=declarations[index]
        _need(item.kind in ("function","literal_binding") and not _PURE_BUILTINS.intersection(item.names),
              "imported or shadowed dependency")
        active.add(index)
        deps=_lexical_globals(item.node) if item.kind=="function" else ()
        selected_edges[index]=deps
        for name in deps:
            if name in _PURE_BUILTINS and name not in bindings:
                continue
            _need(name in bindings,"missing selected dependency")
            select(bindings[name])
        active.remove(index)
        chosen.add(index)

    select(bindings[root])
    # The independently discovered selected closure must agree with the
    # diagnostic lexical inventory as another cross-check, not as its oracle.
    diagnostics=_excluded_symbol_inventory(raw)
    offsets=[0]+[index+1 for index,value in enumerate(raw) if value==10]
    rows=manifest["spans"]
    row_index=0
    selected_nodes=[]
    selected_chunks=[]

    def span(kind,names,deps,start,end,selected,reason):
        nonlocal row_index
        _need(row_index<len(rows),"inventory omits original declaration/text range")
        _span_row(rows[row_index],kind=kind,names=names,dependencies=deps,start=start,end=end,
                  selected=selected,reason=reason,raw=raw,offsets=offsets)
        row_index+=1
        if selected:
            selected_chunks.append(raw[offsets[start-1]:offsets[end]])

    line=1
    for index,item in enumerate(declarations):
        start,end=item.node.lineno,item.node.end_lineno
        if start>line: span("trivia",(),(),line,start-1,False,"outside AST declaration")
        deps=()
        if item.kind=="function":
            key=(item.names[0],start)
            _need(key in diagnostics,"missing original function symbol inventory")
            deps=diagnostics[key]
            if index in chosen:
                _need(deps==selected_edges[index],"independent lexical dependency disagreement")
        selected=index in chosen
        reason=("selected root" if selected and root in item.names else
                "selected dependency" if selected else "not part of fresh selected dependency closure")
        span(item.kind,item.names,deps,start,end,selected,reason)
        if selected: selected_nodes.append(item.node)
        line=end+1
    if line<len(offsets): span("trivia",(),(),line,len(offsets)-1,False,"outside AST declaration")
    _need(row_index==len(rows),"manifest adds nonexistent inventory span")
    _need(extracted==b"\n".join(selected_chunks),"candidate differs from selected original byte ranges")
    _need([ast.dump(node,include_attributes=False) for node in candidate.body]==
          [ast.dump(node,include_attributes=False) for node in selected_nodes],
          "selected declarations changed AST after extraction")
    return parse_python_data(extracted.decode("ascii"),root,domains)
