"""Immutable, bounded typed IR for pure values and explicit state/trace transforms."""

from dataclasses import dataclass
from enum import Enum
import json

from .python_source import UnsupportedSource

MAX_DEPTH=24
MAX_NODES=1024
MAX_TYPE_CELLS=64
MAX_VECTOR=64
MAX_ASCII=128
MAX_CHOICES=32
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
class VecIndex:
    value: object
    index: object

@dataclass(frozen=True,slots=True)
class VecReplace:
    value: object
    index: object
    replacement: object

@dataclass(frozen=True,slots=True)
class VecAppend:
    value: object
    element: object

@dataclass(frozen=True,slots=True)
class Concat:
    left: object
    right: object

@dataclass(frozen=True,slots=True)
class I32Binary:
    op: str
    left: object
    right: object

@dataclass(frozen=True,slots=True)
class Decimal:
    value: object

@dataclass(frozen=True,slots=True)
class Lookup:
    entries: tuple
    key: object

@dataclass(frozen=True,slots=True)
class Fold:
    value: object
    seed: object
    body: object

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

@dataclass(frozen=True,slots=True)
class TsDomain:
    arg_count: int | None
    max_arg_value: int
    max_vector_length: int | None=None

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
            case VecIndex(value,index_expr) if type(expr) is VecIndex:
                kind=vector(value).item
                take(index_expr,I32)
            case VecReplace(value,index_expr,replacement) if type(expr) is VecReplace:
                kind=vector(value)
                take(index_expr,I32)
                take(replacement,kind.item)
            case VecAppend(value,element) if type(expr) is VecAppend:
                kind=vector(value)
                take(element,kind.item)
            case Concat(left,right) if type(expr) is Concat:
                take(left,ASCII);take(right,ASCII);kind=ASCII
            case I32Binary(op,left,right) if type(expr) is I32Binary and type(op) is str and op in ("+","-","*"):
                take(left,I32);take(right,I32);kind=I32
            case Decimal(value) if type(expr) is Decimal:
                take(value,I32);kind=ASCII
            case Lookup(entries,key) if type(expr) is Lookup:
                require(type(entries) is tuple and 1<=len(entries)<=MAX_VECTOR,"invalid literal lookup entries")
                seen=set()
                kind=None
                for entry in entries:
                    require(type(entry) is tuple and len(entry)==2 and literal_type(entry[0]) is ASCII,
                            "literal string lookup key required")
                    require(entry[0] not in seen,"duplicate lookup key")
                    seen.add(entry[0])
                    item=take(entry[1],kind)
                    if kind is None: kind=item
                take(key,ASCII)
                # The generic native lookup constructs a vector of key/value
                # tuples; its hidden intermediate type must also fit bounds.
                check_type(VectorT(TupleT((ASCII,kind))))
            case Fold(value,seed,body) if type(expr) is Fold:
                base=vector(value)
                kind=take(seed)
                take(body,kind,scope+(kind,base.item))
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
    choices: frozenset[str] | None=None

def cells(fact):
    if fact.kind is ASCII: return 1+fact.high
    if type(fact.kind) is TupleT: return 1+sum(map(cells,fact.fields))
    if type(fact.kind) is VectorT: return 1+(fact.high*cells(fact.element) if fact.high else 0)
    return 1

def finite_choices(values):
    result=frozenset(values)
    return result if len(result)<=MAX_CHOICES else None

def join_choices(a,b):
    if a is None or b is None: return None
    return finite_choices(a|b)

def combine(a,b):
    if a is None: return b
    if b is None: return a
    require(a.kind==b.kind,"incompatible abstract facts")
    return Fact(a.kind,min(a.low,b.low),max(a.high,b.high),a.chars|b.chars,
                tuple(combine(x,y) for x,y in zip(a.fields,b.fields,strict=True)),
                combine(a.element,b.element),join_choices(a.choices,b.choices))

def vector(kind,low,high,element):
    require(0<=low<=high<=MAX_VECTOR,"vector length exceeds proof limit")
    require(high==0 or (element is not None and element.kind==kind.item),"invalid vector element fact")
    return Fact(kind,low,high,element=element if high else None)

def _init_args(program,domains,max_args):
    require(type(domains) is tuple and len(domains)<=max_args and len(domains)==len(program.functions[program.root].parameters),
            "root domain arity mismatch")
    state=[]
    for kind,domain in zip(program.functions[program.root].parameters,domains,strict=True):
        require(kind is I32 and type(domain) is tuple and len(domain)==2
                and all(i32(n) for n in domain) and 0<=domain[0]<=domain[1]<=9999,
                "root requires bounded nonnegative integer domain")
        state.append(Fact(I32,*domain))
    return tuple(state)

def init_args(program,domains):
    return _init_args(program,domains,4)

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
    def __init__(self,shape,*,nonnegative_i32=False):
        self.shape=shape
        self.visits=0
        self.nonnegative_i32=nonnegative_i32

    def expression(self,expr,state):
        self.visits+=1
        require(self.visits<=MAX_VISITS,"abstract analysis work exceeds bound")
        kind=self.shape.sorts[id(expr),tuple(f.kind for f in state)]
        def take(part,env=state): return self.expression(part,env)
        extra=0
        match expr:
            case Lit(value):
                if kind is ASCII:
                    fact=Fact(kind,len(value),len(value),frozenset(value),choices=frozenset({value}))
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
                fact=Fact(ASCII,max(1,a.low.bit_length()),max(1,a.high.bit_length()),frozenset("01"),
                          choices=finite_choices(format(n,"b") for n in range(a.low,a.high+1))
                          if a.high-a.low<MAX_CHOICES else None)
                extra+=fact.high
            case Reverse(value):
                a,extra=take(value); extra+=a.high
                fact=Fact(ASCII,a.low,a.high,a.chars,choices=finite_choices(x[::-1] for x in a.choices)
                          if a.choices is not None else None)
            case Chars(value):
                a,extra=take(value)
                fact=vector(kind,a.low,a.high,Fact(ASCII,1,1,a.chars,choices=finite_choices(a.chars)))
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
            case VecIndex(value,index_expr):
                base,ca=take(value);idx,cb=take(index_expr)
                require(0<=idx.low<=idx.high<base.low,"vector index outside guaranteed length")
                fact=base.element;extra=ca+cb
            case VecReplace(value,index_expr,replacement):
                base,ca=take(value);idx,cb=take(index_expr);item,cc=take(replacement)
                require(0<=idx.low<=idx.high<base.low,"vector replacement outside guaranteed length")
                elem=item if base.high==1 else combine(base.element,item)
                fact=vector(kind,base.low,base.high,elem);extra=ca+cb+cc
            case VecAppend(value,element):
                base,ca=take(value);item,cb=take(element)
                fact=vector(kind,base.low+1,base.high+1,combine(base.element,item));extra=ca+cb
            case Concat(left,right):
                a,ca=take(left);b,cb=take(right)
                lo,hi=a.low+b.low,a.high+b.high
                require(hi<=MAX_ASCII,"ASCII concatenation exceeds bound")
                choices=None
                if a.choices is not None and b.choices is not None:
                    choices=finite_choices(x+y for x in a.choices for y in b.choices)
                fact=Fact(ASCII,lo,hi,a.chars|b.chars,choices=choices)
                extra=ca+cb+hi
            case I32Binary(op,left,right):
                a,ca=take(left);b,cb=take(right)
                if op=="+":lo,hi=a.low+b.low,a.high+b.high
                elif op=="-":lo,hi=a.low-b.high,a.high-b.low
                else:
                    bounds=[a.low*b.low,a.low*b.high,a.high*b.low,a.high*b.high]
                    lo,hi=min(bounds),max(bounds)
                require(MIN_I32<=lo<=hi<=MAX_I32,"integer arithmetic outside i32")
                fact=Fact(I32,lo,hi);extra=ca+cb
            case Decimal(value):
                a,extra=take(value)
                hi=max(len(str(a.low)),len(str(a.high)))
                fact=Fact(ASCII,1,hi,frozenset("-0123456789"),
                          choices=finite_choices(str(n) for n in range(a.low,a.high+1))
                          if a.high-a.low<MAX_CHOICES else None)
                extra+=hi
            case Lookup(entries,key):
                table={}
                footprint=1
                for name,expression in entries:
                    value,work=take(expression)
                    table[name]=value;extra+=work
                    # Include every row container, literal key and full value,
                    # not only the selected returned member.
                    footprint+=2+len(name)+cells(value)
                require(footprint<=MAX_VALUE_CELLS,"materialized lookup table exceeds value bound")
                extra+=footprint
                key_fact,key_cost=take(key);extra+=key_cost
                require(key_fact.choices is not None and bool(key_fact.choices) and key_fact.choices<=table.keys(),
                        "lookup key membership unproven")
                fact=None
                for name in key_fact.choices: fact=combine(fact,table[name])
                extra+=len(entries)*key_fact.high
            case Fold(value,seed,body):
                base,ca=take(value);active,cb=take(seed)
                extra=ca+cb;fact=active if base.low==0 else None
                for i in range(base.high):
                    active,work=take(body,state+(active,base.element))
                    extra+=1+work
                    if i+1>=base.low:
                        fact=combine(fact,active)
                    require(extra<=MAX_WORK,"fold work exceeds bound")
            case _: raise Unsupported("unknown checked expression")
        if self.nonnegative_i32 and fact.kind is I32:
            require(0<=fact.low<=fact.high<=MAX_I32,"TypeScript integer intermediate outside nonnegative i32")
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

def _ts_domain(domain):
    require(type(domain) is TsDomain and type(domain.max_arg_value) is int
            and 0<=domain.max_arg_value<=9999,"invalid TypeScript integer domain")
    if domain.max_vector_length is None:
        require(type(domain.arg_count) is int and 0<=domain.arg_count<=4,"invalid TypeScript scalar domain")
        return (I32,)*domain.arg_count
    require(domain.arg_count is None and type(domain.max_vector_length) is int
            and 0<=domain.max_vector_length<=MAX_VECTOR,"invalid TypeScript vector domain")
    return (VectorT(I32),)

def _ts_profile_shape(program,domain):
    root_params=_ts_domain(domain)
    shape=checked_shape(program)
    for i,fn in enumerate(program.functions):
        require(fn.result is I32,"TypeScript function result must be i32")
        if i==program.root:
            require(fn.parameters==root_params,"TypeScript root signature differs from declared domain")
        else:
            require(len(fn.parameters)<=4 and all(k is I32 for k in fn.parameters),
                    "TypeScript helpers require scalar i32 parameters")
        # Restrict every node, including an unexecuted zero-length fold body,
        # before reusing the generic bounded value analysis.
        pending=[(fn.body,fn.parameters,False)]
        while pending:
            expr,scope,array_ref=pending.pop()
            kind=shape.sorts[id(expr),scope]
            require(kind is I32 or (array_ref and type(expr) is Ref and expr.index==0
                                    and kind==VectorT(I32)),"TypeScript vector may only be the direct fold input")
            match expr:
                case Lit(value) if type(expr) is Lit:
                    require(type(value) is int and 0<=value<=MAX_I32,"TypeScript requires nonnegative integer literals")
                case Ref() if type(expr) is Ref:
                    pass
                case Let(value,body) if type(expr) is Let:
                    bound=shape.sorts[id(value),scope]
                    require(bound is I32,"TypeScript local values must be numeric")
                    pending.extend(((value,scope,False),(body,scope+(I32,),False)))
                case Call(_,args) if type(expr) is Call:
                    pending.extend((arg,scope,False) for arg in args)
                case I32Binary(_,left,right) if type(expr) is I32Binary:
                    pending.extend(((left,scope,False),(right,scope,False)))
                case Fold(value,seed,body) if type(expr) is Fold:
                    require(i==program.root and root_params==(VectorT(I32),) and type(value) is Ref and value.index==0,
                            "TypeScript fold requires the declared root vector")
                    require(shape.sorts[id(seed),scope] is I32,"TypeScript fold accumulator must be numeric")
                    pending.extend(((value,scope,True),(seed,scope,False),(body,scope+(I32,I32),False)))
                case _:
                    raise Unsupported("IR node outside TypeScript data profile")
    return shape

def check_ts_data(program,domain):
    """Prove this profile's exact bounded Number arithmetic and typed wire."""
    shape=_ts_profile_shape(program,domain)
    element=Fact(I32,0,domain.max_arg_value)
    if domain.max_vector_length is None:
        state=(element,)*domain.arg_count
    else:
        state=(vector(VectorT(I32),0,domain.max_vector_length,element),)
    fact,work=Analysis(shape,nonnegative_i32=True).expression(program.functions[program.root].body,state)
    output=len('{"schema":"i32","value":')+json_bytes(fact)+2
    require(output<=MAX_OUTPUT_BYTES,"typed result wire exceeds output bound")
    return Certificate(work,cells(fact),output)

def validate_ts_data_argv(program,domain,argv):
    check_ts_data(program,domain)
    return _validate_ts_admitted(domain.arg_count,domain.max_arg_value,domain.max_vector_length,argv)

def _admit_ts_case_argv(program,domain):
    """Transaction-local transport callback; no cached or broadened proof."""
    certificate=check_ts_data(program,domain)
    transport=(domain.arg_count,domain.max_arg_value,domain.max_vector_length)
    def validate(argv):
        return _validate_ts_admitted(*transport,argv)
    return certificate,validate

def _validate_ts_admitted(arg_count,max_arg_value,max_vector_length,argv):
    if max_vector_length is None:
        count=arg_count
    else:
        require(type(argv) is tuple and len(argv)<=max_vector_length,"wrong TypeScript vector length")
        count=len(argv)
    return _validate_admitted_argv(((0,max_arg_value),)*count,argv)

def predict_ts_data(program,domain,argv):
    values=validate_ts_data_argv(program,domain,argv)
    args=values if domain.max_vector_length is None else (values,)
    return Runtime(program).expression(program.functions[program.root].body,args)

def validate_argv(program,domains,argv):
    checked_shape(program)
    init_args(program,domains)
    return _validate_admitted_argv(domains,argv)

def _admit_case_argv(program,domains,*,state_cli):
    """Prove this migration's immutable domain once before reading its cases.

    The returned transport callback captures only the checked tuple of integer
    intervals. Standalone public validators still check their supplied IR and
    domains; there is no cross-transaction cache or change to the case grammar.
    """
    certificate=(check_state_cli if state_cli else check)(program,domains)
    def validate(argv):
        return _validate_admitted_argv(domains,argv)
    return certificate,validate

def _validate_admitted_argv(domains,argv):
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
            case VecIndex(value,index_expr): return run(value)[run(index_expr)]
            case VecReplace(value,index_expr,replacement):
                result=run(value).copy(); index=run(index_expr);result[index]=run(replacement)
                return result
            case VecAppend(value,element): return run(value)+[run(element)]
            case Concat(left,right): return run(left)+run(right)
            case I32Binary(op,left,right):
                a,b=run(left),run(right)
                return a+b if op=="+" else a-b if op=="-" else a*b
            case Decimal(value): return str(run(value))
            case Lookup(entries,key):
                table={name:run(expression) for name,expression in entries}
                return table[run(key)]
            case Fold(value,seed,body):
                values=run(value);acc=run(seed)
                for item in values: acc=run(body,scope+(acc,item))
                return acc
        raise AssertionError("unvalidated expression")

def predict(program,domains,args):
    check(program,domains)
    require(type(args) is tuple and len(args)==len(domains),"wrong argument count")
    validate_inputs(args,domains)
    return Runtime(program).expression(program.functions[program.root].body,args)

def validate_inputs(args,domains):
    require(type(args) is tuple and len(args)==len(domains),"wrong argument count")
    require(all(i32(arg) and lo<=arg<=hi for arg,(lo,hi) in zip(args,domains,strict=True)),
            "argument outside proof domain")


def _check_cli(program,domains,max_args):
    shape=checked_shape(program)
    state=_init_args(program,domains,max_args)
    fact,work=Analysis(shape).expression(program.functions[program.root].body,state)
    require(fact.kind==TupleT((VectorT(ASCII),I32)),"CLI result requires ordered printable trace and integer status")
    trace,status=fact.fields
    require(0<=status.low<=status.high<=125,"CLI exit status outside proof bound")
    stdout=trace.high*(trace.element.high+1) if trace.high else 0
    require(stdout<=MAX_OUTPUT_BYTES,"CLI stdout exceeds proof bound")
    return Certificate(work,cells(fact),stdout)

def check_state_cli(program,domains):
    return _check_cli(program,domains,4)

def check_schema_cli(program,internal_domains):
    # Four public positional slots plus up to four internal schema flags.
    # This never broadens the public bounded-positional or pure profiles.
    return _check_cli(program,internal_domains,8)

def _predict_cli(program,domains,args,certificate):
    validate_inputs(args,domains)
    trace,status=Runtime(program).expression(program.functions[program.root].body,args)
    stdout="".join(line+"\n" for line in trace).encode("ascii")
    assert len(stdout)<=certificate.max_output_bytes
    return stdout,b"",status

def predict_state_cli(program,domains,args):
    return _predict_cli(program,domains,args,check_state_cli(program,domains))

def predict_schema_cli(program,internal_domains,args):
    return _predict_cli(program,internal_domains,args,check_schema_cli(program,internal_domains))


def validate_state_argv(program,domains,argv):
    return validate_argv(program,domains,argv)
