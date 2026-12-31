"""Behavioral and rejection contracts for the restricted Python frontend."""

from dataclasses import FrozenInstanceError
import random
import subprocess
import sys
import unittest

from blood_anything.python_source import IntProgram, UnsupportedSource, parse_python


class ParsePythonTests(unittest.TestCase):
    def test_value_and_expression(self) -> None:
        self.assertEqual(parse_python("print(  2 + 3 * (4 - 1) )\n"), IntProgram(11, "(2 + (3 * (4 - 1)))"))

    def test_unary_semantics(self) -> None:
        self.assertEqual(parse_python("print(-(+2))"), IntProgram(-2, "(0 - 2)"))
        self.assertEqual(parse_python("print(-0)"), IntProgram(0, "(0 - 0)"))
        self.assertEqual(parse_python("print(--7)"), IntProgram(7, "(0 - (0 - 7))"))

    def test_exact_signed_i32_limits(self) -> None:
        self.assertEqual(parse_python("print(2147483647)").value, 2147483647)
        self.assertEqual(parse_python("print(-2147483647 - 1)").value, -2147483648)
        self.assertEqual(parse_python("print(0x10 + 0b10 + 1_000)").value, 1018)

    def test_input_program_is_immutable(self) -> None:
        program = parse_python("print(1)")
        with self.assertRaises(FrozenInstanceError):
            setattr(program, "value", 2)

    def test_unsupported_syntax_does_not_run(self) -> None:
        for source in (
            "",
            "pass",
            "x = 1\nprint(x)",
            "print(2); print(3)",
            "print(1)\npass",
            "print()",
            "print(1, 2)",
            "print(1, end='')",
            "print(True)",
            "print(False + 1)",
            "print(1.0)",
            "print('1')",
            "print(None)",
            "print(7 // 3)",
            "print(-7 % 3)",
            "print(2 ** 3)",
            "print(1 / 0)",
            "print(1 << 2)",
            "print(1 if True else 2)",
            "print([1])",
            "print(+True)",
            "print(abs(2))",
            "print(x)",
            "print(__import__('os').system('false'))",
            "import os\nprint(0)",
            "print(1",
            "print(1)\0",
        ):
            with self.subTest(source=source):
                with self.assertRaises(UnsupportedSource):
                    parse_python(source)

    def test_out_of_range_intermediates_cannot_be_cancelled(self) -> None:
        for source in (
            "print(2147483648)",
            "print(-2147483648)",
            "print(2147483647 + 1)",
            "print(-2147483647 - 2)",
            "print(65536 * 65536)",
            "print((2147483647 + 1) - 1)",
            "print(-(-2147483647 - 1))",
            "print(0 * 2147483648)",
        ):
            with self.subTest(source=source):
                with self.assertRaises(UnsupportedSource):
                    parse_python(source)

    def test_limits_are_enforced(self) -> None:
        with self.assertRaisesRegex(UnsupportedSource, "size"):
            parse_python("print(1)" + " " * 4096)
        with self.assertRaisesRegex(UnsupportedSource, "depth"):
            parse_python("print(" + "- " * 64 + "1)")
        self.assertEqual(parse_python("print(" + "+ " * 16 + "1)").value, 1)

    def test_maximum_size_adversaries_reject(self) -> None:
        cases = (
            "print(" + "-" * 4088 + "1)",
            "print(" + "+" * 4088 + "1)",
            "print(" + "1+" * 2044 + "1)",
            "print(" + "(" * 2044 + "1" + ")" * 2044 + ")",
            "print(0x" + "f" * 4087 + ")",
            "print(" + "9" * 4088 + "1)",
            " " * 4088 + "print(1)",
            'print("' + "😀" * 4087 + '")',
            "print([" + "0," * 2043 + "0])",
            "print(" + "x." * 2044 + "x)",
            'print("' + chr(0xD800) + '")',
        )
        for source in cases:
            with self.subTest(length=len(source), prefix=source[:15]):
                self.assertLessEqual(len(source), 4096)
                with self.assertRaises(UnsupportedSource):
                    parse_python(source)

    def test_generated_expressions_match_real_python(self) -> None:
        # Only synthetic, closed arithmetic fixtures built from this fixed grammar.
        rng = random.Random(1837)

        def expression(depth: int) -> str:
            if depth == 0 or rng.randrange(3) == 0:
                return str(rng.randrange(9))
            if rng.randrange(4) == 0:
                return rng.choice(("+", "-")) + "(" + expression(depth - 1) + ")"
            return (
                "("
                + expression(depth - 1)
                + rng.choice(("+", "-", "*"))
                + expression(depth - 1)
                + ")"
            )

        sources = ["print(" + expression(4) + ")" for _ in range(500)]
        observed = subprocess.run(
            [sys.executable, "-I", "-S", "-c", "\n".join(sources)],
            check=True,
            capture_output=True,
            timeout=10,
        )
        expected = "".join(f"{parse_python(source).value}\n" for source in sources).encode("ascii")
        self.assertEqual(observed.stderr, b"")
        self.assertEqual(observed.stdout, expected)

    def test_rejection_type_and_message(self) -> None:
        self.assertTrue(issubclass(UnsupportedSource, ValueError))
        with self.assertRaisesRegex(UnsupportedSource, "integer"):
            parse_python("print(True)")


if __name__ == "__main__":
    unittest.main()
