"""Emit a verified multi-module array-function closure as one native package.

This renderer is isolated from the older function profiles. All parameters
are read-borrowed dense i32 vectors; operations allocate fresh result vectors.
No source identifiers, module names, or expected case values enter the code.
"""
from dataclasses import dataclass
import json

from .blood_data_emit import _Serializers, _quote_ascii
from .blood_decimal_emit import PARSE_ARG
from .data_ir import (
    Call, I32, Let, MAX_OUTPUT_BYTES, MAX_VECTOR, MembershipFilter, Program,
    Ref, Shape, StableDistinct, TsArrayDomain, Unsupported, VecConcat, VectorT,
    _prove_ts_array_project, type_schema,
)

_ARRAY = VectorT(I32)

_TRANSPORT = r'''
priv fn m1_parse_vector(argv: Vec<str>, mut cursor: u64,
                        max_length: i32, maximum: i32) -> Option<Vec<i32>> {
    if cursor >= argv.len() { return .None }
    let .Some(count) = parse_arg(argv[cursor]) else { return .None }
    cursor += 1u64
    if count < 0i32 || count > max_length { return .None }
    let length: u64 = count.to_u64()
    if length > argv.len() - cursor { return .None }
    let values = Vec.with_capacity<i32>(length)
    for _ in 0u64..length {
        let .Some(value) = parse_arg(argv[cursor]) else { return .None }
        if value < 0i32 || value > maximum { return .None }
        values.push(value)
        cursor += 1u64
    }
    std.Option<Vec<i32>>.Some { value: move values }
}

priv fn m1_refused() -> u8 needs { std.sys.Stdio } fails { std.sys.IoError } {
    std.sys.Stdio.write_err_bytes("outside declared array-project transport\n")?
    126
}
'''

_CONCAT = '''
priv fn m1_concat(left: Vec<i32>, right: Vec<i32>) -> Vec<i32> fails { std.NotFound } {
    let left_len = left.len()
    let right_len = right.len()
    if left_len > ARRAY_MAX_VECTOR { fail std.NotFound {} }
    if right_len > ARRAY_MAX_VECTOR - left_len { fail std.NotFound {} }
    let out = Vec.with_capacity<i32>(left_len + right_len)
    out.append_copy(left)
    out.append_copy(right)
    out
}
'''

_DISTINCT = '''
priv fn m1_distinct(values: Vec<i32>) -> Vec<i32> fails { std.NotFound } {
    if values.len() > ARRAY_MAX_VECTOR { fail std.NotFound {} }
    let out = Vec.with_capacity<i32>(values.len())
    for x in values {
        if !out.contains(x) { out.push(x) }
    }
    out
}
'''


def _membership_helper(name: str, negate: str) -> str:
    # Called only by the two fixed declarations below, never with source data.
    return f'''
priv fn {name}(values: Vec<i32>, keys: Vec<i32>) -> Vec<i32> fails {{ std.NotFound }} {{
    if values.len() > ARRAY_MAX_VECTOR || keys.len() > ARRAY_MAX_VECTOR {{ fail std.NotFound {{}} }}
    let out = Vec.with_capacity<i32>(values.len())
    for x in values {{
        if {negate}keys.contains(x) {{ out.push(x) }}
    }}
    out
}}
'''


_HELPERS = {
    "m1_concat": _CONCAT,
    "m1_distinct": _DISTINCT,
    "m1_filter_present": _membership_helper("m1_filter_present", ""),
    "m1_filter_absent": _membership_helper("m1_filter_absent", "!"),
}


@dataclass(frozen=True, slots=True)
class _Value:
    name: str
    fresh: bool


class _ArrayRenderer:
    """Materialize expressions once in lexical order, borrowing immutable aliases."""

    def __init__(self, program: Program, shape: Shape, used: set[str]) -> None:
        self.program = program
        self.shape = shape
        self.used = used
        self.lines: list[str] = []
        self.serial = 0

    def bind(self, expression: str) -> _Value:
        name = f"v{self.serial}"
        self.serial += 1
        self.lines.append(f"    let {name}: Vec<i32> = {expression}")
        return _Value(name, True)

    def call_helper(self, name: str, arguments: tuple[_Value, ...]) -> _Value:
        self.used.add(name)
        return self.bind(f"{name}({', '.join(a.name for a in arguments)})?")

    def expression(self, node: object, env: tuple[_Value, ...]) -> _Value:
        if self.shape.sorts.get((id(node), (_ARRAY,) * len(env))) != _ARRAY:
            raise Unsupported("unexpected checked array-project expression shape")
        if type(node) is Ref:
            if type(node.index) is not int or not 0 <= node.index < len(env):
                raise Unsupported("invalid checked array-project binding")
            return env[node.index]
        if type(node) is Let:
            value = self.expression(node.value, env)
            return self.expression(node.body, env + (value,))
        if type(node) is Call:
            if (type(node.function) is not int or not 0 <= node.function < len(self.program.functions)
                    or type(node.args) is not tuple
                    or len(node.args) != len(self.program.functions[node.function].parameters)):
                raise Unsupported("invalid checked array-project call")
            args = tuple(self.expression(arg, env) for arg in node.args)
            return self.bind(f"f{node.function}({', '.join(arg.name for arg in args)})?")
        if type(node) is VecConcat:
            left = self.expression(node.left, env)
            right = self.expression(node.right, env)
            return self.call_helper("m1_concat", (left, right))
        if type(node) is StableDistinct:
            return self.call_helper("m1_distinct", (self.expression(node.value, env),))
        if type(node) is MembershipFilter:
            if type(node.keep_present) is not bool:
                raise Unsupported("invalid checked array-project filter polarity")
            value = self.expression(node.value, env)
            keys = self.expression(node.keys, env)
            helper = "m1_filter_present" if node.keep_present else "m1_filter_absent"
            return self.call_helper(helper, (value, keys))
        raise Unsupported("expression outside checked array-project emission profile")


def _functions(program: Program, shape: Shape) -> tuple[list[str], set[str]]:
    lines: list[str] = []
    used: set[str] = set()
    for i, fn in enumerate(program.functions):
        if (type(fn.parameters) is not tuple or not 1 <= len(fn.parameters) <= 2
                or any(kind != _ARRAY for kind in fn.parameters) or fn.result != _ARRAY):
            raise Unsupported("unexpected checked array-project function signature")
        renderer = _ArrayRenderer(program, shape, used)
        params = tuple(_Value(f"p{j}", False) for j in range(len(fn.parameters)))
        args = ", ".join(f"{p.name}: Vec<i32>" for p in params)
        result = renderer.expression(fn.body, params)
        if not result.fresh:
            raise Unsupported("checked array-project function returned a borrowed parameter")
        lines.extend((f"priv fn f{i}({args}) -> Vec<i32> fails {{ std.NotFound }} {{",
                      *renderer.lines, "    " + result.name, "}", ""))
    return lines, used


def emit_blood_ts_array_project(program: Program, domain: TsArrayDomain) -> str:
    """Require the full profile proof before emitting any target text."""
    shape, certificate = _prove_ts_array_project(program, domain)
    if (type(domain.arg_count) is not int or not 1 <= domain.arg_count <= 2
            or type(domain.max_vector_length) is not int or not 0 <= domain.max_vector_length <= 32
            or type(domain.max_arg_value) is not int or not 0 <= domain.max_arg_value <= 9999
            or type(certificate.max_output_bytes) is not int
            or not 1 <= certificate.max_output_bytes <= MAX_OUTPUT_BYTES):
        raise Unsupported("unexpected checked array-project domain or output bound")
    functions, used = _functions(program, shape)
    serializer = _Serializers()
    serialize = serializer.fn(_ARRAY)
    prefix = '{"schema":' + json.dumps(type_schema(_ARRAY), separators=(",", ":"), ensure_ascii=True) + ',"value":'
    lines = ["namespace migrant", "", f"priv const ARRAY_MAX_VECTOR: u64 = {MAX_VECTOR}u64", "",
             PARSE_ARG, _TRANSPORT.rstrip(),
             *(_HELPERS[name].rstrip() for name in _HELPERS if name in used),
             *serializer.lines, *functions,
             "pub fn main() -> u8 needs {std.sys.Env,std.sys.Stdio} fails {std.sys.IoError} {",
             "    let argv = std.os.args()",
             f"    if argv.len() > {domain.arg_count * (domain.max_vector_length + 1)}u64 {{ return m1_refused()? }}",
             "    let cursor: u64 = 0u64"]
    for i in range(domain.arg_count):
        lines.append(f"    let .Some(a{i}) = m1_parse_vector(argv, mut cursor, "
                     f"{domain.max_vector_length}i32, {domain.max_arg_value}i32) else {{ return m1_refused()? }}")
    lines.append("    if cursor != argv.len() { return m1_refused()? }")
    args = ", ".join(f"a{i}" for i in range(domain.arg_count))
    lines.extend((
        "    try {",
        f"        let value = f{program.root}({args})?",
        f"        let out: str = {_quote_ascii(prefix)}",
        f"        out.push({serialize}(value)?)",
        '        out.push("}\\n")',
        f"        if out.len() > {certificate.max_output_bytes}u64 {{ fail std.NotFound {{}} }}",
        "        std.sys.Stdio.write_out(out)?",
        "        0",
        "    } catch {",
        "        std.NotFound {} => {",
        '            std.sys.Stdio.write_err_bytes("verified IR invariant violated\\n")?',
        "            127",
        "        },",
        "        _ => ?,",
        "    }",
        "}",
    ))
    return "\n".join(lines) + "\n"
