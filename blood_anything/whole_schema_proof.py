"""Independent original-source inventory and full CLI reachable-path verifier.

This checks the analysis projection as provenance evidence only. It never
executes source, including the projection. A separate observer must use the
exact original snapshot under the reviewed whole-module execution policy.
"""
from __future__ import annotations

import ast
import warnings

from .cli_schema import parse_argparse_schema
from .closure_proof import (
    ClosureProofError, _binder_names, _declarations, _excluded_symbol_inventory,
    _module, _need, _sha, _span_row,
)
from .python_data import literal
from .python_schema_state import lower_verified_schema_module

_MAX_WHOLE_BYTES=16384
_CONTEXT_NAMES=frozenset({"__builtins__","__name__","__package__","__spec__",
                          "__loader__","__file__","__cached__","__doc__"})
_BUILTINS=frozenset({"int","format","zip","max","print"})
_RESERVED=_CONTEXT_NAMES|_BUILTINS|{"sys","argparse","print_function"}


def _lexical_names(fn: ast.FunctionDef) -> set[str]:
    """Collect function-scope locals without using symtable for selection."""
    local={p.arg for p in fn.args.posonlyargs+fn.args.args+fn.args.kwonlyargs}
    if fn.args.vararg is not None: local.add(fn.args.vararg.arg)
    if fn.args.kwarg is not None: local.add(fn.args.kwarg.arg)
    pending=list(fn.body)
    while pending:
        stmt=pending.pop()
        if type(stmt) is ast.Assign:
            _need(len(stmt.targets)==1,"selected assignment outside whole CLI proof")
            target=stmt.targets[0]
            if type(target) is ast.Subscript:
                _need(type(target.value) is ast.Name,"invalid selected owner assignment")
            else:
                local.update(_binder_names(target))
        elif type(stmt) is ast.If:
            pending.extend(stmt.body)
            pending.extend(stmt.orelse)
        elif type(stmt) is ast.For:
            local.update(_binder_names(stmt.target))
            pending.extend(stmt.body)
            pending.extend(stmt.orelse)
        elif type(stmt) in (ast.Return,ast.Expr):
            pass
        else:
            raise ClosureProofError("selected statement outside independent CLI grammar")
    return local


def _lexical_refs(fn: ast.FunctionDef) -> tuple[str,...]:
    names=set()
    outer=_lexical_names(fn)

    def visit(node,scope):
        if type(node) is ast.Name:
            if type(node.ctx) is ast.Load and node.id not in scope:
                names.add(node.id)
            return
        if type(node) is ast.ListComp:
            # The iterator uses the old enclosing bindings; each target then
            # shadows only inside the comprehension, including nested filters.
            inner=scope.copy()
            for generator in node.generators:
                visit(generator.iter,inner)
                inner.update(_binder_names(generator.target))
                for condition in generator.ifs: visit(condition,inner)
            visit(node.elt,inner)
            return
        for child in ast.iter_child_nodes(node):
            visit(child,scope)

    for stmt in fn.body: visit(stmt,outer)
    return tuple(sorted(names))


def _entry_name(guard):
    match guard:
        case ast.If(test=ast.Compare(left=ast.Name(id="__name__"),ops=[ast.Eq()],
                     comparators=[ast.Constant(value="__main__")]),orelse=[],
                    body=[ast.Expr(value=ast.Call(func=ast.Name(id=name),args=[],keywords=[]))]):
            return name
    raise ClosureProofError("whole CLI requires exact no-argument main guard")


def _schema_binding(main):
    body=main.body
    if (body and type(body[0]) is ast.Expr and type(body[0].value) is ast.Constant
            and type(body[0].value.value) is str):
        body=body[1:]
    _need(bool(body),"missing parser invocation")
    match body[0]:
        case ast.Assign(targets=[ast.Name(id=options)],type_comment=None,
                    value=ast.Call(func=ast.Name(id=blueprint),args=[],keywords=[])):
            return options,blueprint
    raise ClosureProofError("whole CLI requires parser assignment at entry")


def _safe_local(name):
    # print_function is reserved as a module declaration, not as an
    # ordinary lexical parameter. Module bindings are checked separately.
    return (name.isascii() and name.isidentifier() and not name.startswith("__")
            and name not in _BUILTINS and name not in ("sys","argparse"))

def _plain_names(fn,owner):
    args=fn.args
    names=tuple(p.arg for p in args.args)
    _need(not args.posonlyargs and args.vararg is None and not args.kwonlyargs and not args.kw_defaults
          and args.kwarg is None and not args.defaults and len(names)<=8
          and len(set(names))==len(names) and all(_safe_local(n) and n!=owner for n in names),
          "unsupported original function parameter bindings")
    return names

def _metadata(node):
    if type(node) is ast.Constant:
        value=node.value
        if type(value) is str:return len(value)<=512 and all(32<=ord(c)<=126 for c in value)
        if type(value) is int:return -(2**31)<=value<2**31
        return type(value) is bool or value is None
    if type(node) is ast.UnaryOp and type(node.op) in (ast.UAdd,ast.USub) and type(node.operand) is ast.Constant and type(node.operand.value) is int:
        value=node.operand.value if type(node.op) is ast.UAdd else -node.operand.value
        return -(2**31)<=value<2**31
    return False

def verify_whole_schema(raw: bytes, analysis_projection: bytes, manifest: dict, positional_domains: tuple):
    """Check exact full snapshot without allowing original compile diagnostics."""
    # Unlike a declared-function projection, a whole-original observation
    # compiles even unreachable function bodies. Warnings would contaminate
    # stderr and are outside the proved completed-process behavior.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        try:
            return _verify_whole_schema(raw,analysis_projection,manifest,positional_domains)
        except Warning as error:
            raise ClosureProofError("whole original compile diagnostic") from error


def _verify_whole_schema(raw: bytes, analysis_projection: bytes, manifest: dict, positional_domains: tuple):
    """Check exact full snapshot, independent closure, projection and typed proof."""
    keys={"schema_version","root","owner","parser_blueprint","source_sha256",
          "analysis_projection_sha256","analysis_projection_separator",
          "execution_snapshot","source_executed","spans"}
    _need(type(manifest) is dict and set(manifest)==keys,"invalid whole CLI manifest fields")
    _need(type(manifest["schema_version"]) is int and manifest["schema_version"]==1
          and manifest["analysis_projection_separator"]=="LF"
          and manifest["execution_snapshot"]=="original" and manifest["source_executed"] is False
          and type(manifest["spans"]) is list,
          "whole CLI manifest must name the unexecuted original snapshot")
    _need(type(raw) is bytes and len(raw)<=_MAX_WHOLE_BYTES,"whole source exceeds 16KiB byte bound")
    original=_module(raw)
    projection=_module(analysis_projection)
    _need(manifest["source_sha256"]==_sha(raw)
          and manifest["analysis_projection_sha256"]==_sha(analysis_projection),
          "whole CLI source/projection digest mismatch")
    declarations=_declarations(original)
    bindings={}
    imports=set()
    owner_index=None
    owner=None
    constructor_seen=False
    functions_seen=False
    for index,item in enumerate(declarations):
        for name in item.names:
            _need(name not in bindings and (item.kind in ("import","future_import") or name not in _RESERVED),
                  "ambiguous or execution-context binding in original module")
            bindings[name]=index
        if item.kind=="import":
            _need(not constructor_seen and type(item.node) is ast.Import and len(item.node.names)==1
                  and item.node.names[0].name in ("sys","argparse")
                  and item.node.names[0].asname is None,"whole original may import only ordinary sys/argparse")
            imports.add(item.node.names[0].name)
        elif item.kind=="future_import":
            _need(not constructor_seen,"future directive follows initialization")
        elif item.kind=="literal_binding":
            constructor_seen=True
            if type(item.node.value) is ast.List:
                _need(owner_index is None and not functions_seen and len(item.names)==1 and _safe_local(item.names[0]),
                      "original module owner must be uniquely bound before functions")
                owner_index=index;owner=item.names[0]
            else:
                _need(_metadata(item.node.value),"original metadata must be inert bounded scalar")
        elif item.kind=="function":
            constructor_seen=True;functions_seen=True
            _need(owner is not None and _safe_local(item.names[0]) and item.names[0]!=owner,
                  "original function binding outside whole CLI scope")
            _plain_names(item.node,owner)
    _need(imports=={"sys","argparse"} and declarations[-1].kind=="main_guard" and owner_index is not None,
          "whole CLI lacks exact import, owner and entry contract")
    try:
        # The original, including omitted bodies, must be compilable as an
        # actual Python module. This produces a code object, never runs it.
        compile(raw,"<whole CLI static proof>","exec",dont_inherit=True,optimize=0)
    except (SyntaxError,ValueError,TypeError,OverflowError,RecursionError) as error:
        raise ClosureProofError("whole original does not compile") from error

    root=_entry_name(declarations[-1].node)
    _need(root in bindings and declarations[bindings[root]].kind=="function",
          "whole CLI root is not a declared function")
    options,blueprint=_schema_binding(declarations[bindings[root]].node)
    _need(blueprint in bindings and declarations[bindings[blueprint]].kind=="function",
          "whole CLI parser blueprint is not a declared function")
    chosen=set()
    active=set()
    literal_owners=set()
    lexical={}
    def visit(name):
        index=bindings[name]
        _need(index not in active,"recursive whole CLI helper")
        if index in chosen: return
        item=declarations[index]
        _need(item.kind=="function","selected whole CLI dependency must be a function")
        active.add(index)
        deps=_lexical_refs(item.node)
        lexical[index]=deps
        for dep in deps:
            if dep in _BUILTINS and dep not in bindings:
                continue
            _need(dep in bindings,"unresolved original global dependency")
            dep_index=bindings[dep]
            other=declarations[dep_index]
            if other.kind=="function":
                visit(dep)
            elif other.kind=="import":
                _need(dep in imports,"unapproved imported dependency")
            elif other.kind=="literal_binding":
                _need(dep_index==owner_index,"reachable code reads unadmitted literal metadata")
                literal_owners.add(dep_index)
            else:
                raise ClosureProofError("selected dependency outside original CLI policy")
        active.remove(index);chosen.add(index)

    visit(root)
    _need(bindings[blueprint] in chosen and literal_owners<={owner_index},
          "whole CLI requires declared owner and reachable parser blueprint")
    owner_decl=declarations[owner_index]
    _need(manifest["root"]==root and manifest["owner"]==owner and manifest["parser_blueprint"]==blueprint,
          "manifest root/owner/parser differs from original declarations")
    diagnostics=_excluded_symbol_inventory(raw)
    offsets=[0]+[i+1 for i,c in enumerate(raw) if c==10]
    rows=manifest["spans"]
    row_index=0
    selected_nodes=[];chunks=[]
    functions={}
    line=1

    def span(kind,names,deps,start,end,selected,reason):
        nonlocal row_index
        _need(row_index<len(rows),"whole CLI manifest omits original range")
        _span_row(rows[row_index],kind=kind,names=names,dependencies=deps,start=start,end=end,
                  selected=selected,reason=reason,raw=raw,offsets=offsets)
        row_index+=1
        if selected: chunks.append(raw[offsets[start-1]:offsets[end]])

    for index,item in enumerate(declarations):
        start,end=item.node.lineno,item.node.end_lineno
        if start>line:
            span("trivia",(),(),line,start-1,False,"outside AST declaration")
        kind=item.kind
        deps=()
        selected=False
        if kind=="import":
            kind="stdlib_import"
            selected=True
            reason="reviewed standard-library import"
        elif kind=="future_import":
            reason="redundant Python 3 print_function directive"
        elif kind=="literal_binding":
            if index==owner_index:
                kind="literal_owner";selected=True;reason="unique literal owner initializer"
            else:
                kind="literal_metadata";reason="inert unreferenced literal metadata"
        elif kind=="function":
            key=(item.names[0],start)
            _need(key in diagnostics,"missing whole original function inventory")
            deps=diagnostics[key]
            if index in chosen:
                _need(deps==lexical[index],"independent lexical dependency disagreement")
                selected=True
                functions[item.names[0]]=item.node
                reason="reachable CLI root" if item.names[0]==root else "reachable CLI dependency"
            else:
                reason="unreachable body, inert function definition"
        elif kind=="main_guard":
            selected=True;reason="exact original CLI entry guard"
        elif kind=="module_docstring":
            reason="ordinary inert module docstring"
        else:
            raise ClosureProofError("unknown original declaration inventory")
        span(kind,item.names,deps,start,end,selected,reason)
        if selected:selected_nodes.append(item.node)
        line=end+1
    if line<len(offsets):span("trivia",(),(),line,len(offsets)-1,False,"outside AST declaration")
    _need(row_index==len(rows),"manifest adds nonexistent original range")
    _need(analysis_projection==b"\n".join(chunks),"analysis projection differs from original selected byte ranges")
    _need([ast.dump(node,include_attributes=False) for node in projection.body]==
          [ast.dump(node,include_attributes=False) for node in selected_nodes],
          "analysis projection changed original declaration AST")
    initial,owner_kind=literal(owner_decl.node.value)
    schema=parse_argparse_schema(functions[blueprint])
    program=lower_verified_schema_module(owner,initial,owner_kind,functions,root,options,blueprint,
                                         schema,positional_domains)
    return program,schema
