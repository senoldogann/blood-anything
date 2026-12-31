"""Compile a validated finite argv program into a native Blood entry point.

The Python frontend proves bounded i32 arithmetic. This emitter accepts only
its typed nodes, never raw source expressions, identifiers or Blood snippets.
"""

from .python_argv import (
    ArgvProgram, Binary, Branch, IntExpr, IntLiteral, Print, Statement, Unary, Variable,
)


# Exactly one to four ASCII digits is the accepted lexical domain. Accumulating
# at most four digits keeps every partial value in 0..9999; no parse trap or
# language-specific whitespace, sign, underscore or Unicode handling is used.
_HEADER = '''namespace migrant

priv fn parse_decimal4(raw: str) -> Option<i32> {
    if raw.len() < 1 || raw.len() > 4 {
        return .None
    }
    let n: i32 = 0
    for i in 0..raw.len() {
        let digit = std.text.byte(raw, i)
        if digit < '0' || digit > '9' {
            return .None
        }
        n = n * 10 + (digit - '0').to_i32()
    }
    .Some(n)
}

pub fn main() -> u8 needs { std.sys.Env, std.sys.Stdio } fails { std.sys.IoError } {
    let argv = std.os.args()
'''


def _message(value: str) -> str:
    if type(value) is not str or len(value) > 80 or any(not 32 <= ord(ch) <= 126 for ch in value):
        raise ValueError("stderr message is outside the printable ASCII IR domain")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("$", "$$") + '\\n"'


def _status(value: int) -> str:
    if type(value) is not int or not 1 <= value <= 125:
        raise ValueError("failure exit status is outside the IR domain")
    return str(value)


def _integer(expression: IntExpr) -> str:
    if isinstance(expression, IntLiteral):
        value = expression.value
        if type(value) is not int or not -(2**31) <= value < 2**31:
            raise ValueError("integer literal is outside signed i32")
        if value == -(2**31):
            return "(-2147483647i32 - 1i32)"
        return f"{value}i32" if value >= 0 else f"(-{-value}i32)"
    if isinstance(expression, Variable):
        return "n"
    if isinstance(expression, Unary):
        if expression.op not in ("+", "-"):
            raise ValueError("unsupported unary IR operator")
        operand = _integer(expression.operand)
        return operand if expression.op == "+" else f"(0i32 - {operand})"
    if isinstance(expression, Binary):
        if expression.op not in ("+", "-", "*"):
            raise ValueError("unsupported binary IR operator")
        left = _integer(expression.left)
        right = _integer(expression.right)
        return f"({left} {expression.op} {right})"
    raise ValueError("unsupported integer IR node")


def _statement(statement: Statement, indent: str) -> list[str]:
    if isinstance(statement, Print):
        result = _integer(statement.expression)
        return [f'{indent}std.sys.Stdio.write_out("${{{result}}}\\n")?']
    if isinstance(statement, Branch):
        if statement.operator not in ("==", "!=", "<", "<=", ">", ">="):
            raise ValueError("unsupported comparison IR operator")
        test = f"({_integer(statement.left)} {statement.operator} {_integer(statement.right)})"
        return [
            f"{indent}if {test} {{",
            *_statement(statement.when_true, indent + "    "),
            f"{indent}}} else {{",
            *_statement(statement.when_false, indent + "    "),
            f"{indent}}}",
        ]
    raise ValueError("unsupported statement IR node")


def emit_blood_argv(program: ArgvProgram) -> str:
    """Emit deterministic Blood source with exact stderr/newline/exit behavior."""
    if not isinstance(program, ArgvProgram):
        raise ValueError("unsupported program IR node")
    usage = _message(program.usage_message)
    usage_exit = _status(program.usage_exit)
    invalid = _message(program.invalid_message)
    invalid_exit = _status(program.invalid_exit)
    body = _statement(program.body, "    ")
    lines = [
        _HEADER.rstrip("\n"),
        "    if argv.len() != 1 {",
        f"        std.sys.Stdio.write_err_bytes({usage})?",
        f"        return {usage_exit}",
        "    }",
        "    let .Some(n) = parse_decimal4(argv[0]) else {",
        f"        std.sys.Stdio.write_err_bytes({invalid})?",
        f"        return {invalid_exit}",
        "    }",
        *body,
        "    0",
        "}",
    ]
    return "\n".join(lines) + "\n"
