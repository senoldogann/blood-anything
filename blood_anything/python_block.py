"""Map Python AST symbols and ordinary control flow to checked structured IR."""

from __future__ import annotations

import ast
from io import BytesIO
import tokenize

from .block_ir import (
    Arg, Assign, Binary, Block, Call, Compare, Domain, Exit, Expr, ForRange, Function, If,
    IntLiteral, MAX_DEPTH, MAX_LOCALS, Print, Program, Ref, Return, Statement,
    Unary, UnsupportedSource, While, check_program,
)

MAX_SOURCE_CHARS = 4096
_RESERVED = {"sys", "int", "print", "range"}
_BINARY = {ast.Add:"+",ast.Sub:"-",ast.Mult:"*",ast.FloorDiv:"//",ast.Mod:"%"}
_COMPARE = {ast.Eq:"==",ast.NotEq:"!=",ast.Lt:"<",ast.LtE:"<=",ast.Gt:">",ast.GtE:">="}


def _unsupported(node: ast.AST, reason: str) -> UnsupportedSource:
    return UnsupportedSource(f"line {getattr(node,'lineno',0)}: {reason}")


def _safe_name(name: str) -> bool:
    return name.isascii() and name.isidentifier() and not name.startswith('__') and name not in _RESERVED


def _name(node: ast.AST) -> str:
    if type(node) is not ast.Name or not _safe_name(node.id):
        raise _unsupported(node,"expected a safe ordinary local name")
    return node.id


def _targets(node: ast.AST) -> tuple[str,...]:
    if type(node) is ast.Name:
        return (_name(node),)
    if type(node) is ast.Tuple and node.elts:
        names=tuple(_name(part) for part in node.elts)
        if len(set(names))==len(names): return names
    raise _unsupported(node,"assignment targets must be distinct local names")


class _Scope:
    def __init__(self,parameters: tuple[str,...],functions: dict[str,int]):
        self.locals: dict[str,int]={}
        self.functions=functions
        for parameter in parameters:
            self.declare(parameter)
        if len(self.locals)!=len(parameters):
            raise UnsupportedSource("duplicate function parameter")

    def declare(self,name: str) -> None:
        if not _safe_name(name) or name in self.functions:
            raise UnsupportedSource("local shadows builtin or function")
        if name not in self.locals:
            if len(self.locals)>=MAX_LOCALS:
                raise UnsupportedSource("too many local bindings")
            self.locals[name]=len(self.locals)

    def collect(self,body:list[ast.stmt],depth:int=1)->None:
        """Python locals are lexical to their whole function, not one branch."""
        if depth>MAX_DEPTH:
            raise UnsupportedSource("source block nesting exceeds limit")
        for statement in body:
            match statement:
                case ast.Assign(targets=[target],type_comment=None):
                    for name in _targets(target): self.declare(name)
                case ast.AugAssign(target=target): self.declare(_name(target))
                case ast.If(body=a,orelse=b):
                    self.collect(a,depth+1); self.collect(b,depth+1)
                case ast.While(body=a,orelse=[]): self.collect(a,depth+1)
                case ast.For(target=target,body=a,orelse=[],type_comment=None):
                    self.declare(_name(target)); self.collect(a,depth+1)
                case ast.Expr() | ast.Return(): pass
                case _: raise _unsupported(statement,"unsupported statement")

    def expression(self,node:ast.expr,depth:int=1)->Expr:
        if depth>MAX_DEPTH:
            raise _unsupported(node,"expression nesting exceeds limit")
        match node:
            case ast.Constant(value=value) if type(value) is int: return IntLiteral(value)
            case ast.Name(id=name) if name in self.locals: return Ref(self.locals[name])
            case ast.UnaryOp(op=op,operand=operand) if type(op) in (ast.UAdd,ast.USub):
                return Unary('+' if type(op) is ast.UAdd else '-',self.expression(operand,depth+1))
            case ast.BinOp(op=op,left=left,right=right) if type(op) in _BINARY:
                return Binary(_BINARY[type(op)],self.expression(left,depth+1),self.expression(right,depth+1))
            case ast.Compare(left=left,ops=[op],comparators=[right]) if type(op) in _COMPARE:
                return Compare(_COMPARE[type(op)],self.expression(left,depth+1),self.expression(right,depth+1))
            case ast.Call(func=ast.Name(id='int'),args=[ast.Subscript(
                value=ast.Attribute(value=ast.Name(id='sys'),attr='argv'),
                slice=ast.Constant(value=index),
            )],keywords=[]) if type(index) is int and index>0:
                return Arg(index-1)
            case ast.Call(func=ast.Name(id=name),args=args,keywords=[]) if name in self.functions:
                return Call(self.functions[name],tuple(self.expression(arg,depth+1) for arg in args))
        raise _unsupported(node,"unsupported expression or unknown binding")

    def block(self,body:list[ast.stmt],depth:int=1)->Block:
        if depth>MAX_DEPTH:
            raise UnsupportedSource("source block nesting exceeds limit")
        result=[]
        for statement in body:
            result.append(self.statement(statement,depth))
        return tuple(result)

    def statement(self,node:ast.stmt,depth:int)->Statement:
        match node:
            case ast.Assign(targets=[target],value=value,type_comment=None):
                slots=tuple(self.locals[name] for name in _targets(target))
                if type(target) is ast.Tuple:
                    if type(value) is not ast.Tuple or len(value.elts)!=len(slots):
                        raise _unsupported(node,"parallel assignment requires equal literal tuple arity")
                    values=tuple(self.expression(part) for part in value.elts)
                else:
                    values=(self.expression(value),)
                return Assign(slots,values)
            case ast.AugAssign(target=ast.Name(id=name),op=op,value=value) if type(op) in _BINARY:
                slot=self.locals[name]
                return Assign((slot,),(Binary(_BINARY[type(op)],Ref(slot),self.expression(value)),))
            case ast.If(test=test,body=a,orelse=b):
                return If(self.expression(test),self.block(a,depth+1),self.block(b,depth+1))
            case ast.While(test=test,body=body,orelse=[]):
                return While(self.expression(test),self.block(body,depth+1))
            case ast.For(target=ast.Name(id=name),iter=ast.Call(func=ast.Name(id="range"),
                      args=[ast.Constant(value=count)],keywords=[]),body=body,orelse=[],type_comment=None) if type(count) is int:
                return ForRange(self.locals[name],count,self.block(body,depth+1))
            case ast.Return(value=value) if value is not None:
                return Return(self.expression(value))
            case ast.Expr(value=ast.Call(func=ast.Name(id='print'),args=[value],keywords=[])):
                return Print(self.expression(value))
            case ast.Expr(value=ast.Call(func=ast.Attribute(value=ast.Name(id='sys'),attr='exit'),args=[value],keywords=[])):
                return Exit(self.expression(value))
        raise _unsupported(node,"unsupported statement or call")


def _parameters(fn:ast.FunctionDef)->tuple[str,...]:
    args=fn.args
    if (fn.decorator_list or fn.returns is not None or fn.type_comment is not None or fn.type_params
            or args.posonlyargs or args.vararg is not None or args.kwonlyargs or args.kw_defaults
            or args.kwarg is not None or args.defaults
            or any(arg.annotation is not None or arg.type_comment is not None for arg in args.args)):
        raise _unsupported(fn,"only plain positional unannotated function definitions are supported")
    return tuple(arg.arg for arg in args.args)


def parse_python_block(source:str,domain:Domain)->Program:
    """Map ordinary local/control-flow AST nodes; no project recognizer or execution."""
    if type(source) is not str or len(source)>MAX_SOURCE_CHARS or not source.isascii():
        raise UnsupportedSource("source outside bounded size")
    # ast.parse(str) ignores coding declarations; a caller need not have
    # arrived through the CLI's byte-snapshot validation. Reject alternate
    # codecs before constructing IR for bytes that CPython reads differently.
    # CPython detects the first two *physical* lines after universal
    # newline translation. BytesIO.readline alone splits only on LF.
    cookie_lines = source.replace("\r\n", "\n").replace("\r", "\n").encode("ascii")
    try:
        encoding, _ = tokenize.detect_encoding(BytesIO(cookie_lines).readline)
    except (SyntaxError, UnicodeError, LookupError) as error:
        raise UnsupportedSource("source must use UTF-8") from error
    if encoding != "utf-8":
        raise UnsupportedSource("source must use UTF-8")
    try:
        module=ast.parse(source,feature_version=(3,12),type_comments=True)
    except (SyntaxError,UnicodeEncodeError,RecursionError) as error:
        raise UnsupportedSource("invalid or excessively nested Python source") from error
    if len(module.body)<2 or module.type_ignores:
        raise UnsupportedSource("expected import sys, pure functions, and explicit main guard")
    match module.body[0]:
        case ast.Import(names=[ast.alias(name='sys',asname=None)]): pass
        case _: raise UnsupportedSource("expected only ordinary import sys")
    declarations=module.body[1:-1]
    functions:dict[str,int]={}
    for node in declarations:
        if type(node) is not ast.FunctionDef or not _safe_name(node.name) or node.name in functions:
            raise _unsupported(node,"expected distinct plain pure functions before entry")
        functions[node.name]=len(functions)
    fn_plans=[]
    for node in declarations:
        parameters=_parameters(node); scope=_Scope(parameters,functions)
        scope.collect(node.body)
        fn_plans.append(Function(len(parameters),len(scope.locals),scope.block(node.body)))
    entry=module.body[-1]
    match entry:
        case ast.If(test=ast.Compare(left=ast.Name(id="__name__"),ops=[ast.Eq()],
                                    comparators=[ast.Constant(value="__main__")]),orelse=[]):
            pass
        case _: raise _unsupported(entry,"expected an explicit __main__ guard")
    scope=_Scope((),functions); scope.collect(entry.body)
    program=Program(domain,tuple(fn_plans),len(scope.locals),scope.block(entry.body))
    check_program(program)
    return program
