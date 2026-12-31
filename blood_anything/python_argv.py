"""Checked lowering for the bounded, single-argument Python 3.12 CLI profile.

Only the canonical argument guards and terminal integer print/branch grammar
are admitted. The range proof covers every integer intermediate over the
entire [0, 9999] numeric domain, including branches that cannot be reached.
The argument profile itself is intentionally limited to printable ASCII.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
import operator

from .evidence import Observation
from .python_source import (
    I32_MAX,
    I32_MIN,
    MAX_EXPRESSION_DEPTH,
    MAX_SOURCE_CHARS,
    UnsupportedSource,
)

MAX_ARG_COUNT = 4
MAX_ARG_LENGTH = 64
MAX_MESSAGE_LENGTH = 80
MAX_INPUT_INTEGER = 9999

_RESERVED = {"sys", "print", "int", "len"}
_COUNT_GUARD = ast.parse("len(sys.argv) != 2", mode="eval").body
_INVALID_GUARD = ast.parse(
    "not sys.argv[1].isdigit() or len(sys.argv[1]) > 4", mode="eval"
).body
_READ_ARGUMENT = ast.parse("int(sys.argv[1])", mode="eval").body
_IMPORT_SYS = ast.parse("import sys", mode="exec").body[0]
_COMPARE = {
    ast.Eq: "==",
    ast.NotEq: "!=",
    ast.Lt: "<",
    ast.LtE: "<=",
    ast.Gt: ">",
    ast.GtE: ">=",
}
_COMPARE_VALUE = {
    "==": operator.eq,
    "!=": operator.ne,
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
}


@dataclass(frozen=True, slots=True)
class IntLiteral:
    value: int


@dataclass(frozen=True, slots=True)
class Variable:
    """The sole validated numeric input, independent of its Python name."""


@dataclass(frozen=True, slots=True)
class Unary:
    op: str
    operand: IntExpr


@dataclass(frozen=True, slots=True)
class Binary:
    op: str
    left: IntExpr
    right: IntExpr


IntExpr = IntLiteral | Variable | Unary | Binary


@dataclass(frozen=True, slots=True)
class Print:
    expression: IntExpr


@dataclass(frozen=True, slots=True)
class Branch:
    operator: str
    left: IntExpr
    right: IntExpr
    when_true: Statement
    when_false: Statement


Statement = Print | Branch


@dataclass(frozen=True, slots=True)
class ArgvProgram:
    usage_message: str
    usage_exit: int
    invalid_message: str
    invalid_exit: int
    body: Statement


Interval = tuple[int, int]


def _same_tree(actual: object, expected: object) -> bool:
    """Compare syntax rather than source text; walk only the small template."""

    if type(actual) is not type(expected):
        return False
    if isinstance(expected, ast.AST):
        return all(
            _same_tree(getattr(actual, field), value)
            for field, value in ast.iter_fields(expected)
        )
    if isinstance(expected, list):
        return (
            isinstance(actual, list)
            and len(actual) == len(expected)
            and all(_same_tree(a, e) for a, e in zip(actual, expected))
        )
    return actual == expected


def _printable_ascii(text: str, limit: int) -> bool:
    return len(text) <= limit and all(" " <= character <= "~" for character in text)


def validate_argv(argv: tuple[str, ...]) -> None:
    """Reject argument vectors outside the narrowly declared profile."""

    if type(argv) is not tuple or len(argv) > MAX_ARG_COUNT:
        raise UnsupportedSource("argv count exceeds the supported profile")
    if any(type(arg) is not str or not _printable_ascii(arg, MAX_ARG_LENGTH) for arg in argv):
        raise UnsupportedSource("argv must contain only bounded printable ASCII strings")


def _read_guard(statement: ast.stmt, expected_test: ast.expr) -> tuple[str, int]:
    if (
        not isinstance(statement, ast.If)
        or not _same_tree(statement.test, expected_test)
        or statement.orelse
        or len(statement.body) != 2
    ):
        raise UnsupportedSource("expected the canonical argument guard")

    match statement.body:
        case [
            ast.Expr(
                value=ast.Call(
                    func=ast.Name(id="print"),
                    args=[ast.Constant(value=message)],
                    keywords=[ast.keyword(arg="file", value=ast.Attribute(
                        value=ast.Name(id="sys"), attr="stderr",
                    ))],
                )
            ),
            ast.Expr(
                value=ast.Call(
                    func=ast.Attribute(value=ast.Name(id="sys"), attr="exit"),
                    args=[ast.Constant(value=exit_code)],
                    keywords=[],
                )
            ),
        ]:
            if type(message) is not str or not _printable_ascii(message, MAX_MESSAGE_LENGTH):
                raise UnsupportedSource("guard message must be a bounded printable ASCII string")
            if type(exit_code) is not int or not 1 <= exit_code <= 125:
                raise UnsupportedSource("guard exit code must be a literal integer from 1 to 125")
            return message, exit_code
        case _:
            raise UnsupportedSource("expected a guard diagnostic and sys.exit")


def _read_binding(statement: ast.stmt) -> str:
    match statement:
        case ast.Assign(targets=[ast.Name(id=name)], value=value):
            if (
                name not in _RESERVED
                and not name.startswith("__")
                and _same_tree(value, _READ_ARGUMENT)
            ):
                return name
    raise UnsupportedSource("expected one unshadowed local assigned int(sys.argv[1])")


def _check_interval(low: int, high: int) -> Interval:
    if not I32_MIN <= low <= high <= I32_MAX:
        raise UnsupportedSource("integer literal or intermediate outside signed i32 across input domain")
    return low, high


def _lower_expr(node: ast.expr, name: str, depth: int = 1) -> tuple[IntExpr, Interval]:
    if depth > MAX_EXPRESSION_DEPTH:
        raise UnsupportedSource("expression depth exceeds supported limit")

    match node:
        case ast.Constant(value=value):
            if type(value) is not int:
                raise UnsupportedSource("only integer literals are supported (not booleans)")
            return IntLiteral(value), _check_interval(value, value)
        case ast.Name(id=identifier) if identifier == name:
            return Variable(), (0, MAX_INPUT_INTEGER)
        case ast.UnaryOp(op=op, operand=operand):
            lowered, (low, high) = _lower_expr(operand, name, depth + 1)
            if isinstance(op, ast.UAdd):
                return Unary("+", lowered), (low, high)
            if isinstance(op, ast.USub):
                return Unary("-", lowered), _check_interval(-high, -low)
            raise UnsupportedSource("only unary + and - are supported")
        case ast.BinOp(op=op, left=left, right=right):
            left_expr, (a, b) = _lower_expr(left, name, depth + 1)
            right_expr, (c, d) = _lower_expr(right, name, depth + 1)
            if isinstance(op, ast.Add):
                return Binary("+", left_expr, right_expr), _check_interval(a + c, b + d)
            if isinstance(op, ast.Sub):
                return Binary("-", left_expr, right_expr), _check_interval(a - d, b - c)
            if isinstance(op, ast.Mult):
                endpoints = (a * c, a * d, b * c, b * d)
                return Binary("*", left_expr, right_expr), _check_interval(
                    min(endpoints), max(endpoints)
                )
            raise UnsupportedSource("only binary +, -, and * are supported")
        case _:
            raise UnsupportedSource(f"unsupported expression: {type(node).__name__}")


def _lower_statement(node: ast.stmt, name: str, depth: int = 1) -> Statement:
    if depth > MAX_EXPRESSION_DEPTH:
        raise UnsupportedSource("branch depth exceeds supported limit")
    match node:
        case ast.Expr(value=ast.Call(
            func=ast.Name(id="print"), args=[expression], keywords=[],
        )):
            lowered, _ = _lower_expr(expression, name)
            return Print(lowered)
        case ast.If(
            test=ast.Compare(left=left, ops=[op], comparators=[right]),
            body=[when_true],
            orelse=[when_false],
        ):
            comparison = _COMPARE.get(type(op))
            if comparison is None:
                raise UnsupportedSource("unsupported integer comparison")
            left_expr, _ = _lower_expr(left, name)
            right_expr, _ = _lower_expr(right, name)
            return Branch(
                comparison,
                left_expr,
                right_expr,
                _lower_statement(when_true, name, depth + 1),
                _lower_statement(when_false, name, depth + 1),
            )
        case _:
            raise UnsupportedSource("expected a terminal print or two-way integer branch")


def parse_python_argv(source: str) -> ArgvProgram:
    """Parse the bounded CLI shape without running source or importing it."""

    if len(source) > MAX_SOURCE_CHARS:
        raise UnsupportedSource("source size exceeds supported limit")
    try:
        module = ast.parse(source, mode="exec", feature_version=(3, 12))
    except (SyntaxError, UnicodeEncodeError, RecursionError) as error:
        raise UnsupportedSource("invalid or excessively nested Python source") from error

    if len(module.body) != 5 or not _same_tree(module.body[0], _IMPORT_SYS):
        raise UnsupportedSource("expected import sys, two guards, a binding, and one terminal statement")
    usage_message, usage_exit = _read_guard(module.body[1], _COUNT_GUARD)
    invalid_message, invalid_exit = _read_guard(module.body[2], _INVALID_GUARD)
    name = _read_binding(module.body[3])
    return ArgvProgram(
        usage_message, usage_exit, invalid_message, invalid_exit,
        _lower_statement(module.body[4], name),
    )


def _evaluate(expression: IntExpr, input_value: int) -> int:
    match expression:
        case IntLiteral(value):
            result = value
        case Variable():
            result = input_value
        case Unary("+", operand):
            result = _evaluate(operand, input_value)
        case Unary("-", operand):
            result = -_evaluate(operand, input_value)
        case Binary("+", left, right):
            result = _evaluate(left, input_value) + _evaluate(right, input_value)
        case Binary("-", left, right):
            result = _evaluate(left, input_value) - _evaluate(right, input_value)
        case Binary("*", left, right):
            result = _evaluate(left, input_value) * _evaluate(right, input_value)
        case _:
            raise UnsupportedSource("invalid integer IR")
    return _check_interval(result, result)[0]


def _run_statement(statement: Statement, input_value: int) -> int:
    match statement:
        case Print(expression):
            return _evaluate(expression, input_value)
        case Branch(op, left, right, when_true, when_false):
            compare = _COMPARE_VALUE.get(op)
            if compare is None:
                raise UnsupportedSource("invalid comparison IR")
            selected = (
                when_true if compare(_evaluate(left, input_value), _evaluate(right, input_value))
                else when_false
            )
            return _run_statement(selected, input_value)
        case _:
            raise UnsupportedSource("invalid statement IR")


def predict(program: ArgvProgram, argv: tuple[str, ...]) -> Observation:
    """Evaluate validated IR; this is not a substitute for real source/target runs."""

    validate_argv(argv)
    if len(argv) != 1:
        return Observation(b"", (program.usage_message + "\n").encode("ascii"), program.usage_exit)
    arg = argv[0]
    if not arg.isdigit() or len(arg) > 4:
        return Observation(b"", (program.invalid_message + "\n").encode("ascii"), program.invalid_exit)
    value = _run_statement(program.body, int(arg))
    return Observation(f"{value}\n".encode("ascii"), b"", 0)
