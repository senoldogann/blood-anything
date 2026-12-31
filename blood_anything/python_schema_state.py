"""Strict argparse declaration and explicit module-owner state/trace lowering."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from io import BytesIO
import tokenize

from .cli_schema import parse_argparse_schema, schema_domains
from .data_ir import (
    ASCII, BOOL, I32, Call, Concat, Function, I32Binary, Let, Lit, Nonzero,
    Program, Project, Ref, Rows, TupleOf, TupleT, VecAppend, VectorT,
    check_schema_cli,
)
from .python_data import Lower, Scope, Unsupported, literal, plain_parameters, require, statements, MAX_SOURCE_CHARS
from .python_state import (
    _StateLower, _Flow, _TRACE, _TRACE_TYPE, _immutable, _local_name, _names,
)


@dataclass(frozen=True)
class _Namespace:
    fields: tuple[tuple[str,object],...]
    ir_type: TupleT


@dataclass(frozen=True)
class _Effects:
    reads: bool=False
    writes: bool=False
    prints: bool=False

    @property
    def changes(self):
        return self.writes or self.prints

    def union(self,other):
        return _Effects(self.reads or other.reads,self.writes or other.writes,self.prints or other.prints)


def _ir_type(kind):
    return kind.ir_type if type(kind) is _Namespace else kind


def _safe_local(name):
    return _local_name(name) and name!="argparse"


def _root_guard(node):
    match node:
        case ast.If(test=ast.Compare(left=ast.Name(id="__name__"),ops=[ast.Eq()],
                     comparators=[ast.Constant(value="__main__")]),orelse=[],
                    body=[ast.Expr(value=ast.Call(func=ast.Name(id=name),args=[],keywords=[]))]):
            require(_safe_local(name),"invalid entry guard name")
            return name
    raise Unsupported("expected exact no-argument main guard")


def _parser_binding(stmt):
    match stmt:
        case ast.Assign(targets=[ast.Name(id=target)],type_comment=None,
                    value=ast.Call(func=ast.Name(id=blueprint),args=[],keywords=[])):
            require(_safe_local(target) and _safe_local(blueprint),"invalid parser binding")
            return target,blueprint
    raise Unsupported("entry must begin by assigning declared parser result")


def _terminal_status(stmt):
    match stmt:
        case ast.Expr(value=ast.Call(func=ast.Attribute(value=ast.Name(id="sys"),attr="exit"),
                                     args=[status],keywords=[])):
            return status
    raise Unsupported("entry must end with ordinary sys.exit(integer)")


def _module(source):
    require(type(source) is str and source.isascii() and len(source)<=MAX_SOURCE_CHARS,
            "source outside bounded ASCII size")
    cookie=source.replace("\r\n","\n").replace("\r","\n").encode("ascii")
    try:
        encoding,_=tokenize.detect_encoding(BytesIO(cookie).readline)
        require(encoding=="utf-8","source must use UTF-8")
        parsed=ast.parse(source,feature_version=(3,12),type_comments=True)
    except (SyntaxError,UnicodeError,LookupError,RecursionError) as error:
        raise Unsupported("invalid or excessively nested Python source") from error
    require(not parsed.type_ignores,"type-ignore statements unsupported")
    body=statements(parsed.body)
    require(len(body)>=5,"expected imports, literal module owner, functions and main guard")
    imports=set()
    owner=None
    initial=None
    owner_kind=None
    declarations={}
    root=_root_guard(body[-1])
    for stmt in body[:-1]:
        if type(stmt) is ast.Import:
            require(owner is None and not declarations and len(stmt.names)==1 and
                    stmt.names[0].name in ("sys","argparse") and stmt.names[0].asname is None
                    and stmt.names[0].name not in imports,"only ordinary distinct sys/argparse imports")
            imports.add(stmt.names[0].name)
        elif type(stmt) is ast.Assign:
            require(owner is None and not declarations and stmt.type_comment is None
                    and len(stmt.targets)==1 and type(stmt.targets[0]) is ast.Name
                    and _safe_local(stmt.targets[0].id) and type(stmt.value) is ast.List,
                    "only one fresh module-owned literal vector is admitted")
            owner=stmt.targets[0].id
            initial,owner_kind=literal(stmt.value)
            require(type(owner_kind) is VectorT and _immutable(owner_kind.item),"owner rows must be immutable")
        elif type(stmt) is ast.FunctionDef:
            require(_safe_local(stmt.name) and stmt.name!=owner and stmt.name not in declarations,
                    "duplicate or reserved function binding")
            names=plain_parameters(stmt)
            require(all(_safe_local(name) and name!=owner for name in names),"owner or reserved parameter shadow")
            declarations[stmt.name]=stmt
        else:
            raise Unsupported("unsupported module initialization or declaration")
    require(imports=={"sys","argparse"} and owner is not None and root in declarations,
            "incomplete declared CLI module")
    main=declarations[root]
    main_body=statements(main.body)
    require(not plain_parameters(main) and len(main_body)>=2,"main must take no parameters")
    options,blueprint=_parser_binding(main_body[0])
    require(blueprint in declarations and blueprint!=root and options!=owner,
            "parser blueprint missing or ambiguous")
    schema=parse_argparse_schema(declarations[blueprint])
    return owner,initial,owner_kind,declarations,root,options,blueprint,schema


def _function_scope(fn,owner,declared,blueprint):
    """Reject aliases and ambiguous lexical ownership before lowering."""
    names=set(plain_parameters(fn))
    declarations={}
    loops=[]
    for node in ast.walk(fn):
        if type(node) is ast.Assign:
            require(node.type_comment is None and len(node.targets)==1,"unsupported assignment")
            target=node.targets[0]
            if type(target) is ast.Subscript:
                require(type(target.value) is ast.Name and target.value.id==owner,
                        "only module-owner indexed replacement admitted")
            else:
                for name in _names(target):
                    names.add(name);declarations.setdefault(name,[]).append(node)
        elif type(node) is ast.For:
            require(not node.orelse and node.type_comment is None,"loop else/type comment unsupported")
            targets=set(_names(node.target));names.update(targets);loops.append((node,targets))
        elif type(node) is ast.comprehension:
            targets=set(_names(node.target))
            require(owner not in targets and all(_safe_local(n) for n in targets),
                    "comprehension shadows owner or reserved binding")
        elif type(node) is ast.Name and type(node.ctx) is ast.Store:
            require(_safe_local(node.id) and node.id!=owner,"mutable owner or reserved name rebound")
    require(all(_safe_local(n) for n in names) and owner not in names and blueprint not in names
            and not names.intersection(declared),"local shadows owner, parser or declared helper")
    top=statements(fn.body)
    for name,assignments in declarations.items():
        if any(type(node.value) is ast.Dict for node in assignments):
            require(len(assignments)==1 and assignments[0] in top and type(assignments[0].targets[0]) is ast.Name,
                    "literal map must be an unaliased function-local declaration")
    for loop,targets in loops:
        inside={id(node) for node in ast.walk(loop)}
        require(not targets.intersection(plain_parameters(fn)) and owner not in targets,
                "loop target shadows parameter or owner")
        for node in ast.walk(fn):
            if type(node) is ast.Name and node.id in targets:
                require(id(node) in inside,"loop target escapes or shadows another function binding")
        require(not any(type(node) is ast.Name and node.id in targets for node in ast.walk(loop.iter)),
                "loop iterable reads the loop target")
    return frozenset(names)


def _effect_graph(declarations,root,owner,blueprint):
    """Classify every reachable direct helper call; reject cycles."""
    direct={}
    edges={}
    for name,fn in declarations.items():
        reads=writes=prints=False
        calls=set()
        for node in ast.walk(fn):
            if type(node) is ast.Name and type(node.ctx) is ast.Load and node.id==owner:
                reads=True
            elif type(node) is ast.Assign:
                writes=writes or any(type(t) is ast.Subscript and type(t.value) is ast.Name
                                     and t.value.id==owner for t in node.targets)
            elif type(node) is ast.Call and type(node.func) is ast.Name:
                if node.func.id=="print": prints=True
                elif node.func.id in declarations: calls.add(node.func.id)
                elif node.func.id==blueprint:
                    require(name==root,"parser called outside main")
        direct[name]=_Effects(reads,writes,prints);edges[name]=calls
    active=set();complete={}
    def visit(name):
        require(name not in active,"recursive stateful dependency closure")
        if name in complete: return complete[name]
        active.add(name)
        effects=direct[name]
        for callee in edges[name]: effects=effects.union(visit(callee))
        active.remove(name);complete[name]=effects
        return effects
    visit(root)
    require(set(complete)==set(declarations),"function outside declared CLI dependency closure")
    return complete


class _SchemaStateLower(_StateLower):
    def __init__(self,declarations,owner,owner_kind,root,blueprint,schema):
        # Source global ownership is explicit in every IR function signature;
        # never create a hidden IR global or treat it as a mutable local alias.
        Lower.__init__(self,ast.Module(body=list(declarations.values()),type_ignores=[]))
        self.owner=owner;self.owner_kind=owner_kind;self.root=root;self.blueprint=blueprint
        self.effects=_effect_graph(declarations,root,owner,blueprint)
        self.local_sets={name:_function_scope(fn,owner,declarations.keys(),blueprint)
                         for name,fn in declarations.items()}
        fields=tuple((p.name,I32) for p in schema.positionals)+tuple((f.dest,BOOL) for f in schema.flags)
        # Empty Namespace carries an internal unit-like tuple; it has no
        # accessible source fields, and may never be printed or escape.
        self.namespace=_Namespace(fields,TupleT(tuple(t for _,t in fields) or (BOOL,)))
        self.source_parameters={}
        self.result_kinds={}
        self.in_entry=True

    def _namespace_binding(self,node,scope):
        if type(node) is ast.Name and node.id in scope.bindings:
            value,kind=scope.bindings[node.id]
            if type(kind) is _Namespace: return value,kind
        return None

    def _call_args(self,args,scope,depth):
        result=[]
        for arg in args:
            namespace=self._namespace_binding(arg,scope)
            if namespace is not None:
                result.append(namespace)
            else:
                result.append(self.expr(arg,scope,depth+1))
        return result

    def expr(self,node,scope,depth=1):
        if self._namespace_binding(node,scope) is not None:
            raise Unsupported("parser Namespace may only be read by field or passed to a declared helper")
        if type(node) is ast.Attribute:
            self.tick(depth)
            namespace=self._namespace_binding(node.value,scope)
            require(namespace is not None,"only typed declared Namespace field access is supported")
            value,kind=namespace
            for index,(name,field_type) in enumerate(kind.fields):
                if node.attr==name: return Project(value,index),field_type
            raise Unsupported("unknown Namespace field")
        if type(node) is ast.Call and type(node.func) is ast.Name and node.func.id in self.declarations:
            self.tick(depth)
            name=node.func.id
            require(name not in scope.locals and not node.keywords and name!=self.root
                    and not self.effects[name].changes,"effectful helper must be a whole assignment or statement")
            arguments=self._call_args(node.args,scope,depth)
            index,kind=self.function(name,tuple(t for _,t in arguments))
            owner,_=self.owner_value(scope)
            return Call(index,(owner,)+tuple(v for v,_ in arguments)),kind
        if type(node) is ast.BinOp and type(node.op) in (ast.Add,ast.Sub,ast.Mult):
            self.tick(depth)
            a,ta=self.expr(node.left,scope,depth+1);b,tb=self.expr(node.right,scope,depth+1)
            if type(node.op) is ast.Add and ta is ASCII and tb is ASCII:
                return Concat(a,b),ASCII
            require(ta is I32 and tb is I32,"arithmetic requires typed signed integers")
            op={ast.Add:"+",ast.Sub:"-",ast.Mult:"*"}[type(node.op)]
            return I32Binary(op,a,b),I32
        return super().expr(node,scope,depth)

    def function(self,name,types):
        require(name in self.declarations and name!=self.root and name not in self.active,
                "unknown or recursive helper")
        if name in self.indices:
            require(types==self.source_parameters[name],"unstable helper parameter types")
            return self.indices[name],self.result_kinds[name]
        names,body=self.declarations[name]
        require(len(names)==len(types),"helper arity mismatch")
        index=len(self.functions)
        self.indices[name]=index;self.functions.append(None);self.active.add(name)
        self.source_parameters[name]=types
        effects=self.effects[name]
        offset=2 if effects.changes else 1
        bindings={self.owner:(Ref(0),self.owner_kind)}
        if effects.changes: bindings[_TRACE]=(Ref(1),_TRACE_TYPE)
        for i,(parameter,kind) in enumerate(zip(names,types,strict=True)):
            bindings[parameter]=(Ref(i+offset),kind)
        scope=Scope(bindings,len(types)+offset,self.local_sets[name])
        params=(self.owner_kind,)+((_TRACE_TYPE,) if effects.changes else ())+tuple(_ir_type(t) for t in types)
        if effects.changes:
            # Effectful functions return explicit current state+ordered trace,
            # and optionally a typed value. Void has no invented Python value.
            terminal=body[-1] if body and type(body[-1]) is ast.Return else None
            flow=self.flow(body[:-1] if terminal is not None else body,scope)
            owner,_=self.owner_value(flow.scope);trace=flow.scope.bindings[_TRACE][0]
            if terminal is not None and terminal.value is not None:
                value,kind=self.expr(terminal.value,flow.scope)
                result=flow.wrap(TupleOf((owner,trace,value)))
                result_type=TupleT((self.owner_kind,_TRACE_TYPE,kind))
            else:
                kind=None
                result=flow.wrap(TupleOf((owner,trace)))
                result_type=TupleT((self.owner_kind,_TRACE_TYPE))
        else:
            result,kind=self.block(body,scope)
            result_type=kind
        self.functions[index]=Function(params,result_type,result)
        self.result_kinds[name]=kind;self.active.remove(name)
        return index,kind

    def _effect_call(self,node,flow,depth,target=None):
        require(type(node) is ast.Call and type(node.func) is ast.Name and not node.keywords,
                "unsupported effectful call form")
        name=node.func.id
        require(name in self.declarations and name!=self.root and self.effects[name].changes
                and name not in flow.scope.locals,"unknown/shadowed effectful helper")
        args=self._call_args(node.args,flow.scope,depth)
        index,kind=self.function(name,tuple(t for _,t in args))
        owner,_=self.owner_value(flow.scope);trace=flow.scope.bindings[_TRACE][0]
        if target is not None:
            require(kind is not None and _safe_local(target) and target!=self.owner,
                    "void helper result or invalid assignment")
        result_type=self.functions[index].result
        temp=flow.scope.count
        flow.append("__effect",Call(index,(owner,trace)+tuple(v for v,_ in args)),result_type)
        flow.bind_projection(self.owner,Project(Ref(temp),0),self.owner_kind)
        flow.bind_projection(_TRACE,Project(Ref(temp),1),_TRACE_TYPE)
        if target is not None: flow.bind_projection(target,Project(Ref(temp),2),kind)

    def _changes(self,node):
        return (type(node) is ast.Call and type(node.func) is ast.Name
                and node.func.id in self.effects and self.effects[node.func.id].changes)

    def assign(self,statement,flow,depth):
        if self._changes(statement.value):
            require(len(statement.targets)==1 and type(statement.targets[0]) is ast.Name,
                    "effectful result requires one local assignment")
            self._effect_call(statement.value,flow,depth,statement.targets[0].id)
            return
        return super().assign(statement,flow,depth)

    def flow(self,body,scope,depth=1):
        self.tick(depth)
        flow=_Flow(scope)
        for stmt in body:
            self.tick(depth)
            match stmt:
                case ast.Assign(targets=[_],type_comment=None):
                    self.assign(stmt,flow,depth+1)
                case ast.If():
                    self.join(stmt,flow,depth+1)
                case ast.For(orelse=[],type_comment=None):
                    self.fold(stmt,flow,depth+1)
                case ast.Expr(value=value) if self._changes(value):
                    self._effect_call(value,flow,depth+1)
                case ast.Expr():
                    line=self.print_line(stmt,flow.scope,depth+1)
                    flow.append(_TRACE,VecAppend(flow.scope.bindings[_TRACE][0],line),_TRACE_TYPE)
                case _:
                    raise Unsupported("unsupported effectful helper statement")
        return flow

    def entry(self,initial,options,internal_domains):
        names,body=self.declarations[self.root]
        require(not names and len(body)>=2,"main requires parser and terminal exit")
        status_node=_terminal_status(body[-1])
        index=len(self.functions)
        self.indices[self.root]=index;self.functions.append(None);self.active.add(self.root)
        scope=Scope({},len(internal_domains),self.local_sets[self.root])
        scope=scope.append(self.owner,self.owner_kind).append(_TRACE,_TRACE_TYPE)
        # Namespace flags are actual typed booleans, even though transport
        # uses canonical integers 0/1 to keep a simple internal ABI.
        values=tuple(Ref(i) if kind is I32 else Nonzero(Ref(i))
                     for i,(_,kind) in enumerate(self.namespace.fields))
        namespace=TupleOf(values or (Lit(False),))
        scope=scope.append(options,self.namespace)
        flow=self.flow(body[1:-1],scope)
        status,kind=self.expr(status_node,flow.scope)
        require(kind is I32,"sys.exit status must be integer")
        trace=flow.scope.bindings[_TRACE][0]
        result=Let(initial,Let(Rows(ASCII,()),Let(namespace,flow.wrap(TupleOf((trace,status))))))
        self.functions[index]=Function((I32,)*len(internal_domains),TupleT((_TRACE_TYPE,I32)),result)
        self.active.remove(self.root)
        require(len(self.functions)==len(self.declarations),"function outside declared CLI dependency closure")
        return Program(tuple(self.functions),index)


def lower_verified_schema_module(owner,initial,owner_kind,declarations,root,options,blueprint,schema,positional_domains):
    """Lower declared reachable ASTs after a source inventory gate.

    This internal semantic step never claims that omitted module declarations
    are inert or unreachable. Its caller owns exact whole-source/projection
    provenance, initialization policy and admission of the original snapshot.
    The existing state/type/effect checker independently checks every selected
    function and its complete direct dependency closure.
    """
    internal=schema_domains(schema,positional_domains)
    require(root in declarations and blueprint in declarations and root!=blueprint,
            "incomplete selected CLI declarations")
    require(type(owner_kind) is VectorT and _immutable(owner_kind.item),"owner rows must be immutable")
    functions={name:fn for name,fn in declarations.items() if name!=blueprint}
    lower=_SchemaStateLower(functions,owner,owner_kind,root,blueprint,schema)
    program=lower.entry(initial,options,internal)
    check_schema_cli(program,internal)
    return program


def parse_python_schema_state(source,positional_domains):
    owner,initial,kind,declarations,root,options,blueprint,schema=_module(source)
    program=lower_verified_schema_module(owner,initial,kind,declarations,root,options,blueprint,schema,positional_domains)
    return program,schema
