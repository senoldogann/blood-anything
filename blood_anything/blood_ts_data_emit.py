"""Emit a bounded TypeScript pure function with exact integer transport.

The shared typed-value renderer supports the proved finite fold and helper
arithmetic. No source names, syntax text, or golden values enter the emitter.
"""

from .blood_data_emit import _HELPERS, _Serializers, _quote_ascii
from .blood_state_emit import _ArithmeticStateGenerator, _state_functions
from .data_ir import I32, Program, checked_shape
from .typescript_data import TsDomain, check_ts_data


def emit_blood_ts_data(program: Program, domain: TsDomain) -> str:
    certificate = check_ts_data(program, domain)
    shape = checked_shape(program)
    serializer = _Serializers()
    serialize = serializer.fn(I32)
    lines = ["namespace migrant", _HELPERS, *serializer.lines,
             *_state_functions(program, shape, _ArithmeticStateGenerator),
             "pub fn main() -> u8 needs {std.sys.Env,std.sys.Stdio} fails {std.sys.IoError} {",
             "    let argv = std.os.args()"]
    if domain.max_vector_length is not None:
        lines.extend((
            f"    if argv.len() > {domain.max_vector_length}u64 {{ return unsupported()? }}",
            "    let values: Vec<i32> = []",
            "    for token in argv {",
            "        let .Some(value) = parse_arg(token) else { return unsupported()? }",
            f"        if value < 0i32 || value > {domain.max_arg_value}i32 {{ return unsupported()? }}",
            "        values.push(value)",
            "    }",
        ))
        arguments = "values"
    else:
        lines.append(f"    if argv.len() != {domain.arg_count}u64 {{ return unsupported()? }}")
        for i in range(domain.arg_count):
            lines.extend((
                f"    let .Some(a{i}) = parse_arg(argv[{i}]) else {{ return unsupported()? }}",
                f"    if a{i} < 0i32 || a{i} > {domain.max_arg_value}i32 {{ return unsupported()? }}",
            ))
        arguments = ", ".join(f"a{i}" for i in range(domain.arg_count))
    lines.extend((
        "    try {",
        f"        let value = f{program.root}({arguments})?",
        "        if value < 0i32 { fail std.NotFound {} }",
        f"        let out: str = {_quote_ascii('{"schema":"i32","value":')}",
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
