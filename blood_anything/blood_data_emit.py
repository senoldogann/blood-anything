"""Emit native Blood from a fully checked, bounded pure function closure.

Pure function transport: nonnegative integer argv (including leading zeroes)
and one schema-tagged JSON value on stdout. Not a source CLI emulation.
"""
import json
from .data_ir import (
    ASCII, BOOL, I32, Bits, Call, Chars, Cond, Digit, IsEmpty, Let, Lit,
    Map, MaxInt, Nonzero, Project, Ref, Reverse, Rows, Select, TupleOf,
    Program, Scalar, Shape, TupleT, VectorT, Zip, Unsupported, check, checked_shape, literal_type, type_schema,
)


_Type = Scalar | TupleT | VectorT
_Expr = (Lit | Ref | Let | Call | TupleOf | Rows | Project | Bits | Reverse |
         Chars | Zip | Map | Select | Nonzero | Digit | IsEmpty | MaxInt | Cond)
_Domains = tuple[tuple[int, int], ...]


def _tuple_syntax(parts: list[str]) -> str:
    return '(' + ', '.join(parts) + (',' if len(parts) == 1 else '') + ')'


def _target_type(kind: _Type) -> str:
    if kind is I32: return 'i32'
    if kind is BOOL: return 'bool'
    if kind is ASCII: return 'str'
    if type(kind) is TupleT: return _tuple_syntax([_target_type(x) for x in kind.fields])
    if type(kind) is VectorT: return 'Vec<' + _target_type(kind.item) + '>'
    raise AssertionError('unhandled validated type')


def _literal(value: object) -> str:
    kind=literal_type(value)
    if kind is BOOL: return str(value).lower()
    if kind is I32:
        if value == -(2**31): return '(-2147483647i32 - 1i32)'
        return f'{value}i32'
    return _quote_ascii(value)


def _quote_ascii(value: str) -> str:
    """Encode validated printable data or a trusted generated schema.

    The generated schema can exceed the source literal size limit; it contains
    only closed type names and JSON punctuation, never arbitrary source text.
    """
    if any(not 32 <= ord(c) <= 126 for c in value):
        raise AssertionError("non-printable text reached the validated emitter")
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"').replace('$', '$$') + '"'


def _owned_read(name: str, kind: _Type) -> str:
    # Python values in this profile are observationally immutable. Blood
    # composite owners are affine, so preserve bindings with explicit clones.
    return name if kind in (I32, BOOL) else f'{name}.clone()'


_HELPERS = r'''
priv fn parse_arg(raw: str) -> Option<i32> {
    if raw.len() < 1 || raw.len() > 4 { return .None }
    let n: i32 = 0
    for i in 0..raw.len() {
        let c = std.text.byte(raw, i)
        if c < '0' || c > '9' { return .None }
        n = n * 10 + (c - '0').to_i32()
    }
    .Some(n)
}

priv fn reverse_ascii(s: str) -> str fails { std.NotFound } {
    let output = ""
    let i = s.len()
    while i > 0 {
        i -= 1
        let byte = std.text.byte(s,i)
        if byte < 32u8 || byte > 126u8 { fail std.NotFound {} }
        output.push_byte(byte)
    }
    output
}

priv fn bits(n: i32) -> str fails { std.NotFound } {
    if n < 0 { fail std.NotFound {} }
    if n == 0 { return "0" }
    let x = n
    let lsb = ""
    while x > 0 {
        lsb.push_byte('0' + (x % 2).to_u8())
        x /= 2
    }
    reverse_ascii(lsb)?
}

priv fn chars(s: str) -> Vec<str> fails { std.NotFound } {
    let output: Vec<str> = []
    for i in 0..s.len() {
        let c = std.text.byte(s,i)
        if c < 32u8 || c > 126u8 { fail std.NotFound {} }
        let letter = ""
        letter.push_byte(c)
        output.push(move letter)
    }
    output
}

priv fn digit(s: str) -> i32 fails { std.NotFound } {
    if s.len() != 1 { fail std.NotFound {} }
    let c = std.text.byte(s,0)
    if c < '0' || c > '9' { fail std.NotFound {} }
    (c - '0').to_i32()
}

priv fn maximum(xs: Vec<i32>) -> i32 fails { std.NotFound } {
    let maximum = xs.get(0u64)?
    for x in xs { maximum = std.num.max(maximum,x) }
    maximum
}

priv fn zip<A: std.Clone,B: std.Clone>(xs: Vec<A>,ys: Vec<B>) -> Vec<(A,B)> fails {std.NotFound} {
    let output: Vec<(A,B)> = []
    for i in 0..std.num.min(xs.len(),ys.len()) {
        let a = xs.get(i)?
        let b = ys.get(i)?
        output.push((move a, move b))
    }
    output
}

priv fn json_text(s: str) -> str fails { std.NotFound } {
    let output = "\""
    for i in 0..s.len() {
        let c = std.text.byte(s,i)
        if c < 32u8 || c > 126u8 { fail std.NotFound {} }
        if c == '\"' || c == '\\' { output.push_byte('\\') }
        output.push_byte(c)
    }
    output.push_byte('\"')
    output
}

priv fn unsupported() -> u8 needs { std.sys.Stdio } fails { std.sys.IoError } {
    std.sys.Stdio.write_err_bytes("outside declared integer transport\n")?
    126
}
'''


class _Generator:
    def __init__(self, shape: Shape) -> None:
        self.shape=shape
        self.serial=0
        self.lines: list[str] = []

    def fresh(self) -> str:
        value=f't{self.serial}'
        self.serial+=1
        return value

    def add(self, indent: str, line: str) -> None:
        self.lines.append(indent+line)

    def bind(self, value: str, kind: _Type, indent: str) -> str:
        name=self.fresh()
        self.add(indent,f'let {name}: {_target_type(kind)} = {value}')
        return name

    def expr(self, node: _Expr, env: tuple[str, ...], types: tuple[_Type, ...], indent: str) -> str:
        kind=self.shape.sorts[id(node),types]
        def child(value: _Expr) -> str:
            return self.expr(value,env,types,indent)
        match node:
            case Lit(value):
                return self.bind(_literal(value),kind,indent)
            case Ref(slot):
                return self.bind(_owned_read(env[slot],kind),kind,indent)
            case Let(value,body):
                a=child(value)
                return self.expr(body,env+(a,),types+(self.shape.sorts[id(value),types],),indent)
            case Call(function,args):
                names=', '.join(map(child,args))
                return self.bind(f'f{function}({names})?',kind,indent)
            case TupleOf(fields):
                names=list(map(child,fields))
                return self.bind(_tuple_syntax(names),kind,indent)
            case Rows(_,values):
                names=list(map(child,values))
                return self.bind('['+', '.join(names)+']',kind,indent)
            case Project(value,slot):
                a=child(value)
                return self.bind(_owned_read(f'{a}.{slot}',kind),kind,indent)
            case Bits(value)|Reverse(value)|Chars(value)|Digit(value)|MaxInt(value):
                helper={Bits:'bits',Reverse:'reverse_ascii',Chars:'chars',Digit:'digit',MaxInt:'maximum'}[type(node)]
                a=child(value)
                return self.bind(f'{helper}({a})?',kind,indent)
            case Zip(left,right):
                a,b=child(left),child(right)
                return self.bind(f'zip({a},{b})?',kind,indent)
            case Map(value,body)|Select(value,body):
                a=child(value)
                name=self.bind('[]',kind,indent)
                item=self.fresh()
                item_type=self.shape.sorts[id(value),types].item
                self.add(indent,f'for {item} in {a} {{')
                deeper=indent+'    '
                b=self.expr(body,env+(item,),types+(item_type,),deeper)
                if type(node) is Select:
                    self.add(deeper,f'if {b} {{ {name}.push({_owned_read(item,item_type)}) }}')
                else:
                    self.add(deeper,f'{name}.push(move {b})')
                self.add(indent,'}')
                return name
            case Nonzero(value):
                a=child(value)
                return self.bind(f'{a} != 0i32',kind,indent)
            case IsEmpty(value):
                a=child(value)
                return self.bind(f'{a}.len() == 0',kind,indent)
            case Cond(test,yes,no):
                a=child(test)
                name=self.fresh()
                self.add(indent,f'let {name}: {_target_type(kind)} = if {a} {{')
                deeper=indent+'    '
                y=self.expr(yes,env,types,deeper)
                self.add(deeper,y)
                self.add(indent,'} else {')
                n=self.expr(no,env,types,deeper)
                self.add(deeper,n)
                self.add(indent,'}')
                return name
        raise Unsupported('IR expression outside bounded-data function emission profile')


class _Serializers:
    def __init__(self) -> None:
        self.names: dict[_Type, str] = {}
        self.lines: list[str] = []

    def fn(self, kind: _Type) -> str:
        if kind in self.names: return self.names[kind]
        if kind is ASCII: return 'json_text'
        name=f'json{len(self.names)}'
        self.names[kind]=name
        lines=[f'priv fn {name}(x: {_target_type(kind)}) -> str fails {{ std.NotFound }} {{']
        if kind is I32: lines.append('    "$x"')
        elif kind is BOOL: lines.append('    if x { "true" } else { "false" }')
        elif type(kind) is TupleT:
            lines.append('    let output = "["')
            for i,field in enumerate(kind.fields):
                if i: lines.append('    output.push(",")')
                lines.append(f'    output.push({self.fn(field)}(x.{i})?)')
            lines += ['    output.push("]")','    output']
        elif type(kind) is VectorT:
            item=self.fn(kind.item)
            lines += ['    let output = "["','    let first = true','    for element in x {',
                      '        if !first { output.push(",") }','        first = false',
                      f'        output.push({item}(element)?)','    }','    output.push("]")','    output']
        else: raise AssertionError('unhandled validated serialization type')
        self.lines.extend(lines+['}',''])
        return name


def emit_blood_data(program: Program, domains: _Domains) -> str:
    """Recompute shape and semantic proofs before constructing target source."""
    certificate=check(program,domains)
    shape=checked_shape(program)
    serializer=_Serializers()
    root=program.functions[program.root]
    serialize=serializer.fn(root.result)
    schema_json=json.dumps(type_schema(root.result),separators=(',',':'),ensure_ascii=True)
    prefix='{"schema":'+schema_json+',"value":'
    limit=certificate.max_output_bytes
    lines=['namespace migrant',_HELPERS,*serializer.lines]
    for i,fn in enumerate(program.functions):
        params=tuple(f'p{j}' for j in range(len(fn.parameters)))
        args=', '.join(f'{name}: {_target_type(kind)}' for name,kind in zip(params,fn.parameters,strict=True))
        lines.append(f'priv fn f{i}({args}) -> {_target_type(fn.result)} fails {{std.NotFound}} {{')
        gen=_Generator(shape)
        result=gen.expr(fn.body,params,fn.parameters,'    ')
        lines.extend(gen.lines)
        lines.extend(('    '+result,'}',''))
    lines += ['pub fn main() -> u8 needs {std.sys.Env,std.sys.Stdio} fails {std.sys.IoError} {',
              '    let argv = std.os.args()',f'    if argv.len() != {len(domains)} {{ return unsupported()? }}']
    for i,(lo,hi) in enumerate(domains):
        lines += [f'    let .Some(a{i}) = parse_arg(argv[{i}]) else {{ return unsupported()? }}',
                  f'    if a{i} < {lo}i32 || a{i} > {hi}i32 {{ return unsupported()? }}']
    args=', '.join(f'a{i}' for i in range(len(domains)))
    lines += ['    try {',f'        let value = f{program.root}({args})?',
              f'        let out: str = {_quote_ascii(prefix)}', f'        out.push({serialize}(value)?)',
              '        out.push("}\\n")',f'        if out.len() > {limit}u64 {{ fail std.NotFound {{}} }}',
              '        std.sys.Stdio.write_out(out)?','        0','    } catch {',
              '        std.NotFound {} => {',
              '            std.sys.Stdio.write_err_bytes("verified IR invariant violated\\n")?',
              '            127',
              '        },','        _ => ?,','    }','}']
    return '\n'.join(lines)+'\n'
