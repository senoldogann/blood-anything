"""Blood source is generated from closed arithmetic, never executable host syntax."""

import unittest

from blood_anything.blood_emit import emit_blood


class BloodEmitterTests(unittest.TestCase):
    def test_preserves_expression_and_explicit_integer_width(self):
        source = emit_blood("((0 - 2147483647) - 1)")
        self.assertIn("namespace migrant\n", source)
        self.assertIn("fn value() -> i32", source)
        self.assertIn("((0 - 2147483647) - 1)", source)
        self.assertIn('std.sys.Stdio.write_out("${value()}\\n")?', source)

    def test_rejects_non_ir_content(self):
        for source in ("", "0} fn other() {0", "1\n2", "1 / 2", "１", "${secret}"):
            with self.subTest(source=source), self.assertRaises(ValueError):
                emit_blood(source)
