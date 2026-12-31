"""The argv emitter uses typed nodes and has a real, independent native lane."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from blood_anything.blood_argv_emit import emit_blood_argv
from blood_anything.python_argv import (
    ArgvProgram, Binary, Branch, IntLiteral, Print, Unary, Variable,
)


USAGE = "".join(chr(n) for n in range(32, 112))
INVALID = 'quote " backslash \\ dollars $$$ ${migrant.main()} '
PROGRAM = ArgvProgram(
    usage_message=USAGE,
    usage_exit=2,
    invalid_message=INVALID,
    invalid_exit=3,
    body=Branch(
        operator="<",
        left=Variable(),
        right=IntLiteral(10),
        when_true=Print(Binary("-", IntLiteral(2147483647), Variable())),
        when_false=Branch(
            operator="==",
            left=Variable(),
            right=IntLiteral(9999),
            when_true=Print(Binary("-", Unary("-", IntLiteral(2147483647)), IntLiteral(1))),
            when_false=Print(Unary("-", Binary("+", Binary("*", Variable(), IntLiteral(2)), Unary("+", IntLiteral(1))))),
        ),
    ),
)


class BloodArgvEmitterTests(unittest.TestCase):
    def test_typed_output_and_escaping(self):
        code = emit_blood_argv(PROGRAM)
        self.assertIn("namespace migrant\n", code)
        self.assertIn("std.os.args()", code)
        self.assertIn("argv.len() != 1", code)
        self.assertIn("raw.len() < 1 || raw.len() > 4", code)
        self.assertIn("std.text.byte(raw, i)", code)
        self.assertIn('if (n < 10i32) {', code)
        self.assertIn('std.sys.Stdio.write_out("${(2147483647i32 - n)}\\n")?', code)
        self.assertIn('std.sys.Stdio.write_err_bytes("quote \\" backslash \\\\ dollars $$$$$$ $${migrant.main()} \\n")?', code)
        self.assertEqual(code, emit_blood_argv(PROGRAM))

    def test_rejects_operator_injection_and_invalid_literals(self):
        for statement in (
            Print(Binary("+ n} fn injection() {", Variable(), IntLiteral(1))),
            Print(Binary("/", Variable(), IntLiteral(1))),
            Print(Unary("*", Variable())),
            Print(IntLiteral(True)),
            Print(IntLiteral(2147483648)),
            Print(IntLiteral(-2147483649)),
            Branch("||", Variable(), IntLiteral(1), Print(IntLiteral(1)), Print(IntLiteral(0))),
        ):
            with self.subTest(statement=statement), self.assertRaises(ValueError):
                emit_blood_argv(ArgvProgram("usage", 2, "invalid", 3, statement))

    def test_rejects_non_ascii_messages_and_invalid_exits(self):
        for message, exit_code in (("oops\nnext", 2), ("ç", 2), ("x" * 81, 2), ("", 0), ("", 126), ("", True)):
            with self.subTest(message=message, exit_code=exit_code), self.assertRaises(ValueError):
                emit_blood_argv(ArgvProgram(message, exit_code, "invalid", 3, Print(Variable())))

    @unittest.skipUnless(os.environ.get("BLOOD_ANYTHING_REAL_COMPILER"), "real Blood verification not run")
    def test_native_argv_bytes_branches_extrema_and_escapes(self):
        compiler = os.environ["BLOOD_ANYTHING_REAL_COMPILER"]
        with tempfile.TemporaryDirectory() as work:
            project = Path(work)
            (project / "package.blood").write_text(
                'Package { name: "migrant", version: "0.1.0", entry: "migrant.main" }\n', encoding="utf-8"
            )
            (project / "main.blood").write_text(emit_blood_argv(PROGRAM), encoding="utf-8")
            native = project / ("migrant.exe" if os.name == "nt" else "migrant")
            built = subprocess.run(
                [compiler, "build", "migrant.main", "-o", str(native), "--offline"],
                cwd=project, capture_output=True, timeout=90, check=False,
            )
            self.assertEqual(built.returncode, 0, (built.stdout, built.stderr))
            cases = [
                ((), 2, b"", (USAGE + "\n").encode("ascii")),
                (("1", "2"), 2, b"", (USAGE + "\n").encode("ascii")),
                (("0000",), 0, b"2147483647\n", b""),
                (("0009",), 0, b"2147483638\n", b""),
                (("10",), 0, b"-21\n", b""),
                (("9998",), 0, b"-19997\n", b""),
                (("9999",), 0, b"-2147483648\n", b""),
            ]
            for invalid in ("", "+1", "-1", " 1", "1 ", "1_0", "1.0", "00000", "9" * 64, "a", "$", "１"):
                cases.append(((invalid,), 3, b"", (INVALID + "\n").encode("ascii")))
            for args, status, stdout, stderr in cases:
                with self.subTest(args=args):
                    result = subprocess.run(
                        [str(native), *args], cwd=project, env={"PATH": "", "LC_ALL": "C"},
                        capture_output=True, timeout=5, check=False,
                    )
                    self.assertEqual((result.returncode, result.stdout, result.stderr), (status, stdout, stderr))
