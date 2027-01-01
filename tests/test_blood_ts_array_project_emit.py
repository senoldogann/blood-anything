"""M1 emitter structure/refusal tests; no Blood execution implied."""
import unittest
from unittest.mock import patch

from blood_anything import blood_ts_array_project_emit as emitter
from blood_anything.data_ir import (
    Call, Function, I32, Let, Lit, MembershipFilter, Program, Ref,
    StableDistinct, TsArrayDomain, Unsupported, VecConcat, VectorT,
)

V = VectorT(I32)


def one(body, arity=1):
    return Program((Function((V,) * arity, V, body),), 0)


class ArrayProjectEmitterTests(unittest.TestCase):
    def test_dependency_calls_materialized_once_left_to_right_no_input_clones(self):
        difference = Function((V, V), V, MembershipFilter(Ref(0), Ref(1), False))
        union = Function((V, V), V, StableDistinct(VecConcat(Ref(0), Ref(1))))
        xor = Function((V, V), V, Let(Call(0, (Ref(0), Ref(1))),
                                   Let(Call(0, (Ref(1), Ref(0))),
                                       Call(1, (Ref(2), Ref(3))))))
        program = Program((difference, union, xor), 2)
        domain = TsArrayDomain(2, 32, 9999)
        result = emitter.emit_blood_ts_array_project(program, domain)
        self.assertEqual(result, emitter.emit_blood_ts_array_project(program, domain))
        self.assertIn("let v0: Vec<i32> = f0(p0, p1)?", result)
        self.assertIn("let v1: Vec<i32> = f0(p1, p0)?", result)
        self.assertIn("let v2: Vec<i32> = f1(v0, v1)?", result)
        root = result.split("priv fn f2(", 1)[1].split("pub fn main()", 1)[0]
        self.assertLess(root.index("f0(p0, p1)?"), root.index("f0(p1, p0)?"))
        self.assertLess(root.index("f0(p1, p0)?"), root.index("f1(v0, v1)?"))
        self.assertEqual(root.count("f0("), 2)
        self.assertEqual(root.count("f1("), 1)
        self.assertNotIn(".clone()", result)
        self.assertNotIn(".retain(", result)
        self.assertNotIn(".sort(", result)
        self.assertNotIn(".dedup(", result)

    def test_concat_checks_sum_before_reserving_and_keeps_alias_inputs_untouched(self):
        result = emitter.emit_blood_ts_array_project(
            one(Let(VecConcat(Ref(0), Ref(0)), Ref(1))), TsArrayDomain(1, 32, 9999))
        self.assertIn("priv fn m1_concat(", result)
        self.assertIn("priv fn f0(", result)
        h = result.split("priv fn m1_concat(", 1)[1].split("priv fn f0(", 1)[0]
        cost = "if right_len > ARRAY_MAX_VECTOR - left_len"
        self.assertLess(h.index("if left_len > ARRAY_MAX_VECTOR"), h.index(cost))
        self.assertLess(h.index(cost), h.index("Vec.with_capacity<i32>(left_len + right_len)"))
        self.assertLess(h.index("out.append_copy(left)"), h.index("out.append_copy(right)"))
        self.assertIn("m1_concat(p0, p0)?", result)
        self.assertNotIn("p0.clone()", result)
        self.assertNotIn("priv fn m1_distinct(", result)
        self.assertNotIn("priv fn m1_filter_present(", result)
        self.assertNotIn("priv fn m1_filter_absent(", result)

    def test_distinct_and_filters_keep_iteration_order_and_use_fresh_vectors(self):
        for body, arity, used, predicate in (
                (StableDistinct(Ref(0)), 1, "m1_distinct", "if !out.contains(x) { out.push(x) }"),
                (MembershipFilter(Ref(0), Ref(1), True), 2, "m1_filter_present", "if keys.contains(x) { out.push(x) }"),
                (MembershipFilter(Ref(0), Ref(1), False), 2, "m1_filter_absent", "if !keys.contains(x) { out.push(x) }")):
            with self.subTest(helper=used):
                result = emitter.emit_blood_ts_array_project(one(body, arity), TsArrayDomain(arity, 32, 9999))
                self.assertIn(f"priv fn {used}(", result)
                self.assertIn("Vec.with_capacity<i32>(values.len())", result)
                self.assertIn("for x in values {", result)
                self.assertIn(predicate, result)
                self.assertNotIn("BitSet", result)
                self.assertNotIn("Set<i32>", result)
                self.assertNotIn(".clone()", result)

    def test_exact_prefix_token_cap_and_wire_and_trailing_refusal(self):
        result = emitter.emit_blood_ts_array_project(
            one(MembershipFilter(Ref(0), Ref(1), True), 2), TsArrayDomain(2, 32, 9999))
        self.assertIn("if argv.len() > 66u64 { return m1_refused()? }", result)
        self.assertIn("let .Some(a0) = m1_parse_vector(argv, mut cursor, 32i32, 9999i32)", result)
        self.assertIn("let .Some(a1) = m1_parse_vector(argv, mut cursor, 32i32, 9999i32)", result)
        self.assertIn("if cursor != argv.len() { return m1_refused()? }", result)
        self.assertIn("if length > argv.len() - cursor", result)
        self.assertIn("if count < 0i32 || count > max_length", result)
        self.assertIn("if value < 0i32 || value > maximum", result)
        self.assertIn("outside declared array-project transport\\n", result)
        self.assertIn('{\\"schema\\":{\\"vector\\":\\"i32\\"},\\"value\\":', result)
        self.assertIn('out.push("}\\n")', result)
        self.assertIn("std.sys.Stdio.write_out(out)?", result)
        self.assertIn("verified IR invariant violated\\n", result)
        self.assertIn("127", result)

    def test_proof_is_recomputed_before_any_rendering(self):
        program = one(StableDistinct(Ref(0)))
        domain = TsArrayDomain(1, 32, 9999)
        with patch.object(emitter, "_prove_ts_array_project", side_effect=Unsupported("proof rejected")) as prove:
            with self.assertRaisesRegex(Unsupported, "proof rejected"):
                emitter.emit_blood_ts_array_project(program, domain)
            prove.assert_called_once_with(program, domain)

    def test_unproved_or_malformed_program_and_domain_refused(self):
        cases = (
            (one(Ref(0)), TsArrayDomain(1, 32, 9999)),
            (one(Let(Ref(0), Ref(1))), TsArrayDomain(1, 32, 9999)),
            (one(StableDistinct(Ref(True))), TsArrayDomain(1, 32, 9999)),
            (one(MembershipFilter(Ref(0), Ref(1), 1), 2), TsArrayDomain(2, 32, 9999)),
            (one(Call(-1, (Ref(0),))), TsArrayDomain(1, 32, 9999)),
            (one(Lit(0)), TsArrayDomain(1, 32, 9999)),
            (one(VecConcat(VecConcat(Ref(0), Ref(0)), Ref(0))), TsArrayDomain(1, 32, 9999)),
            (one(StableDistinct(Ref(0))), TsArrayDomain(1, 33, 9999)),
            (one(StableDistinct(Ref(0))), TsArrayDomain(True, 32, 9999)),
        )
        for program, domain in cases:
            with self.subTest(program=program, domain=domain), self.assertRaises(Unsupported):
                emitter.emit_blood_ts_array_project(program, domain)


if __name__ == "__main__":
    unittest.main()
