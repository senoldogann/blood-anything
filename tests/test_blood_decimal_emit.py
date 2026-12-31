"""The bounded 0..9999 decimal parser is shared, not triplicated per emitter."""

import unittest

from blood_anything.blood_argv_emit import emit_blood_argv
from blood_anything.blood_block_emit import emit_blood_block
from blood_anything.blood_data_emit import _HELPERS, emit_blood_data
from blood_anything.blood_decimal_emit import PARSE_ARG
from blood_anything.block_ir import Arg, Domain, Print as BlockPrint, Program as BlockProgram
from blood_anything.data_ir import I32, Function, Program as DataProgram, Ref
from blood_anything.python_argv import ArgvProgram, Print, Variable


class BloodDecimalEmitTests(unittest.TestCase):
    def test_parse_arg_is_the_single_bounded_decimal_parser(self):
        self.assertEqual(PARSE_ARG.count("priv fn parse_arg(raw: str) -> Option<i32> {"), 1)
        self.assertIn("if raw.len() < 1 || raw.len() > 4 { return .None }", PARSE_ARG)
        self.assertIn("let c = std.text.byte(raw, i)", PARSE_ARG)
        self.assertIn("if c < '0' || c > '9' { return .None }", PARSE_ARG)
        self.assertIn("n = n * 10 + (c - '0').to_i32()", PARSE_ARG)

    def test_argv_block_and_data_emitters_embed_it_exactly_once(self):
        sources = (
            emit_blood_argv(ArgvProgram("usage", 2, "invalid", 3, Print(Variable()))),
            emit_blood_block(BlockProgram(Domain(1, 9999), (), 0, (BlockPrint(Arg(0)),))),
            emit_blood_data(DataProgram((Function((I32,), I32, Ref(0)),), 0), ((0, 9999),)),
        )
        for source in sources:
            with self.subTest(source=source[:40]):
                self.assertEqual(source.count(PARSE_ARG), 1)
                self.assertIn("parse_arg(argv[0])", source)
                self.assertNotIn("parse_decimal4", source)
                self.assertNotIn("priv fn decimal(", source)

    def test_data_helpers_keep_parse_arg_for_schema_state_and_ts_importers(self):
        self.assertTrue(_HELPERS.startswith("\n" + PARSE_ARG + "\n"))
        self.assertEqual(_HELPERS.count(PARSE_ARG), 1)


if __name__ == "__main__":
    unittest.main()
