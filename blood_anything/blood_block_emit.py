"""Lower verified integer blocks to a standalone, dynamically evaluated Blood CLI."""

from . import block_ir as ir
from .python_source import I32_MIN


_HELPERS = r'''
priv fn decimal(raw: str) -> Option<i32> {
    if raw.len() < 1 || raw.len() > 4 { return .None }
    let n: i32 = 0
    for i in 0..raw.len() {
        let digit = std.text.byte(raw, i)
        if digit < '0' || digit > '9' { return .None }
        n = n * 10 + (digit - '0').to_i32()
    }
    .Some(n)
}

priv fn positive_div(n: i32, d: i32) -> i32 fails { std.NotFound } {
    if n < 0 || d <= 0 { fail std.NotFound {} }
    n / d
}

priv fn positive_rem(n: i32, d: i32) -> i32 fails { std.NotFound } {
    if n < 0 || d <= 0 { fail std.NotFound {} }
    n % d
}

priv fn unsupported() -> u8 needs { std.sys.Stdio } fails { std.sys.IoError } {
    std.sys.Stdio.write_err_bytes("input outside supported profile\n")?
    126
}
'''

_MAIN_END = r''' } catch {
        std.NotFound {} => {
            std.sys.Stdio.write_err_bytes("verified IR invariant violated\n")?
            127
        },
        _ => ?,
    }
}'''


def _expr(node: ir.Expr) -> str:
    match node:
        case ir.IntLiteral(n):
            if n == I32_MIN:
                return "(-2147483647i32 - 1i32)"
            return f"({n}i32)" if n < 0 else f"{n}i32"
        case ir.Ref(i):
            return f"s{i}.get()?"
        case ir.Arg(i):
            return f"a{i}"
        case ir.Unary(op, operand):
            value = _expr(operand)
            return value if op == "+" else f"(0i32 - {value})"
        case ir.Binary("//" | "%", left, right):
            helper = "positive_div" if node.op == "//" else "positive_rem"
            return f"{helper}({_expr(left)}, {_expr(right)})?"
        case ir.Binary(op, left, right) | ir.Compare(op, left, right):
            return f"({_expr(left)} {op} {_expr(right)})"
        case ir.Call(i, args):
            return f"f{i}({', '.join(map(_expr, args))})?"
    raise AssertionError("unhandled verified expression")


def _ends_block(block: ir.Block) -> bool:
    """Blood rejects extra statements following an unconditional terminal."""
    if not block:
        return False
    last = block[-1]
    return (isinstance(last, (ir.Exit, ir.Return))
            or isinstance(last, ir.If) and _ends_block(last.when_true) and _ends_block(last.when_false))


def _slots(count: int, parameters: int) -> list[str]:
    return [
        f"    let s{i}: Option<i32> = " + (f".Some(p{i})" if i < parameters else ".None")
        for i in range(count)
    ]


def _params(n: int, prefix: str) -> str:
    return ", ".join(f"{prefix}{i}: i32" for i in range(n))


class _Body:
    """One generator per function: only ordinal-derived names enter target code."""

    def __init__(self) -> None:
        self.serial = 0
        self.lines: list[str] = []

    def fresh(self, prefix: str) -> str:
        value = f"{prefix}{self.serial}"
        self.serial += 1
        return value

    def block(self, body: ir.Block, indent: str = "    ") -> None:
        line = lambda text: self.lines.append(indent + text)
        inner = indent + "    "
        for statement in body:
            match statement:
                case ir.Assign(targets, values):
                    # Evaluate all RHS values against the old state before the first write.
                    names = [self.fresh("t") for _ in values]
                    for name, value in zip(names, values, strict=True):
                        line(f"let {name}: i32 = {_expr(value)}")
                    for slot, name in zip(targets, names, strict=True):
                        line(f"s{slot} = .Some({name})")
                case ir.If(test, yes, no):
                    line(f"if {_expr(test)} {{")
                    self.block(yes, inner)
                    if no:
                        line("} else {")
                        self.block(no, inner)
                    line("}")
                case ir.While(test, loop):
                    line(f"while {_expr(test)} {{")
                    self.block(loop, inner)
                    line("}")
                case ir.ForRange(slot, count, loop):
                    index = self.fresh("i")
                    line(f"for {index} in 0i32..{count}i32 {{")
                    self.lines.append(f"{inner}s{slot} = .Some({index})")
                    self.block(loop, inner)
                    line("}")
                case ir.Print(value):
                    # Preserve effect ordering and enforce the static byte certificate.
                    text = self.fresh("text")
                    line('let ' + text + ' = "${' + _expr(value) + '}\\n"')
                    line(f"written += {text}.len()")
                    line("if written > MAX_OUTPUT_BYTES { fail std.NotFound {} }")
                    line(f"std.sys.Stdio.write_out({text})?")
                case ir.Return(value):
                    line(f"return {_expr(value)}")
                case ir.Exit(value):
                    status = self.fresh("status")
                    line(f"let {status}: i32 = {_expr(value)}")
                    line(f"if {status} < 0 || {status} > 125 {{ fail std.NotFound {{}} }}")
                    line(f"return {status}.to_u8()")
                case _:
                    raise AssertionError("unhandled verified statement")


def emit_blood_block(program: ir.Program) -> str:
    """Recompute all proofs before interpolating ANY IR values into the target."""
    proof = ir.check_program(program)
    lines = ["namespace migrant", "", f"priv const MAX_OUTPUT_BYTES: u64 = {proof.max_output_bytes}",
             _HELPERS.rstrip(), ""]
    for i, fn in enumerate(program.functions):
        lines.append(f"priv fn f{i}({_params(fn.parameters, 'p')}) -> i32 fails {{ std.NotFound }} {{")
        lines.extend(_slots(fn.slots, fn.parameters))
        body = _Body()
        body.block(fn.body)
        lines.extend(body.lines)
        if not _ends_block(fn.body):
            # Some functions are total only within their verified argument domain.
            lines.append("    fail std.NotFound {}")
        lines.extend(("}", ""))

    n = program.domain.arg_count
    lines.append(f"priv fn run({_params(n, 'a')}) -> u8 needs {{ std.sys.Stdio }} "
                 "fails { std.NotFound, std.sys.IoError } {")
    lines.extend(_slots(program.entry_slots, 0))
    lines.append("    let written: u64 = 0")
    body = _Body()
    body.block(program.entry)
    lines.extend(body.lines)
    if not _ends_block(program.entry):
        lines.append("    0")
    lines += ["}", "", "pub fn main() -> u8 needs { std.sys.Env, std.sys.Stdio } fails { std.sys.IoError } {",
              "    let argv = std.os.args()", f"    if argv.len() != {n} {{ return unsupported()? }}"]
    for i in range(n):
        lines.extend((f"    let .Some(a{i}) = decimal(argv[{i}]) else {{ return unsupported()? }}",
                      f"    if a{i} > {program.domain.max_arg_value}i32 {{ return unsupported()? }}"))
    args = ", ".join(f"a{i}" for i in range(n))
    lines.append("    try { " + f"run({args})?" + _MAIN_END)
    return "\n".join(lines) + "\n"
