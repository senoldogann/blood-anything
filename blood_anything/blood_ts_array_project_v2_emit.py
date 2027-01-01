"""Emit V2 bounded array-project roots without altering the V1 renderer.

The source binder has already packed any rest parameter into a vector. The
ordinary vector-result path delegates to the existing V1 emitter; only a
terminal boolean emptiness test needs additional code generation.
"""
import json

from .blood_data_emit import _Serializers, _quote_ascii
from .blood_decimal_emit import PARSE_ARG
from .blood_ts_array_project_emit import (
    _ARRAY, _HELPERS, _TRANSPORT, _ArrayRenderer, _Value,
    emit_blood_ts_array_project,
)
from .data_ir import (
    BOOL, I32, IsEmpty, MAX_OUTPUT_BYTES, MAX_VECTOR, Program, Shape,
    TsArrayDomain, Unsupported, VectorT, type_schema,
)
from .ts_array_project_v2_ir import _prove_ts_array_project_v2


def _bool_functions(program: Program, shape: Shape) -> tuple[list[str], set[str]]:
    """Reuse the checked vector renderer for helpers and the root operand."""
    lines: list[str] = []
    used: set[str] = set()
    for i, fn in enumerate(program.functions):
        if (type(fn.parameters) is not tuple or not 1 <= len(fn.parameters) <= 2
                or any(kind != _ARRAY for kind in fn.parameters)):
            raise Unsupported("unexpected checked V2 array-project parameters")
        renderer = _ArrayRenderer(program, shape, used)
        params = tuple(_Value(f"p{j}", False) for j in range(len(fn.parameters)))
        args = ", ".join(f"{p.name}: Vec<i32>" for p in params)
        if i == program.root:
            if fn.result is not BOOL or type(fn.body) is not IsEmpty:
                raise Unsupported("unexpected checked V2 boolean root")
            # A bool root reads its fully proved vector operand exactly once.
            # Borrowed operands are valid here: they never escape as vectors.
            result = renderer.expression(fn.body.value, params)
            target_type = "bool"
            expression = f"{result.name}.len() == 0u64"
        else:
            if fn.result != _ARRAY:
                raise Unsupported("unexpected checked V2 array-project helper result")
            result = renderer.expression(fn.body, params)
            if not result.fresh:
                raise Unsupported("checked V2 helper returned a borrowed parameter")
            target_type = "Vec<i32>"
            expression = result.name
        lines.extend((f"priv fn f{i}({args}) -> {target_type} fails {{ std.NotFound }} {{",
                      *renderer.lines, "    " + expression, "}", ""))
    return lines, used


def emit_blood_ts_array_project_v2(program: Program, domain: TsArrayDomain) -> str:
    """Recompute the complete V2 proof before either delegation or rendering."""
    shape, certificate = _prove_ts_array_project_v2(program, domain)
    if (type(domain.arg_count) is not int or not 1 <= domain.arg_count <= 2
            or type(domain.max_vector_length) is not int or not 0 <= domain.max_vector_length <= 32
            or type(domain.max_arg_value) is not int or not 0 <= domain.max_arg_value <= 9999
            or type(certificate.max_output_bytes) is not int
            or not 1 <= certificate.max_output_bytes <= MAX_OUTPUT_BYTES):
        raise Unsupported("unexpected checked V2 array-project domain or output bound")
    root = program.functions[program.root]
    if type(root.result) is VectorT and root.result.item is I32:
        # Keep every existing emitted vector byte identical. The V1 emitter
        # deliberately performs its own proof; do not bypass either gate.
        return emit_blood_ts_array_project(program, domain)
    if root.result is not BOOL or type(root.body) is not IsEmpty:
        raise Unsupported("unexpected checked V2 array-project result")
    functions, used = _bool_functions(program, shape)
    serializer = _Serializers()
    serialize = serializer.fn(BOOL)
    prefix = '{"schema":' + json.dumps(type_schema(BOOL), separators=(",", ":"), ensure_ascii=True) + ',"value":'
    lines = ["namespace migrant", ""]
    if used:
        lines.extend((f"priv const ARRAY_MAX_VECTOR: u64 = {MAX_VECTOR}u64", ""))
    lines.extend((PARSE_ARG, _TRANSPORT.rstrip(),
             *(_HELPERS[name].rstrip() for name in _HELPERS if name in used),
             *serializer.lines, *functions,
             "pub fn main() -> u8 needs {std.sys.Env,std.sys.Stdio} fails {std.sys.IoError} {",
             "    let argv = std.os.args()",
             f"    if argv.len() > {domain.arg_count * (domain.max_vector_length + 1)}u64 {{ return m1_refused()? }}",
             "    let cursor: u64 = 0u64"))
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
