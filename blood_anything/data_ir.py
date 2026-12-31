"""Immutable, bounded pure-value IR. No Python AST or external effects."""

from dataclasses import dataclass
from enum import Enum
import json

from .python_source import UnsupportedSource

MAX_DEPTH=24
MAX_NODES=1024
MAX_TYPE_CELLS=64
MAX_VECTOR=64
MAX_ASCII=128
MAX_VALUE_CELLS=4096
MAX_WORK=200000
MAX_OUTPUT_BYTES=4096
MAX_VISITS=50000
MIN_I32=-(2**31)
MAX_I32=2**31-1

Unsupported = UnsupportedSource

class Scalar(Enum):
    I32="i32"
    BOOL="bool"
    ASCII="ascii"

I32,BOOL,ASCII=Scalar

@dataclass(frozen=True,slots=True)
class TupleT:
    fields: tuple

@dataclass(frozen=True,slots=True)
class VectorT:
    item: object

@dataclass(frozen=True,slots=True)
class Lit:
    value: object

@dataclass(frozen=True,slots=True)
class Ref:
    index: int

@dataclass(frozen=True,slots=True)
class Let:
    value: object
    body: object

@dataclass(frozen=True,slots=True)
class Call:
    function: int
    args: tuple

@dataclass(frozen=True,slots=True)
class TupleOf:
    fields: tuple

@dataclass(frozen=True,slots=True)
class Rows:
    item: object
    values: tuple

@dataclass(frozen=True,slots=True)
class Project:
    value: object
    index: int

@dataclass(frozen=True,slots=True)
class Bits:
    value: object

@dataclass(frozen=True,slots=True)
class Reverse:
    value: object

@dataclass(frozen=True,slots=True)
class Chars:
    value: object

@dataclass(frozen=True,slots=True)
class Zip:
    left: object
    right: object

@dataclass(frozen=True,slots=True)
class Map:
    value: object
    body: object

@dataclass(frozen=True,slots=True)
class Select:
    value: object
    predicate: object

@dataclass(frozen=True,slots=True)
class Nonzero:
    value: object

@dataclass(frozen=True,slots=True)
class Digit:
    value: object

@dataclass(frozen=True,slots=True)
class IsEmpty:
    value: object

@dataclass(frozen=True,slots=True)
class MaxInt:
    value: object

@dataclass(frozen=True,slots=True)
class Cond:
    test: object
    when_true: object
    when_false: object

@dataclass(frozen=True,slots=True)
class Function:
    parameters: tuple
    result: object
    body: object

@dataclass(frozen=True,slots=True)
class Program:
    functions: tuple
    root: int

@dataclass(frozen=True,slots=True)
class Certificate:
    max_work: int
    max_result_cells: int
    max_output_bytes: int

def require(condition,message):
    if not condition:
        raise Unsupported(message)

def index(n,limit):
    return type(n) is int and 0<=n<limit

def i32(n):
    return type(n) is int and MIN_I32<=n<=MAX_I32

def check_type(kind,depth=1):
    require(depth<=MAX_DEPTH,"type nesting exceeds bound")
    match kind:
        case Scalar(): return 1
        case TupleT(fields) if type(kind) is TupleT and type(fields) is tuple and 1<=len(fields)<=8:
            count=1+sum(check_type(field,depth+1) for field in fields)
        case VectorT(item) if type(kind) is VectorT:
            count=1+check_type(item,depth+1)
        case _: raise Unsupported("invalid structural type")
    require(count<=MAX_TYPE_CELLS,"type structure exceeds bound")
    return count

def literal_type(value):
    if type(value) is bool: return BOOL
    if i32(value): return I32
    if type(value) is str and len(value)<=MAX_ASCII and all(32<=ord(c)<=126 for c in value): return ASCII
    raise Unsupported("unsupported literal")

class Shape:
    """Whole graph, every node and branch, exact lexical typing."""
    def __init__(self,program):
        self.program=program
        self.nodes=0
        self.edges=[set() for _ in program.functions]
        self.sorts={}

    def expression(self,expr,scope,owner,depth=1):
        self.nodes+=1
        require(depth<=MAX_DEPTH and self.nodes<=MAX_NODES,"IR exceeds size or depth limit")
        def take(part,expected=None,environment=scope):
            kind=self.expression(part,environment,owner,depth+1)
            require(expected is None or kind==expected,"incompatible expression type")
            return kind
        def vector(part):
            kind=take(part)
            require(type(kind) is VectorT,"expected vector")
            return kind
        match expr:
            case Lit(value) if type(expr) is Lit:
                kind=literal_type(value)
            case Ref(slot) if type(expr) is Ref and index(slot,len(scope)):
                kind=scope[slot]
            case Let(value,body) if type(expr) is Let:
                bind=take(value)
                kind=take(body,environment=scope+(bind,))
            case Call(function,args) if type(expr) is Call and index(function,len(self.program.functions)) and type(args) is tuple:
                fn=self.program.functions[function]
                require(len(args)==len(fn.parameters),"incorrect function arity")
                for arg,expected in zip(args,fn.parameters,strict=True): take(arg,expected)
                self.edges[owner].add(function)
                kind=fn.result
            case TupleOf(fields) if type(expr) is TupleOf and type(fields) is tuple and 1<=len(fields)<=8:
                kind=TupleT(tuple(take(field) for field in fields))
            case Rows(item,values) if type(expr) is Rows and type(values) is tuple and len(values)<=MAX_VECTOR:
                check_type(item)
                for value in values: take(value,item)
                kind=VectorT(item)
            case Project(value,slot) if type(expr) is Project:
                base=take(value)
                require(type(base) is TupleT and index(slot,len(base.fields)),"invalid tuple projection")
                kind=base.fields[slot]
            case Bits(value) if type(expr) is Bits:
                take(value,I32); kind=ASCII
            case Reverse(value) if type(expr) is Reverse:
                take(value,ASCII); kind=ASCII
            case Chars(value) if type(expr) is Chars:
                take(value,ASCII); kind=VectorT(ASCII)
            case Zip(left,right) if type(expr) is Zip:
                a,b=vector(left),vector(right)
                kind=VectorT(TupleT((a.item,b.item)))
            case Map(value,body) if type(expr) is Map:
                base=vector(value)
                kind=VectorT(take(body,environment=scope+(base.item,)))
            case Select(value,predicate) if type(expr) is Select:
                kind=vector(value)
                take(predicate,BOOL,scope+(kind.item,))
            case Nonzero(value) if type(expr) is Nonzero:
                take(value,I32); kind=BOOL
            case Digit(value) if type(expr) is Digit:
                take(value,ASCII); kind=I32
            case IsEmpty(value) if type(expr) is IsEmpty:
                vector(value); kind=BOOL
            case MaxInt(value) if type(expr) is MaxInt:
                take(value,VectorT(I32)); kind=I32
            case Cond(test,when_true,when_false) if type(expr) is Cond:
                take(test,BOOL)
                kind=take(when_true)
                take(when_false,kind)
            case _: raise Unsupported("unknown expression or malformed binding/type")
        check_type(kind)
        self.sorts[id(expr),scope]=kind
        return kind

    def check(self):
        for i,fn in enumerate(self.program.functions):
            require(type(fn) is Function and type(fn.parameters) is tuple and len(fn.parameters)<=8,"invalid signature")
            for parameter in fn.parameters: check_type(parameter)
            check_type(fn.result)
        for i,fn in enumerate(self.program.functions):
            require(self.expression(fn.body,fn.parameters,i)==fn.result,"unstable function return type")
        complete=set()
        active=set()
        def visit(i):
            require(i not in active,"recursive call closure")
            if i in complete: return
            active.add(i)
            for dep in self.edges[i]: visit(dep)
            active.remove(i); complete.add(i)
        visit(self.program.root)
        require(len(complete)==len(self.program.functions),"function outside declared closure")

def checked_shape(program):
    require(type(program) is Program and type(program.functions) is tuple
            and 1<=len(program.functions)<=16 and index(program.root,len(program.functions)),
            "invalid function closure")
    shape=Shape(program); shape.check(); return shape

@dataclass(frozen=True,slots=True)
class Fact:
    kind: object
    # i32 inclusive interval; bool 0..1; ASCII/vector inclusive length range.
    low: int=0
    high: int=0
    chars: frozenset=frozenset()
    fields: tuple=()
    element: object | None=None

def cells(fact):
    if fact.kind is ASCII: return 1+fact.high
    if type(fact.kind) is TupleT: return 1+sum(map(cells,fact.fields))
    if type(fact.kind) is VectorT: return 1+(fact.high*cells(fact.element) if fact.high else 0)
    return 1

def combine(a,b):
    if a is None: return b
    if b is None: return a
    require(a.kind==b.kind,"incompatible abstract facts")
    return Fact(a.kind,min(a.low,b.low),max(a.high,b.high),a.chars|b.chars,
                tuple(combine(x,y) for x,y in zip(a.fields,b.fields,strict=True)),
                combine(a.element,b.element))

def vector(kind,low,high,element):
    require(0<=low<=high<=MAX_VECTOR,"vector length exceeds proof limit")
    require(high==0 or (element is not None and element.kind==kind.item),"invalid vector element fact")
    return Fact(kind,low,high,element=element if high else None)

def init_args(program,domains):
    require(type(domains) is tuple and len(domains)<=4 and len(domains)==len(program.functions[program.root].parameters),
            "root domain arity mismatch")
    state=[]
    for kind,domain in zip(program.functions[program.root].parameters,domains,strict=True):
        require(kind is I32 and type(domain) is tuple and len(domain)==2
                and all(i32(n) for n in domain) and 0<=domain[0]<=domain[1]<=9999,
                "root requires bounded nonnegative integer domain")
        state.append(Fact(I32,*domain))
    return tuple(state)

def refine_empty(test,truth,state):
    """Recognize only pure boolean identity/negation of a proven empty guard."""
    while type(test) is Cond and type(test.when_true) is Lit and type(test.when_false) is Lit:
        yes,no=test.when_true.value,test.when_false.value
        if type(yes) is not bool or type(no) is not bool or yes==no:
            break
        truth=truth if yes else not truth
        test=test.test
    if type(test) is not IsEmpty or type(test.value) is not Ref:
        return state
    slot=test.value.index
    original=state[slot]
    refined=vector(original.kind,0 if truth else max(1,original.low),
                   0 if truth else original.high,original.element)
    return state[:slot]+(refined,)+state[slot+1:]

class Analysis:
    """Finite value facts and work/value bounds independent of source names."""
    def __init__(self,shape):
        self.shape=shape
        self.visits=0

    def expression(self,expr,state):
        self.visits+=1
        require(self.visits<=MAX_VISITS,"abstract analysis work exceeds bound")
        kind=self.shape.sorts[id(expr),tuple(f.kind for f in state)]
        def take(part,env=state): return self.expression(part,env)
        extra=0
        match expr:
            case Lit(value):
                if kind is ASCII:
                    fact=Fact(kind,len(value),len(value),frozenset(value))
                else: fact=Fact(kind,int(value),int(value))
            case Ref(slot):
                fact=state[slot]
            case Let(value,body):
                a,ca=take(value)
                fact,cb=take(body,state+(a,))
                extra=ca+cb
            case Call(function,args):
                parts=tuple(take(arg) for arg in args)
                called=self.shape.program.functions[function]
                fact,work=take(called.body,tuple(v for v,_ in parts))
                extra=work+sum(c for _,c in parts)
            case TupleOf(fields):
                parts=tuple(take(field) for field in fields)
                fact=Fact(kind,fields=tuple(v for v,_ in parts))
                extra=sum(c for _,c in parts)
            case Rows(_,values):
                elem=None
                for item in values:
                    value,work=take(item)
                    elem=combine(elem,value)
                    extra+=work
                fact=vector(kind,len(values),len(values),elem)
            case Project(value,slot):
                a,extra=take(value)
                fact=a.fields[slot]
            case Bits(value):
                a,extra=take(value)
                require(a.low>=0,"binary formatting requires nonnegative i32")
                fact=Fact(ASCII,max(1,a.low.bit_length()),max(1,a.high.bit_length()),frozenset("01"))
                extra+=fact.high
            case Reverse(value):
                fact,extra=take(value); extra+=fact.high
            case Chars(value):
                a,extra=take(value)
                fact=vector(kind,a.low,a.high,Fact(ASCII,1,1,a.chars))
                extra+=a.high
            case Zip(left,right):
                a,ca=take(left);b,cb=take(right)
                hi=min(a.high,b.high);lo=min(a.low,b.low)
                elem=Fact(kind.item,fields=(a.element,b.element)) if hi else None
                fact=vector(kind,lo,hi,elem)
                extra=ca+cb+hi
            case Map(value,body):
                base,extra=take(value)
                if base.high:
                    elem,work=take(body,state+(base.element,))
                    extra+=base.high*(1+work)
                else: elem=None
                fact=vector(kind,base.low,base.high,elem)
            case Select(value,predicate):
                base,extra=take(value)
                lo,hi=base.low,base.high
                if hi:
                    pred,work=take(predicate,state+(base.element,))
                    extra+=hi*(1+work)
                    if pred.low==0: lo=0
                    if pred.high==0: hi=0
                fact=vector(kind,lo,hi,base.element)
            case Nonzero(value):
                a,extra=take(value)
                fact=Fact(BOOL,int(a.low>0 or a.high<0),int(a.low!=0 or a.high!=0))
            case Digit(value):
                a,extra=take(value)
                require(a.low==a.high==1 and bool(a.chars) and a.chars<=frozenset("0123456789"),
                        "digit conversion not proven")
                fact=Fact(I32,min(map(int,a.chars)),max(map(int,a.chars)))
            case IsEmpty(value):
                a,extra=take(value)
                fact=Fact(BOOL,int(a.high==0),int(a.low==0))
            case MaxInt(value):
                a,extra=take(value)
                require(a.low>=1,"max requires proven nonempty vector")
                fact=a.element; extra+=a.high
            case Cond(test,when_true,when_false):
                p,extra=take(test); fact=None; branches=[]
                for truth,branch in ((True,when_true),(False,when_false)):
                    if truth and p.high==0 or not truth and p.low==1: continue
                    env=refine_empty(test,truth,state)
                    result,cost=take(branch,env)
                    fact=combine(fact,result);branches.append(cost)
                extra+=max(branches)
            case _: raise Unsupported("unknown checked expression")
        # Charge a full materialization at each expression, plus the traversals
        # of collection/string operators. This is a conservative abstract count,
        # not wall-clock, native heap consumption, or a sandbox.
        footprint=cells(fact)
        work=1+footprint+extra
        require(footprint<=MAX_VALUE_CELLS and work<=MAX_WORK,"value or materialization work exceeds bound")
        return fact,work

def type_schema(kind):
    """Stable structural result schema. Shape validation is separate."""
    if type(kind) is Scalar:
        return kind.value
    if type(kind) is TupleT:
        return {"tuple":[type_schema(field) for field in kind.fields]}
    if type(kind) is VectorT:
        return {"vector":type_schema(kind.item)}
    raise Unsupported("invalid type schema")

def result_schema(program):
    checked_shape(program)
    return type_schema(program.functions[program.root].result)

def json_bytes(fact):
    if fact.kind is I32: return max(len(str(fact.low)),len(str(fact.high)))
    if fact.kind is BOOL: return 5 if fact.low==0 else 4
    if fact.kind is ASCII: return 2+fact.high*(2 if fact.chars & frozenset('"\\') else 1)
    if type(fact.kind) is TupleT:
        return 2+max(0,len(fact.fields)-1)+sum(map(json_bytes,fact.fields))
    if type(fact.kind) is VectorT:
        return 2+max(0,fact.high-1)+(fact.high*json_bytes(fact.element) if fact.high else 0)
    raise Unsupported("invalid checked fact")

def check(program,domains):
    shape=checked_shape(program)
    state=init_args(program,domains)
    fact,work=Analysis(shape).expression(program.functions[program.root].body,state)
    # Exact UTF-8/ASCII framing and worst-case recursively serialized values.
    schema=json.dumps(type_schema(fact.kind),ensure_ascii=True,separators=(",",":"))
    output=len('{"schema":'+schema+',"value":')+json_bytes(fact)+2
    require(output<=MAX_OUTPUT_BYTES,"typed result wire exceeds output bound")
    return Certificate(work,cells(fact),output)

def validate_argv(program,domains,argv):
    checked_shape(program)
    init_args(program,domains)
    require(type(argv) is tuple and len(argv)==len(domains),"wrong argument count")
    result=[]
    for arg,(lo,hi) in zip(argv,domains,strict=True):
        require(type(arg) is str and 1<=len(arg)<=4 and all('0'<=c<='9' for c in arg),
                "arguments must be 1–4 ASCII decimal digits")
        value=int(arg)
        require(lo<=value<=hi,"argument outside proof domain")
        result.append(value)
    return tuple(result)

class Runtime:
    """Independent concrete reference execution of checked value expressions."""
    def __init__(self,program):
        self.program=program
    def expression(self,expr,scope):
        def run(part,env=scope): return self.expression(part,env)
        match expr:
            case Lit(value): return value
            case Ref(slot): return scope[slot]
            case Let(value,body): return run(body,scope+(run(value),))
            case Call(function,args): return run(self.program.functions[function].body,tuple(map(run,args)))
            case TupleOf(fields): return tuple(map(run,fields))
            case Rows(_,values): return list(map(run,values))
            case Project(value,slot): return run(value)[slot]
            case Bits(value): return format(run(value),"b")
            case Reverse(value): return run(value)[::-1]
            case Chars(value): return list(run(value))
            case Zip(left,right): return list(zip(run(left),run(right)))
            case Map(value,body): return [run(body,scope+(item,)) for item in run(value)]
            case Select(value,predicate): return [item for item in run(value) if run(predicate,scope+(item,))]
            case Nonzero(value): return run(value)!=0
            case Digit(value): return int(run(value))
            case IsEmpty(value): return not run(value)
            case MaxInt(value): return max(run(value))
            case Cond(test,when_true,when_false): return run(when_true if run(test) else when_false)
        raise AssertionError("unvalidated expression")

def predict(program,domains,args):
    check(program,domains)
    require(type(args) is tuple and len(args)==len(domains),"wrong argument count")
    require(all(i32(arg) and lo<=arg<=hi for arg,(lo,hi) in zip(args,domains,strict=True)),"argument outside proof domain")
    return Runtime(program).expression(program.functions[program.root].body,args)
