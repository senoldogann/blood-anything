"""Emit a bounded, typed state computation as an ordinary stdout/exit CLI.

The shared value generator keeps all previous data-function source lowering
unchanged. State extensions only operate on owned temporaries, never arbitrary
Python aliases or globals.
"""

from .blood_data_emit import _Generator, _HELPERS, _Type, _quote_ascii, _target_type
from .data_ir import (
    ASCII, I32, MAX_ASCII, MAX_VECTOR, Concat, Decimal, Fold, I32Binary, Lookup, Program,
    Shape, TupleT, VecAppend, VecIndex, VecReplace, VectorT, check_state_cli, checked_shape,
)


_STATE_HELPERS = r'''
priv fn lookup_value<T: std.Clone>(entries: Vec<(str,T)>, key: str) -> T fails { std.NotFound } {
    for entry in entries {
        if entry.0 == key { return entry.1.clone() }
    }
    fail std.NotFound {}
}

priv fn append_line(mut output: str, line: str) fails { std.NotFound } {
    if output.len() > MAX_OUTPUT_BYTES || line.len() >= MAX_OUTPUT_BYTES - output.len() {
        fail std.NotFound {}
    }
    for i in 0..line.len() {
        let c = std.text.byte(line,i)
        if c < 32u8 || c > 126u8 { fail std.NotFound {} }
    }
    output.push(line)
    output.push("\n")
}
'''


class _StateGenerator(_Generator):
    def expr(self, node: object, env: tuple[str, ...], types: tuple[_Type, ...], indent: str) -> str:
        kind = self.shape.sorts[id(node), types]

        def child(value: object) -> str:
            return self.expr(value, env, types, indent)

        match node:
            case VecIndex(value, index):
                sequence, position = child(value), child(index)
                self.add(indent, f"if {position} < 0i32 {{ fail std.NotFound {{}} }}")
                return self.bind(f"{sequence}.get({position}.to_u64())?", kind, indent)
            case VecReplace(value, index, replacement):
                # child() materializes each RHS in order. Even if the source
                # is a Ref, the shared generator has cloned the composite
                # binding into an owned temporary before the checked write.
                sequence, position, item = child(value), child(index), child(replacement)
                self.add(indent, f"if {position} < 0i32 {{ fail std.NotFound {{}} }}")
                self.add(indent, f"{sequence}.set({position}.to_u64(), move {item})?")
                return sequence
            case VecAppend(value, element):
                sequence, item = child(value), child(element)
                self.add(indent, f"if {sequence}.len() >= {MAX_VECTOR}u64 {{ fail std.NotFound {{}} }}")
                self.add(indent, f"{sequence}.push(move {item})")
                return sequence
            case Concat(left, right):
                a, b = child(left), child(right)
                self.add(indent, f"if {a}.len() > {MAX_ASCII}u64 || "
                         f"{b}.len() > {MAX_ASCII}u64 - {a}.len() {{ fail std.NotFound {{}} }}")
                self.add(indent, f"{a}.push({b})")
                return a
            case Decimal(value):
                a = child(value)
                return self.bind('"${' + a + '}"', kind, indent)
            case Lookup(entries, key):
                # Literal keys are already checked printable and unique.
                # Materialize all ordered values, then evaluate the key.
                pairs = [f"({_quote_ascii(label)}, {child(value)})" for label, value in entries]
                table = self.bind("[" + ", ".join(pairs) + "]", VectorT(TupleT((ASCII, kind))), indent)
                lookup_key = child(key)
                return self.bind(f"lookup_value({table}, {lookup_key})?", kind, indent)
            case Fold(value, seed, body):
                sequence, accumulator = child(value), child(seed)
                item = self.fresh()
                item_type = self.shape.sorts[id(value), types].item
                self.add(indent, f"for {item} in {sequence} {{")
                inner = indent + "    "
                next_value = self.expr(body, env + (accumulator, item), types + (kind, item_type), inner)
                # The body sees the old accumulator and current element until
                # it finishes, preserving sequence order and zero iterations.
                self.add(inner, f"{accumulator} = {next_value}")
                self.add(indent, "}")
                return accumulator
        return super().expr(node, env, types, indent)



class _ArithmeticStateGenerator(_StateGenerator):
    """Reusable checked arithmetic and finite-fold value renderer."""

    def expr(self, node: object, env: tuple[str, ...], types: tuple[_Type, ...], indent: str) -> str:
        if type(node) is I32Binary:
            left = self.expr(node.left, env, types, indent)
            right = self.expr(node.right, env, types, indent)
            # The caller's full proof bounds every intermediate.
            return self.bind(f"({left} {node.op} {right})", I32, indent)
        return super().expr(node, env, types, indent)


def _state_functions(program: Program, shape: Shape,
                     generator_type: type[_StateGenerator] = _StateGenerator) -> list[str]:
    """Shared proof-directed value/owned-state definitions, no argv effects."""
    lines: list[str] = []
    for i, fn in enumerate(program.functions):
        params = tuple(f"p{j}" for j in range(len(fn.parameters)))
        args = ", ".join(f"{name}: {_target_type(kind)}"
                         for name, kind in zip(params, fn.parameters, strict=True))
        lines.append(f"priv fn f{i}({args}) -> {_target_type(fn.result)} fails {{std.NotFound}} {{")
        generator = generator_type(shape)
        result = generator.expr(fn.body, params, fn.parameters, "    ")
        lines.extend(generator.lines)
        lines.extend(("    " + result, "}", ""))
    return lines


def _trace_result(call: str) -> tuple[str, ...]:
    """Serialize a completed proved trace, with invariant failure before stdout."""
    return (f"        let (trace, status) = {call}?",
            "        if status < 0i32 || status > 125i32 { fail std.NotFound {} }",
            '        let output = ""',
            "        for line in trace { append_line(mut output, line)? }",
            "        std.sys.Stdio.write_out(output)?",
            "        status.to_u8()",
            "    } catch {",
            "        std.NotFound {} => {",
            '            std.sys.Stdio.write_err_bytes("verified IR invariant violated\\n")?',
            "            127",
            "        },",
            "        _ => ?,",
            "    }",
            "}")

def emit_blood_state(program: Program, domains: tuple[tuple[int, int], ...]) -> str:
    """Emit only after rechecking the full state and completed-process trace."""
    certificate = check_state_cli(program, domains)
    shape = checked_shape(program)
    limit = certificate.max_output_bytes
    lines = ["namespace migrant", "", f"priv const MAX_OUTPUT_BYTES: u64 = {limit}",
             _HELPERS.rstrip(), _STATE_HELPERS.rstrip(), ""]
    lines.extend(_state_functions(program, shape))
    lines.extend(("pub fn main() -> u8 needs {std.sys.Env,std.sys.Stdio} fails {std.sys.IoError} {",
                  "    let argv = std.os.args()",
                  f"    if argv.len() != {len(domains)} {{ return unsupported()? }}"))
    for i, (low, high) in enumerate(domains):
        lines.extend((f"    let .Some(a{i}) = parse_arg(argv[{i}]) else {{ return unsupported()? }}",
                      f"    if a{i} < {low}i32 || a{i} > {high}i32 {{ return unsupported()? }}"))
    args = ", ".join(f"a{i}" for i in range(len(domains)))
    lines.append("    try {")
    lines.extend(_trace_result(f"f{program.root}({args})"))
    return "\n".join(lines) + "\n"
