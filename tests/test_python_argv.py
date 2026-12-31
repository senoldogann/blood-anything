"""Contract tests for the bounded argv frontend and reference interpreter."""

from dataclasses import FrozenInstanceError
import random
import subprocess
import sys
import unittest

from blood_anything.evidence import Observation
from blood_anything.python_argv import (
    ArgvProgram,
    Binary,
    Branch,
    IntLiteral,
    Print,
    Unary,
    Variable,
    parse_python_argv,
    predict,
    validate_argv,
)
from blood_anything.python_source import UnsupportedSource


HEADER = """import sys
if len(sys.argv) != 2:
    print("usage", file=sys.stderr)
    sys.exit(2)
if not sys.argv[1].isdigit() or len(sys.argv[1]) > 4:
    print("invalid", file=sys.stderr)
    sys.exit(3)
n = int(sys.argv[1])
"""
SOURCE = HEADER + """if n < 100:
    print(n * 2)
else:
    print(n - 3)
"""


class ArgvFrontendTests(unittest.TestCase):
    def test_exact_ir_and_name_independence(self) -> None:
        expected = ArgvProgram(
            "usage", 2, "invalid", 3,
            Branch("<", Variable(), IntLiteral(100),
                   Print(Binary("*", Variable(), IntLiteral(2))),
                   Print(Binary("-", Variable(), IntLiteral(3)))),
        )
        self.assertEqual(parse_python_argv(SOURCE), expected)
        renamed = SOURCE.replace("n = int", "number = int").replace("if n <", "if number <").replace("print(n ", "print(number ")
        self.assertEqual(parse_python_argv(renamed), expected)
        with self.assertRaises(FrozenInstanceError):
            setattr(expected, "usage_exit", 9)

    def test_exact_observations(self) -> None:
        program = parse_python_argv(SOURCE)
        cases = (
            ((), Observation(b"", b"usage\n", 2)),
            (("1", "2"), Observation(b"", b"usage\n", 2)),
            (("",), Observation(b"", b"invalid\n", 3)),
            (("12345",), Observation(b"", b"invalid\n", 3)),
            (("+1",), Observation(b"", b"invalid\n", 3)),
            (("-0",), Observation(b"", b"invalid\n", 3)),
            (("1_2",), Observation(b"", b"invalid\n", 3)),
            ((" 1 ",), Observation(b"", b"invalid\n", 3)),
            (("--help",), Observation(b"", b"invalid\n", 3)),
            (("0",), Observation(b"0\n", b"", 0)),
            (("0000",), Observation(b"0\n", b"", 0)),
            (("0099",), Observation(b"198\n", b"", 0)),
            (("100",), Observation(b"97\n", b"", 0)),
            (("101",), Observation(b"98\n", b"", 0)),
            (("9999",), Observation(b"9996\n", b"", 0)),
        )
        for argv, expected in cases:
            with self.subTest(argv=argv):
                self.assertEqual(predict(program, argv), expected)

    def test_custom_ascii_diagnostics(self) -> None:
        message = 'quotes " and backslash ' + chr(92) + ' and ${n}'
        source = SOURCE.replace('"usage"', repr(message)).replace("sys.exit(2)", "sys.exit(125)")
        program = parse_python_argv(source)
        self.assertEqual(predict(program, ()), Observation(b"", (message + "\n").encode("ascii"), 125))
        self.assertEqual(predict(parse_python_argv(SOURCE.replace('"invalid"', '""')), ("x",)), Observation(b"", b"\n", 3))

    def test_nested_branches_and_unary_ops(self) -> None:
        body = """if n == 0:
    print(-7)
elif +n >= 100:
    print(-n)
else:
    print(n)
"""
        program = parse_python_argv(HEADER + body)
        self.assertEqual(predict(program, ("0",)).stdout, b"-7\n")
        self.assertEqual(predict(program, ("1",)).stdout, b"1\n")
        self.assertEqual(predict(program, ("100",)).stdout, b"-100\n")
        self.assertEqual(parse_python_argv(HEADER + "print(+n)").body, Print(Unary("+", Variable())))
        for comparison in ("==", "!=", "<", "<=", ">", ">="):
            program = parse_python_argv(HEADER + f"if n {comparison} 2:\n    print(1)\nelse:\n    print(0)")
            outcomes = [predict(program, (arg,)).stdout for arg in ("1", "2", "3")]
            expected = {
                "==": [b"0\n", b"1\n", b"0\n"],
                "!=": [b"1\n", b"0\n", b"1\n"],
                "<": [b"1\n", b"0\n", b"0\n"],
                "<=": [b"1\n", b"1\n", b"0\n"],
                ">": [b"0\n", b"0\n", b"1\n"],
                ">=": [b"0\n", b"1\n", b"1\n"],
            }
            self.assertEqual(outcomes, expected[comparison])

    def test_exact_i32_intermediates_over_whole_domain(self) -> None:
        for expression, expected in (
            ("2147473648 + n", b"2147483647\n"),
            ("214769 * n", b"2147475231\n"),
            ("-2147483647 - 1", b"-2147483648\n"),
        ):
            with self.subTest(expression=expression):
                self.assertEqual(predict(parse_python_argv(HEADER + f"print({expression})"), ("9999",)).stdout, expected)
        for expression in (
            "2147473649 + n",
            "214770 * n",
            "(-2147483647 - 1) - n",
            "-(-2147483647 - 1)",
            "(2147483647 + n) - n",
            "-2147483648",
            "0 * 2147483648",
        ):
            with self.subTest(expression=expression), self.assertRaises(UnsupportedSource):
                parse_python_argv(HEADER + f"print({expression})")
        with self.assertRaises(UnsupportedSource):
            parse_python_argv(HEADER + "if n < 0:\n    print(2147483647 + 1)\nelse:\n    print(0)")

    def test_rejects_noncanonical_guards_even_if_a_fixture_would_pass(self) -> None:
        changes = (
            ("import sys", "import sys as s"),
            ("import sys", "import sys, os"),
            ("len(sys.argv) != 2", "len(sys.argv) != 3"),
            ("len(sys.argv) != 2", "len(sys.argv) != 2.0"),
            ("len(sys.argv) != 2", "len(sys.argv) == 2"),
            ("sys.argv[1].isdigit()", "sys.argv[True].isdigit()"),
            ("sys.argv[1].isdigit()", "sys.argv[1].isdecimal()"),
            (" or len(sys.argv[1])", " and len(sys.argv[1])"),
            (" > 4", " >= 4"),
            (" > 4", " > 4.0"),
            (" > 4", " > 5"),
            ("file=sys.stderr", "file=sys.stdout"),
            ("file=sys.stderr", 'file=sys.stderr, end=""'),
            ("sys.exit(2)", "sys.exit(True)"),
            ("sys.exit(2)", "sys.exit(0)"),
            ("sys.exit(2)", "sys.exit(126)"),
            ("sys.exit(2)", "pass"),
            ('print("usage"', "print(2"),
            ('"usage"', repr("bad\nline")),
            ('"usage"', repr("é")),
            ('"usage"', repr("x" * 81)),
            ("n = int(sys.argv[1])", "n = int(sys.argv[1], 10)"),
            ("n = int(sys.argv[1])", "n = int(sys.argv[0])"),
            ("n = int(sys.argv[1])", "n = int(sys.argv[-1])"),
            ("n = int(sys.argv[1])", "n = int(sys.argv[1])\nprint(0)"),
            ("n = int(sys.argv[1])", "print = n = int(sys.argv[1])"),
            ("n = int(sys.argv[1])", "sys = int(sys.argv[1])"),
        )
        for old, new in changes:
            self.assertIn(old, SOURCE)
            with self.subTest(old=old, new=new), self.assertRaises(UnsupportedSource):
                parse_python_argv(SOURCE.replace(old, new))
        with self.assertRaises(UnsupportedSource):
            parse_python_argv("import sys\n" + HEADER[HEADER.index("if not"):HEADER.index("n = int")] + HEADER[HEADER.index("if len"):HEADER.index("if not")] + "n = int(sys.argv[1])\nprint(n)")

    def test_rejects_unknown_ast_and_hidden_side_effects(self) -> None:
        for body in (
            "print(True)",
            "print(1.0)",
            "print(n // 2)",
            "print(n % 2)",
            "print(n ** 2)",
            "print(n << 2)",
            "print(x)",
            "print(abs(n))",
            "print(sys.argv[1])",
            "print(n, n)",
            "print(n, end='')",
            "print(n); print(1)",
            "if n < 0:\n    open('never', 'w')\nelse:\n    print(1)",
            "if n < 0:\n    print(1)",
            "if 0 < n < 10:\n    print(1)\nelse:\n    print(0)",
            "if n:\n    print(1)\nelse:\n    print(0)",
            "if n <= 2:\n    print(1)\n    print(2)\nelse:\n    print(0)",
        ):
            with self.subTest(body=body), self.assertRaises(UnsupportedSource):
                parse_python_argv(HEADER + body)
        for name in ("sys", "int", "len", "print", "__debug__", "__builtins__"):
            source = HEADER.replace("n = int", f"{name} = int") + f"print({name})"
            with self.subTest(name=name), self.assertRaises(UnsupportedSource):
                parse_python_argv(source)

    def test_argument_domain_and_bounds(self) -> None:
        program = parse_python_argv(SOURCE)
        for argv in ((), ("",), (" " * 64,), ("x", "x", "x", "x")):
            validate_argv(argv)
        for argv in (("x" * 65,), ("x",) * 5, ("\n",), ("\x7f",), ("é",), ("１２",), ("\0",)):
            with self.subTest(argv=argv), self.assertRaises(UnsupportedSource):
                validate_argv(argv)
            with self.assertRaises(UnsupportedSource):
                predict(program, argv)

    def test_parser_limits(self) -> None:
        with self.assertRaises(UnsupportedSource):
            parse_python_argv(SOURCE + " " * 4096)
        with self.assertRaises(UnsupportedSource):
            parse_python_argv(HEADER + "print(" + "- " * 64 + "n)")
        with self.assertRaises(UnsupportedSource):
            parse_python_argv(HEADER + "print(")

    def test_reference_interpreter_matches_real_synthetic_python(self) -> None:
        # This is our fixed synthetic source, never arbitrary user input.
        program = parse_python_argv(SOURCE)
        rng = random.Random(3051)
        cases = [(), ("1", "2"), ("0000",), ("0099",), ("100",), ("+1",), ("-0",), ("",), ("--",)]
        cases += [(str(rng.randrange(10000)),) for _ in range(24)]
        for argv in cases:
            with self.subTest(argv=argv):
                run = subprocess.run(
                    [sys.executable, "-I", "-S", "-B", "-", *argv],
                    input=SOURCE.encode("ascii"),
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
                self.assertEqual(predict(program, argv), Observation(run.stdout, run.stderr, run.returncode))


if __name__ == "__main__":
    unittest.main()
