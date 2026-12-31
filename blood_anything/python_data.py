"""Strict whole-module Python lowering for named pure bounded value functions."""

from __future__ import annotations

import ast
from io import BytesIO
import tokenize
from dataclasses import dataclass

from .data_ir import (
    ASCII, BOOL, I32, Bits, Call, Chars, Cond, Digit, Function, IsEmpty, Let,
    Lit, Map, MaxInt, Nonzero, Program, Project, Ref, Reverse, Rows, Select,
    TupleOf, TupleT, Unsupported, VectorT, Zip, check, literal_type, MAX_DEPTH,
    MAX_NODES, MAX_VECTOR,
)

MAX_SOURCE_CHARS=4096
MAX_FUNCTIONS=16
MAX_LOCALS=32
_BUILTINS={"int","format","zip","max"}

def require(condition,message):
    if not condition: raise Unsupported(message)

def valid_name(name):
    return name.isascii() and name.isidentifier() and not name.startswith("__") and name not in _BUILTINS

def ordinary_docstring(statement):
    return type(statement) is ast.Expr and type(statement.value) is ast.Constant and type(statement.value.value) is str

def statements(body):
    return body[1:] if body and ordinary_docstring(body[0]) else body

def signed_literal(node):
    if type(node) is ast.Constant:
        value=node.value
    elif (type(node) is ast.UnaryOp and type(node.op) in (ast.UAdd,ast.USub)
          and type(node.operand) is ast.Constant and type(node.operand.value) is int):
        value=node.operand.value if type(node.op) is ast.UAdd else -node.operand.value
    else:
        raise Unsupported("expected a signed integer, boolean or printable-ASCII literal")
    return Lit(value),literal_type(value)

def literal(node,depth=1):
    require(depth<=MAX_DEPTH,"literal nesting exceeds bound")
    if type(node) is ast.Tuple and 1<=len(node.elts)<=8:
        pairs=tuple(literal(child,depth+1) for child in node.elts)
        return TupleOf(tuple(x for x,_ in pairs)),TupleT(tuple(t for _,t in pairs))
    if type(node) is ast.List and 1<=len(node.elts)<=MAX_VECTOR:
        pairs=tuple(literal(child,depth+1) for child in node.elts)
        kind=pairs[0][1]
        require(all(t==kind for _,t in pairs),"heterogeneous vector literal")
        return Rows(kind,tuple(x for x,_ in pairs)),VectorT(kind)
    return signed_literal(node)

def plain_parameters(node):
    args=node.args
    require(not node.decorator_list and node.returns is None and not node.type_params and node.type_comment is None
            and not args.posonlyargs and args.vararg is None and not args.kwonlyargs and not args.kw_defaults
            and args.kwarg is None and not args.defaults and len(args.args)<=8
            and all(a.annotation is None and a.type_comment is None and valid_name(a.arg) for a in args.args),
            "unsupported function signature")
    names=tuple(a.arg for a in args.args)
    require(len(names)==len(set(names)),"duplicate parameters")
    return names

def locals_in(body,known,depth=1):
    require(depth<=MAX_DEPTH,"statement nesting exceeds bound")
    for stmt in body:
        match stmt:
            case ast.Assign(targets=[ast.Name(id=name)],type_comment=None):
                require(valid_name(name),"unsupported assignment binding")
                known.add(name)
                require(len(known)<=MAX_LOCALS,"too many lexical bindings")
            case ast.If(body=a,orelse=b):
                locals_in(a,known,depth+1);locals_in(b,known,depth+1)
            case ast.Return(value=value) if value is not None: pass
            case _: raise Unsupported("unsupported pure function statement/effect")

def terminal(body):
    if not body: return False
    last=body[-1]
    return type(last) is ast.Return or (type(last) is ast.If and terminal(last.body) and terminal(last.orelse))

@dataclass(frozen=True)
class Scope:
    # Each lexical binder consumes an ordinal, including reassignment. A
    # comprehension target may bind pure projections of one fresh tuple slot.
    bindings: dict
    count: int
    locals: frozenset

    def append(self,name,kind):
        require(self.count<MAX_LOCALS,"too many lexical binding slots")
        return Scope({**self.bindings,name:(Ref(self.count),kind)},self.count+1,self.locals)

    def comprehend(self,target,kind):
        require(self.count<MAX_LOCALS,"too many lexical binding slots")
        binding=Ref(self.count)
        if type(target) is ast.Name and valid_name(target.id):
            additions={target.id:(binding,kind)}
        elif type(target) is ast.Tuple and type(kind) is TupleT and len(target.elts)==len(kind.fields):
            additions={}
            for i,element in enumerate(target.elts):
                require(type(element) is ast.Name and valid_name(element.id) and element.id not in additions,
                        "unsupported comprehension tuple target")
                additions[element.id]=(Project(binding,i),kind.fields[i])
        else: raise Unsupported("unsupported comprehension target")
        return Scope({**self.bindings,**additions},self.count+1,self.locals|additions.keys())

class Lower:
    def __init__(self,module):
        self.declarations={}
        self.constants={}
        self.indices={}
        self.functions=[]
        self.active=set()
        self.nodes=0
        names=set()
        for stmt in statements(module.body):
            if type(stmt) is ast.FunctionDef:
                require(valid_name(stmt.name) and stmt.name not in names and len(self.declarations)<MAX_FUNCTIONS,
                        "invalid or duplicate function declaration")
                parameters=plain_parameters(stmt)
                self.declarations[stmt.name]=(parameters,statements(stmt.body))
                names.add(stmt.name)
            elif type(stmt) is ast.Assign and stmt.type_comment is None:
                require(bool(stmt.targets) and all(type(t) is ast.Name and valid_name(t.id) for t in stmt.targets),
                        "invalid literal global binding")
                value=literal(stmt.value)
                for target in stmt.targets:
                    require(target.id not in names,"duplicate top-level binding")
                    names.add(target.id)
                    self.constants[target.id]=value
            else:
                raise Unsupported("only inert literal declarations and pure functions are supported at module scope")

    def tick(self,depth):
        self.nodes+=1
        require(depth<=MAX_DEPTH and self.nodes<=MAX_NODES,"source lowering exceeds size/depth limits")

    def function(self,name,types):
        require(name in self.declarations and name not in self.active,"unknown or recursive pure function")
        if name in self.indices:
            index=self.indices[name]
            fn=self.functions[index]
            require(types==fn.parameters,"unstable function parameter types")
            return index,fn.result
        names,body=self.declarations[name]
        require(len(names)==len(types),"function arity mismatch")
        index=len(self.functions)
        self.indices[name]=index
        self.functions.append(None)
        self.active.add(name)
        locals=set(names)
        locals_in(body,locals)
        require(not locals & self.declarations.keys(),"local shadows declared function")
        bindings={n:(Ref(i),t) for i,(n,t) in enumerate(zip(names,types,strict=True))}
        scope=Scope(bindings,len(types),frozenset(locals))
        expr,result=self.block(body,scope)
        self.functions[index]=Function(types,result,expr)
        self.active.remove(name)
        return index,result

    def block(self,body,scope,depth=1):
        self.tick(depth)
        require(bool(body),"pure function must return a value on every path")
        stmt,*rest=body
        match stmt:
            case ast.Return(value=value):
                require(not rest,"statement follows a terminal return")
                return self.expr(value,scope,depth+1)
            case ast.Assign(targets=[ast.Name(id=name)],value=value,type_comment=None):
                expression,kind=self.expr(value,scope,depth+1)
                continuation,result=self.block(rest,scope.append(name,kind),depth+1)
                return Let(expression,continuation),result
            case ast.If(test=test,body=a,orelse=b):
                condition=self.truth(self.expr(test,scope,depth+1))
                require(not rest or not (terminal(a) and terminal(b)),"statement follows terminal branches")
                yes,kind=self.block(a if terminal(a) else a+rest,scope,depth+1)
                no,other=self.block(b if terminal(b) else b+rest,scope,depth+1)
                require(kind==other,"unstable function result type")
                return Cond(condition,yes,no),kind
        raise Unsupported("unsupported pure function statement")

    @staticmethod
    def truth(pair):
        expr,kind=pair
        if kind is BOOL: return expr
        if kind is I32: return Nonzero(expr)
        if type(kind) is VectorT: return Cond(IsEmpty(expr),Lit(False),Lit(True))
        raise Unsupported("unsupported truthiness")

    def iterable(self,node,scope,depth):
        # A Python zip is lazy; only consume it immediately as an admitted
        # finite iterable. Never turn its escaped iterator identity into a list.
        if (type(node) is ast.Call and type(node.func) is ast.Name and node.func.id=="zip"
                and not node.keywords and len(node.args)==2):
            self.tick(depth)
            a,ta=self.iterable(node.args[0],scope,depth+1)
            b,tb=self.iterable(node.args[1],scope,depth+1)
            return Zip(a,b),VectorT(TupleT((ta.item,tb.item)))
        expr,kind=self.expr(node,scope,depth+1)
        if kind is ASCII: return Chars(expr),VectorT(ASCII)
        if type(kind) is VectorT: return expr,kind
        raise Unsupported("expected finite ASCII or vector iterable")

    def expr(self,node,scope,depth=1):
        self.tick(depth)
        def take(part): return self.expr(part,scope,depth+1)
        match node:
            case ast.Constant():
                return signed_literal(node)
            case ast.UnaryOp(op=ast.Not(),operand=operand):
                result,kind=take(operand)
                if type(kind) is VectorT: return IsEmpty(result),BOOL
                return Cond(self.truth((result,kind)),Lit(False),Lit(True)),BOOL
            case ast.UnaryOp():
                return signed_literal(node)
            case ast.Name(id=name):
                if name in scope.bindings: return scope.bindings[name]
                if name not in scope.locals and name in self.constants: return self.constants[name]
                raise Unsupported("unknown or unassigned lexical binding")
            case ast.Tuple(elts=fields) if 1<=len(fields)<=8:
                parts=tuple(take(field) for field in fields)
                return TupleOf(tuple(v for v,_ in parts)),TupleT(tuple(t for _,t in parts))
            case ast.List(elts=values) if 1<=len(values)<=MAX_VECTOR:
                parts=tuple(take(v) for v in values)
                kind=parts[0][1]
                require(all(t==kind for _,t in parts),"heterogeneous vector")
                return Rows(kind,tuple(v for v,_ in parts)),VectorT(kind)
            case ast.Subscript(value=value,slice=ast.Constant(value=index)) if type(index) is int:
                expression,kind=take(value)
                require(type(kind) is TupleT and 0<=index<len(kind.fields),"unsupported tuple projection")
                return Project(expression,index),kind.fields[index]
            case ast.Subscript(value=value,slice=ast.Slice(lower=None,upper=None,
                   step=ast.UnaryOp(op=ast.USub(),operand=ast.Constant(value=one)))) if type(one) is int and one==1:
                result,kind=take(value)
                require(kind is ASCII,"reverse requires ASCII string")
                return Reverse(result),ASCII
            case ast.Call(func=ast.Name(id=name),args=args,keywords=[]):
                if name=="format":
                    require(len(args)==2 and type(args[1]) is ast.Constant and args[1].value=="b",
                            "unsupported format specification")
                    expression,kind=take(args[0]);require(kind is I32,"binary format requires integer")
                    return Bits(expression),ASCII
                if name=="int":
                    require(len(args)==1,"digit conversion requires one argument")
                    expression,kind=take(args[0]);require(kind is ASCII,"digit conversion requires ASCII")
                    return Digit(expression),I32
                if name=="max":
                    require(len(args)==1,"max requires one vector")
                    expression,kind=take(args[0]);require(kind==VectorT(I32),"max requires integer vector")
                    return MaxInt(expression),I32
                require(name not in scope.locals,"call shadows function")
                parts=tuple(take(arg) for arg in args)
                index,kind=self.function(name,tuple(t for _,t in parts))
                return Call(index,tuple(v for v,_ in parts)),kind
            case ast.IfExp(test=test,body=a,orelse=b):
                condition=self.truth(take(test));yes,kind=take(a);no,other=take(b)
                require(kind==other,"unstable conditional result")
                return Cond(condition,yes,no),kind
            case ast.ListComp(elt=element,generators=[generator]) if generator.is_async==0 and len(generator.ifs)<=1:
                values,kind=self.iterable(generator.iter,scope,depth+1)
                inner=scope.comprehend(generator.target,kind.item)
                if generator.ifs:
                    predicate=self.truth(self.expr(generator.ifs[0],inner,depth+1))
                    values=Select(values,predicate)
                result,out=self.expr(element,inner,depth+1)
                return Map(values,result),VectorT(out)
        raise Unsupported("unsupported pure expression or binding")

def parse_python_data(source,function,domains):
    """Admit an entire inert declaration module for one pure function closure."""
    require(type(source) is str and len(source)<=MAX_SOURCE_CHARS and source.isascii(),
            "source outside bounded ASCII size")
    require(type(function) is str and valid_name(function),"invalid root function name")
    require(type(domains) is tuple and len(domains)<=4,"invalid declared root domain")
    # Same physical-line encoding contract used by the source byte snapshot.
    cookie_lines=source.replace("\r\n","\n").replace("\r","\n").encode("ascii")
    try:
        encoding,_=tokenize.detect_encoding(BytesIO(cookie_lines).readline)
        require(encoding=="utf-8","source must use UTF-8")
        module=ast.parse(source,feature_version=(3,12),type_comments=True)
    except (SyntaxError,UnicodeError,LookupError,RecursionError) as error:
        raise Unsupported("invalid or excessively nested Python source") from error
    require(not module.type_ignores,"type-ignore statements are unsupported")
    lower=Lower(module)
    root,_=lower.function(function,(I32,)*len(domains))
    require(len(lower.functions)==len(lower.declarations),"function outside declared root closure")
    program=Program(tuple(lower.functions),root)
    check(program,domains)
    return program
