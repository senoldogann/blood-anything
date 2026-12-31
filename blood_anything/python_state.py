"""Strict owned-local-state Python CLI lowering to immutable values and trace."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from io import BytesIO
import tokenize

from .data_ir import (
    ASCII, BOOL, I32, Call, Cond, Concat, Decimal, Fold, Function, Let, Lit,
    Lookup, Program, Project, Ref, Rows, TupleOf, TupleT, VecAppend,
    VecIndex, VecReplace, VectorT, check_state_cli, MAX_DEPTH, MAX_VECTOR,
)
from .python_data import (
    Lower, Scope, Unsupported, literal, plain_parameters, require, statements,
    valid_name, MAX_LOCALS, MAX_SOURCE_CHARS,
)

_TRACE="__owned_trace"
_TRACE_TYPE=VectorT(ASCII)
_RESERVED={"sys","print"}


def _local_name(name):
    return valid_name(name) and name not in _RESERVED


def _names(target):
    if type(target) is ast.Name:
        require(_local_name(target.id),"unsupported local binding")
        return (target.id,)
    if type(target) is ast.Tuple and target.elts and all(type(item) is ast.Name for item in target.elts):
        names=tuple(item.id for item in target.elts)
        require(all(_local_name(n) for n in names) and len(set(names))==len(names),
                "invalid tuple assignment/loop bindings")
        return names
    raise Unsupported("unsupported assignment or loop target")


def _immutable(kind):
    return kind in (I32,BOOL,ASCII) or (type(kind) is TupleT and all(_immutable(field) for field in kind.fields))


@dataclass(frozen=True)
class _LiteralMap:
    entries: tuple
    item_type: object


def _map(node):
    require(type(node) is ast.Dict and 1<=len(node.keys)<=MAX_VECTOR,"invalid literal map")
    entries=[]
    kind=None
    seen=set()
    for key,value in zip(node.keys,node.values,strict=True):
        require(type(key) is ast.Constant and type(key.value) is str,"literal ASCII map keys required")
        typed_key,key_kind=literal(key)
        require(key_kind is ASCII and key.value not in seen,"duplicate or invalid map key")
        seen.add(key.value)
        expression,value_kind=literal(value)
        require(_immutable(value_kind) and (kind is None or value_kind==kind),"unstable or mutable literal map value")
        kind=value_kind
        entries.append((typed_key.value,expression))
    return _LiteralMap(tuple(entries),kind)


def _entry_shape(fn):
    """Inventory entry owners and lexically local names before any lowering."""
    names=set(plain_parameters(fn))
    require(all(_local_name(n) for n in names),"reserved entry parameter")
    owner_names=set()
    declarations={}
    loops=[]
    for node in ast.walk(fn):
        if type(node) is ast.Assign:
            require(len(node.targets)==1 and node.type_comment is None,"unsupported entry assignment")
            target=node.targets[0]
            if type(target) is ast.Subscript:
                require(type(target.value) is ast.Name and _local_name(target.value.id),
                        "only direct named owner may be replaced")
                owner_names.add(target.value.id)
            else:
                for name in _names(target):
                    names.add(name)
                    declarations.setdefault(name,[]).append(node)
        elif type(node) is ast.For:
            require(not node.orelse and node.type_comment is None,"loop else/type comment unsupported")
            targets=set(_names(node.target));names.update(targets);loops.append((node,targets))
        elif type(node) is ast.comprehension:
            _names(node.target)
    require(len(owner_names)<=1 and len(names)<=MAX_LOCALS,"multiple owners or excessive lexical bindings")
    owner=next(iter(owner_names),None)
    top=statements(fn.body)
    if owner is not None:
        assignments=declarations.get(owner,[])
        require(len(assignments)==1 and assignments[0] in top and type(assignments[0].targets[0]) is ast.Name
                and type(assignments[0].value) is ast.List and owner not in plain_parameters(fn),
                "owner must be allocated once as fresh entry-local literal vector")
        require(all(owner not in _names(node.target) for node in ast.walk(fn) if type(node) is ast.comprehension),
                "owner cannot be rebound in comprehension")
    # Python iteration targets remain bound after the loop. The first fold
    # grammar deliberately admits only fresh, nonescaping targets, so zero
    # iteration and previous-value behavior cannot be silently changed.
    for loop,targets in loops:
        inside={id(node) for node in ast.walk(loop)}
        require(not targets.intersection(plain_parameters(fn)) and owner not in targets,
                "loop target shadows entry parameter or vector owner")
        for node in ast.walk(fn):
            if type(node) is ast.Name and node.id in targets:
                require(id(node) in inside,"loop target escapes or shadows another entry binding")
        require(not any(type(node) is ast.Name and node.id in targets for node in ast.walk(loop.iter)),
                "loop iterable reads the loop target")
    # Literal maps are local immutable syntax and may not be reassigned.
    for name,assignments in declarations.items():
        if any(type(node.value) is ast.Dict for node in assignments):
            require(len(assignments)==1 and assignments[0] in top and type(assignments[0].targets[0]) is ast.Name,
                    "literal map must be an unaliased entry-local declaration")
    return owner,frozenset(names)


def _wrap(steps,expr):
    for value in reversed(steps):
        expr=Let(value,expr)
    return expr


class _Flow:
    def __init__(self,scope):
        self.scope=scope
        self.steps=[]

    def append(self,name,value,kind):
        self.steps.append(value)
        self.scope=self.scope.append(name,kind)

    def bind_projection(self,name,value,kind):
        # The underlying tuple is an immutable SSA temporary. The projection
        # consumes no new runtime slot and never aliases a mutable row owner.
        self.scope=Scope({**self.scope.bindings,name:(value,kind)},self.scope.count,self.scope.locals)

    def wrap(self,value):
        return _wrap(self.steps,value)


class _StateLower(Lower):
    def __init__(self,module,root,entry):
        super().__init__(module)
        self.root=root
        self.owner,self.entry_locals=_entry_shape(entry)
        self.in_entry=False

    def function(self,name,types):
        previous=self.in_entry
        self.in_entry=False
        try:
            return super().function(name,types)
        finally:
            self.in_entry=previous

    def owner_value(self,scope):
        require(self.owner is not None and self.owner in scope.bindings,"unassigned vector owner")
        value,kind=scope.bindings[self.owner]
        require(type(kind) is VectorT and _immutable(kind.item),"owner rows must be immutable")
        return value,kind

    def iterable(self,node,scope,depth):
        if self.in_entry and type(node) is ast.Name and node.id==self.owner:
            # Eager, pure iteration cannot expose the owner reference. A
            # statement-level for body only appends trace; no vector writes.
            return self.owner_value(scope)
        return super().iterable(node,scope,depth)

    def expr(self,node,scope,depth=1):
        if type(node) is ast.Name:
            require(not (self.in_entry and node.id==self.owner),"mutable owner may not escape as an alias")
            require(node.id not in scope.bindings or type(scope.bindings[node.id][0]) is not _LiteralMap,
                    "literal map may only be used by checked lookup")
        if type(node) is ast.Subscript and not isinstance(node.slice,ast.Slice):
            self.tick(depth)
            direct_owner=self.in_entry and type(node.value) is ast.Name and node.value.id==self.owner
            if type(node.value) is ast.Name and node.value.id in scope.bindings:
                binding=scope.bindings[node.value.id][0]
                if type(binding) is _LiteralMap:
                    key,key_type=self.expr(node.slice,scope,depth+1)
                    require(key_type is ASCII,"literal map lookup requires ASCII key")
                    return Lookup(binding.entries,key),binding.item_type
            base,kind=self.owner_value(scope) if direct_owner else self.expr(node.value,scope,depth+1)
            if type(kind) is VectorT:
                index,index_type=self.expr(node.slice,scope,depth+1)
                require(index_type is I32,"vector index requires integer")
                return VecIndex(base,index),kind.item
            require(type(kind) is TupleT and type(node.slice) is ast.Constant
                    and type(node.slice.value) is int and 0<=node.slice.value<len(kind.fields),
                    "unsupported tuple projection")
            return Project(base,node.slice.value),kind.fields[node.slice.value]
        if type(node) is ast.BinOp and type(node.op) is ast.Add:
            self.tick(depth)
            a,ta=self.expr(node.left,scope,depth+1);b,tb=self.expr(node.right,scope,depth+1)
            require(ta is ASCII and tb is ASCII,"only printable ASCII concatenation is supported")
            return Concat(a,b),ASCII
        if type(node) is ast.BinOp and type(node.op) is ast.Mod:
            self.tick(depth)
            require(type(node.left) is ast.Constant and type(node.left.value) is str
                    and node.left.value.count("%s")==1 and "%" not in node.left.value.replace("%s",""),
                    "only one literal %s substitution is supported")
            prefix,suffix=node.left.value.split("%s")
            before,kind=literal(ast.Constant(prefix));after,other=literal(ast.Constant(suffix))
            value,actual=self.expr(node.right,scope,depth+1)
            require(kind is ASCII and other is ASCII and actual is ASCII,"print format requires ASCII")
            return Concat(Concat(before,value),after),ASCII
        return super().expr(node,scope,depth)

    def print_line(self,statement,scope,depth):
        match statement:
            case ast.Expr(value=ast.Call(func=ast.Name(id="print"),args=[],keywords=[])):
                return Lit("")
            case ast.Expr(value=ast.Call(func=ast.Name(id="print"),args=[arg],keywords=[])):
                value,kind=self.expr(arg,scope,depth+1)
                require(kind in (ASCII,I32),"print requires one printable ASCII string or integer")
                return Decimal(value) if kind is I32 else value
        raise Unsupported("only ordinary bounded print lines are supported")

    def assign(self,statement,flow,depth):
        target=statement.targets[0]
        if type(target) is ast.Name and type(statement.value) is ast.Dict:
            mapping=_map(statement.value)
            flow.bind_projection(target.id,mapping,None)
            return
        value,kind=self.expr(statement.value,flow.scope,depth+1)
        if type(target) is ast.Name:
            name=target.id
            if name==self.owner:
                require(name not in flow.scope.bindings and type(kind) is VectorT and _immutable(kind.item),
                        "owned vector must have immutable rows and a single allocation")
            flow.append(name,value,kind)
        elif type(target) is ast.Tuple:
            names=_names(target)
            require(type(kind) is TupleT and len(names)==len(kind.fields) and self.owner not in names,
                    "tuple unpack requires corresponding immutable fields")
            temp=flow.scope.count
            flow.append("__unpack",value,kind)
            for i,(name,field) in enumerate(zip(names,kind.fields,strict=True)):
                flow.bind_projection(name,Project(Ref(temp),i),field)
        else:
            require(type(target) is ast.Subscript and type(target.value) is ast.Name
                    and target.value.id==self.owner,"only owned vector row replacement is admitted")
            # Python evaluates the entire RHS before target/index evaluation.
            temp=flow.scope.count
            flow.append("__replacement",value,kind)
            owner,owner_kind=self.owner_value(flow.scope)
            index,index_type=self.expr(target.slice,flow.scope,depth+1)
            require(index_type is I32 and kind==owner_kind.item,"invalid owner replacement type")
            flow.append(self.owner,VecReplace(owner,index,Ref(temp)),owner_kind)

    def join(self,statement,flow,depth):
        condition=self.truth(self.expr(statement.test,flow.scope,depth+1))
        yes=self.flow(statement.body,flow.scope,depth+1)
        no=self.flow(statement.orelse,flow.scope,depth+1)
        common=yes.scope.bindings.keys() & no.scope.bindings.keys()
        changed=[]
        # Preserve only definitely available lexical names. Hidden temporary
        # names cannot be loaded by source: merge the explicit trace and real
        # source bindings, never implementation-only temporaries.
        available=sorted(n for n in common if n==_TRACE or not n.startswith("__"))
        for name in available:
            a,ta=yes.scope.bindings[name]
            b,tb=no.scope.bindings[name]
            require(ta==tb,"unstable local type across conditional")
            if name==_TRACE or (a,ta)!=flow.scope.bindings.get(name) or (b,tb)!=flow.scope.bindings.get(name):
                require(ta is not None,"literal map cannot change across conditional")
                changed.append((name,a,b,ta))
        require(1<=len(changed)<=8,"conditional join exceeds tuple width")
        tuple_type=TupleT(tuple(t for _,_,_,t in changed))
        a=yes.wrap(TupleOf(tuple(v for _,v,_,_ in changed)))
        b=no.wrap(TupleOf(tuple(v for _,_,v,_ in changed)))
        slot=flow.scope.count
        flow.append("__join",Cond(condition,a,b),tuple_type)
        for i,(name,_,_,kind) in enumerate(changed):
            flow.bind_projection(name,Project(Ref(slot),i),kind)

    def fold(self,statement,flow,depth):
        iterable,kind=self.iterable(statement.iter,flow.scope,depth+1)
        trace=flow.scope.bindings[_TRACE][0]
        accumulator=flow.scope.count
        scope=flow.scope.append(_TRACE,_TRACE_TYPE).comprehend(statement.target,kind.item)
        result=Ref(accumulator)
        # No assignments, calls with effects, mutation, return or break in the
        # first finite print fold. The loop target is proven fresh/nonescaping.
        for item in statement.body:
            value=self.print_line(item,scope,depth+1)
            result=VecAppend(result,value)
        flow.append(_TRACE,Fold(iterable,trace,result),_TRACE_TYPE)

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
                case ast.Expr():
                    line=self.print_line(stmt,flow.scope,depth+1)
                    flow.append(_TRACE,VecAppend(flow.scope.bindings[_TRACE][0],line),_TRACE_TYPE)
                case _:
                    raise Unsupported("entry effects must end in one ordinary integer return")
        return flow

    def entry(self,domains):
        names,body=self.declarations[self.root]
        require(len(names)==len(domains) and bool(body) and type(body[-1]) is ast.Return
                and body[-1].value is not None,"entry requires explicit final integer return")
        params=(I32,)*len(names)
        index=len(self.functions)
        self.indices[self.root]=index
        self.functions.append(None);self.active.add(self.root)
        scope=Scope({name:(Ref(i),I32) for i,name in enumerate(names)},len(names),self.entry_locals)
        initial=Rows(ASCII,())
        scope=scope.append(_TRACE,_TRACE_TYPE)
        self.in_entry=True
        flow=self.flow(body[:-1],scope)
        status,kind=self.expr(body[-1].value,flow.scope)
        require(kind is I32,"entry return must be an integer status")
        trace=flow.scope.bindings[_TRACE][0]
        result=Let(initial,flow.wrap(TupleOf((trace,status))))
        self.functions[index]=Function(params,TupleT((_TRACE_TYPE,I32)),result)
        self.active.remove(self.root);self.in_entry=False
        require(len(self.functions)==len(self.declarations),"function outside entry dependency closure")
        return Program(tuple(self.functions),index)


def _guard(node,arity):
    match node:
        case ast.If(test=ast.Compare(left=ast.Name(id="__name__"),ops=[ast.Eq()],
                     comparators=[ast.Constant(value="__main__")]),orelse=[],
                    body=[ast.Expr(value=ast.Call(func=ast.Attribute(value=ast.Name(id="sys"),attr="exit"),
                    args=[ast.Call(func=ast.Name(id=root),args=args,keywords=[])],keywords=[]))]):
            require(_local_name(root) and len(args)==arity,"entry guard arity/binding mismatch")
            for position,arg in enumerate(args,1):
                match arg:
                    case ast.Call(func=ast.Name(id="int"),keywords=[],args=[ast.Subscript(
                         value=ast.Attribute(value=ast.Name(id="sys"),attr="argv"),
                         slice=ast.Constant(value=index))]) if type(index) is int and index==position:
                        pass
                    case _: raise Unsupported("entry guard requires ordered declared int(sys.argv[k])")
            return root
    raise Unsupported("expected exact sys.exit(entry(...)) main guard")


def parse_python_state(source,domains):
    require(type(source) is str and source.isascii() and len(source)<=MAX_SOURCE_CHARS,
            "source outside bounded ASCII size")
    require(type(domains) is tuple and len(domains)<=4,"invalid declared CLI domain")
    cookie_lines=source.replace("\r\n","\n").replace("\r","\n").encode("ascii")
    try:
        encoding,_=tokenize.detect_encoding(BytesIO(cookie_lines).readline)
        require(encoding=="utf-8","source must use UTF-8")
        module=ast.parse(source,feature_version=(3,12),type_comments=True)
    except (SyntaxError,UnicodeError,LookupError,RecursionError) as error:
        raise Unsupported("invalid or excessively nested Python source") from error
    body=statements(module.body)
    require(not module.type_ignores and len(body)>=3,"expected sys import, functions and main guard")
    match body[0]:
        case ast.Import(names=[ast.alias(name="sys",asname=None)]): pass
        case _: raise Unsupported("only ordinary import sys is supported")
    declarations=body[1:-1]
    require(all(type(fn) is ast.FunctionDef and _local_name(fn.name) for fn in declarations),
            "CLI module supports only plain functions after import")
    root=_guard(body[-1],len(domains))
    matches=[fn for fn in declarations if fn.name==root]
    require(len(matches)==1,"entry must name one declared function")
    # Prevent any source name from shadowing the exact print/sys effect
    # transport, including names bound only on a dead helper/entry branch.
    for fn in declarations:
        require(all(_local_name(name) for name in plain_parameters(fn)),"reserved function parameter")
        for node in ast.walk(fn):
            if type(node) is ast.Name and type(node.ctx) is ast.Store:
                require(_local_name(node.id),"reserved source binding")
    lower=_StateLower(ast.Module(body=declarations,type_ignores=[]),root,matches[0])
    program=lower.entry(domains)
    check_state_cli(program,domains)
    return program
