"""Direct proof-directed rendering checks, independent of the TS parser."""

import unittest
from blood_anything.blood_ts_data_emit import emit_blood_ts_data
from blood_anything.data_ir import (
    I32, Call, Fold, Function, I32Binary, Lit, Program, Ref, TsDomain, Unsupported, VectorT,
)


class BloodTsDataEmitterTests(unittest.TestCase):
    def test_generic_fold_and_helper_emission_is_deterministic_and_value_sensitive(self):
        def plan(operator):
            helper = Function((I32,), I32, I32Binary(operator, Ref(0), Ref(0)))
            root = Function((VectorT(I32),), I32,
                            Fold(Ref(0), Lit(0), I32Binary("+", Ref(1), Call(0, (Ref(2),)))))
            return Program((helper, root), 1)
        domain = TsDomain(None, 1000, 64)
        squared = emit_blood_ts_data(plan("*"), domain)
        doubled = emit_blood_ts_data(plan("+"), domain)
        self.assertEqual(squared, emit_blood_ts_data(plan("*"), domain))
        self.assertNotEqual(squared, doubled)
        self.assertIn("for ", squared)
        self.assertIn("f0(", squared)
        self.assertIn("f1(values)?", squared)
        self.assertIn("argv.len() > 64u64", squared)
        self.assertIn("value > 1000i32", squared)
        self.assertIn("std.sys.Stdio.write_out(out)?", squared)
        self.assertNotIn("argparse", squared)

    def test_direct_invalid_domain_or_ir_is_rejected_before_rendering(self):
        bad = (
            (Program((Function((), I32, Lit(-1)),), 0), TsDomain(0, 0)),
            (Program((Function((I32,), I32, I32Binary("+", Ref(0), Lit(2147483647))),), 0),
             TsDomain(1, 1)),
            (Program((Function((VectorT(I32),), I32,
                               Fold(Ref(0), Lit(0), I32Binary("+", Ref(1), Ref(2)))),), 0),
             TsDomain(None, 9999, 65)),
        )
        for program, domain in bad:
            with self.subTest(program=program, domain=domain), self.assertRaises(Unsupported):
                emit_blood_ts_data(program, domain)

    def test_empty_vector_and_scalar_transport_are_distinct(self):
        vector = Program((Function((VectorT(I32),), I32,
                                   Fold(Ref(0), Lit(0), I32Binary("+", Ref(1), Ref(2)))),), 0)
        scalar = Program((Function((I32,), I32, Ref(0)),), 0)
        a = emit_blood_ts_data(vector, TsDomain(None, 7, 0))
        b = emit_blood_ts_data(scalar, TsDomain(1, 7))
        self.assertIn("argv.len() > 0u64", a)
        self.assertIn("let values: Vec<i32> = []", a)
        self.assertIn("f0(values)?", a)
        self.assertIn("argv.len() != 1u64", b)
        self.assertNotIn("let values: Vec<i32> = []", b)
        self.assertNotIn("f0(values)?", b)
