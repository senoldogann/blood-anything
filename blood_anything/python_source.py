"""Lossless lowering of a deliberately small, closed Python 3.12 expression.

The admitted module is a single ordinary print call. No source code is
executed. Every integer literal and arithmetic intermediate must fit i32.
In particular, Python parses -2147483648 as negation of the positive literal
2147483648, so that spelling is unsupported; -2147483647 - 1 is admissible.
"""

import ast
from dataclasses import dataclass

MAX_SOURCE_CHARS = 4096
MAX_EXPRESSION_DEPTH = 32
I32_MIN = -(2**31)
I32_MAX = 2**31 - 1


class UnsupportedSource(ValueError):
    """The source is not in the frontend's semantics-preserving subset."""


@dataclass(frozen=True)
class IntProgram:
    """A closed expression and its independently calculated integer result."""

    value: int
    expression: str


def _check_i32(value: int) -> int:
    if not I32_MIN <= value <= I32_MAX:
        raise UnsupportedSource("integer literal or intermediate outside signed i32")
    return value


def _lower(node: ast.expr, depth: int) -> IntProgram:
    if depth > MAX_EXPRESSION_DEPTH:
        raise UnsupportedSource("expression depth exceeds supported limit")

    if isinstance(node, ast.Constant):
        if type(node.value) is not int:
            raise UnsupportedSource("only integer literals are supported (not booleans)")
        value = _check_i32(node.value)
        return IntProgram(value, str(value))

    if isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.UAdd, ast.USub)):
            raise UnsupportedSource("only unary + and - are supported")
        operand = _lower(node.operand, depth + 1)
        if isinstance(node.op, ast.UAdd):
            return operand
        return IntProgram(_check_i32(-operand.value), f"(0 - {operand.expression})")

    if isinstance(node, ast.BinOp):
        if not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult)):
            raise UnsupportedSource("only binary +, -, and * are supported")
        left = _lower(node.left, depth + 1)
        right = _lower(node.right, depth + 1)
        if isinstance(node.op, ast.Add):
            value = left.value + right.value
            operator = "+"
        elif isinstance(node.op, ast.Sub):
            value = left.value - right.value
            operator = "-"
        else:
            value = left.value * right.value
            operator = "*"
        return IntProgram(
            _check_i32(value),
            f"({left.expression} {operator} {right.expression})",
        )

    raise UnsupportedSource(f"unsupported expression: {type(node).__name__}")


def parse_python(source: str) -> IntProgram:
    """Parse exactly one print(closed-i32-expression), or reject it."""

    if len(source) > MAX_SOURCE_CHARS:
        raise UnsupportedSource("source size exceeds supported limit")
    try:
        module = ast.parse(source, mode="exec", feature_version=(3, 12))
    except (SyntaxError, UnicodeEncodeError, RecursionError) as error:
        raise UnsupportedSource("invalid or excessively nested Python source") from error

    if len(module.body) != 1 or not isinstance(module.body[0], ast.Expr):
        raise UnsupportedSource("expected exactly one print(expression) statement")
    call = module.body[0].value
    if (
        not isinstance(call, ast.Call)
        or not isinstance(call.func, ast.Name)
        or call.func.id != "print"
        or len(call.args) != 1
        or call.keywords
    ):
        raise UnsupportedSource("expected print with exactly one positional argument")

    return _lower(call.args[0], depth=1)


def parse_normalized_expression(expression: str) -> IntProgram:
    """Check a frontend's neutral integer expression without executing source.

    This is not a TypeScript parser. Other frontends establish their own source
    semantics first, then share this narrow range-checked arithmetic boundary.
    Normalization may introduce more parentheses than the original source.
    """
    if len(expression) > MAX_SOURCE_CHARS * 4:
        raise UnsupportedSource("normalized expression exceeds supported limit")
    try:
        node = ast.parse(expression.strip(), mode="eval", feature_version=(3, 12))
    except (SyntaxError, UnicodeEncodeError, RecursionError) as error:
        raise UnsupportedSource("invalid normalized integer expression") from error
    return _lower(node.body, depth=1)
