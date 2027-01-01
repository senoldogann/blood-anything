"""V2 Blood renderer structure, proof boundary and exact V1 preservation."""
import hashlib
import unittest
from unittest.mock import patch

from blood_anything import blood_ts_array_project_v2_emit as emitter
from blood_anything.blood_ts_array_project_emit import emit_blood_ts_array_project
from blood_anything.data_ir import (
    BOOL, Call, Function, I32, IsEmpty, Let, Lit, MembershipFilter, Program,
    Ref, StableDistinct, TsArrayDomain, Unsupported, VecConcat, VectorT,
)
from blood_anything.ts_array_project_v2_ir import check_ts_array_project_v2

V = VectorT(I32)
DOMAIN = TsArrayDomain(2, 32, 9999)


def difference():
    return Function((V, V), V, Let(Ref(1), MembershipFilter(Ref(0), Ref(2), False)))


def without_plan():
    return Program((difference(), Function((V, V), V, Call(0, (Ref(0), Ref(1))))), 1)


def subset_plan():
    return Program((difference(), Function((V, V), BOOL, IsEmpty(Call(0, (Ref(1), Ref(0)))))), 1)


def xor_plan():
    a, b = Ref(0), Ref(1)
    return Program((
        difference(),
        Function((V, V), V, Let(b, MembershipFilter(a, Ref(2), True))),
        Function((V, V), V, Call(3, (VecConcat(a, b),))),
        Function((V,), V, StableDistinct(a)),
        Function((V, V), V, Call(0, (Call(2, (a, b)), Call(1, (a, b))))),
    ), 4)


def boolean(body, arity=1):
    return Program((Function((V,) * arity, BOOL, body),), 0)


class ArrayProjectV2EmitterTests(unittest.TestCase):
    def test_vector_roots_delegate_exact_v1_bytes_and_original_xor_pin(self):
        for program, domain in (
            (without_plan(), DOMAIN),
            (xor_plan(), DOMAIN),
            (Program((Function((V,), V, StableDistinct(Ref(0))),), 0),
             TsArrayDomain(1, 0, 0)),
        ):
            with self.subTest(domain=domain, root=program.root):
                self.assertEqual(emitter.emit_blood_ts_array_project_v2(program, domain),
                                 emit_blood_ts_array_project(program, domain))
        old = emitter.emit_blood_ts_array_project_v2(xor_plan(), DOMAIN).encode("ascii")
        self.assertEqual(len(old), 4541)
        self.assertEqual(hashlib.sha256(old).hexdigest(),
                         "9467d2764becc52326bec4916558fa463b18da909a7d948232d466efee71a17e")

    def test_boolean_root_materializes_dependency_once_and_serializes_exact_bool(self):
        program = subset_plan()
        source = emitter.emit_blood_ts_array_project_v2(program, DOMAIN)
        self.assertEqual(emitter.emit_blood_ts_array_project_v2(program, DOMAIN), source)
        root = source.split("priv fn f1(", 1)[1].split("pub fn main()", 1)[0]
        self.assertIn("p0: Vec<i32>, p1: Vec<i32>) -> bool fails { std.NotFound }", root)
        materialization = "let v0: Vec<i32> = f0(p1, p0)?"
        self.assertIn(materialization, root)
        self.assertEqual(root.count("f0("), 1)
        self.assertLess(root.index(materialization), root.index("v0.len() == 0u64"))
        self.assertIn('if x { "true" } else { "false" }', source)
        self.assertIn(r'{\"schema\":\"bool\",\"value\":', source)
        self.assertNotIn(r'{\"schema\":{\"vector\":\"i32\"}', source)
        self.assertIn("let value = f1(a0, a1)?", source)
        self.assertIn('out.push("}\\n")', source)
        limit = check_ts_array_project_v2(program, DOMAIN).max_output_bytes
        self.assertIn(f"if out.len() > {limit}u64 {{ fail std.NotFound {{}} }}", source)
        self.assertIn("std.sys.Stdio.write_out(out)?", source)
        self.assertNotIn(".clone()", source)
        self.assertNotIn("priv fn m1_distinct(", source)
        self.assertNotIn("priv fn m1_concat(", source)

    def test_borrowed_and_nested_vector_operands_preserve_read_only_aliases(self):
        domain = TsArrayDomain(1, 32, 9999)
        borrowed = emitter.emit_blood_ts_array_project_v2(boolean(IsEmpty(Ref(0))), domain)
        root = borrowed.split("priv fn f0(", 1)[1].split("pub fn main()", 1)[0]
        self.assertIn("p0.len() == 0u64", root)
        self.assertNotIn("Vec.with_capacity", root)
        self.assertNotIn("let v0", root)
        self.assertNotIn("ARRAY_MAX_VECTOR", borrowed)
        nested = boolean(IsEmpty(Let(VecConcat(Ref(0), Ref(0)), StableDistinct(Ref(1)))))
        source = emitter.emit_blood_ts_array_project_v2(nested, domain)
        root = source.split("priv fn f0(", 1)[1].split("pub fn main()", 1)[0]
        call_a = "m1_concat(p0, p0)?"
        call_b = "m1_distinct(v0)?"
        self.assertEqual(root.count(call_a), 1)
        self.assertEqual(root.count(call_b), 1)
        self.assertLess(root.index(call_a), root.index(call_b))
        self.assertLess(root.index(call_b), root.index("v1.len() == 0u64"))
        self.assertNotIn(".clone()", source)

    def test_boolean_root_transport_is_bounded_and_all_helpers_use_qualified_indices(self):
        # Root need not be the last declaration; helper indices remain stable.
        program = Program((Function((V, V), BOOL, IsEmpty(Call(1, (Ref(0), Ref(1))))),
                           difference()), 0)
        source = emitter.emit_blood_ts_array_project_v2(program, DOMAIN)
        root = source.split("priv fn f0(", 1)[1].split("priv fn f1(", 1)[0]
        self.assertIn("let v0: Vec<i32> = f1(p0, p1)?", root)
        self.assertIn("v0.len() == 0u64", root)
        self.assertIn("let value = f0(a0, a1)?", source)
        self.assertIn("if argv.len() > 66u64 { return m1_refused()? }", source)
        self.assertIn("let .Some(a0) = m1_parse_vector(argv, mut cursor, 32i32, 9999i32)", source)
        self.assertIn("let .Some(a1) = m1_parse_vector(argv, mut cursor, 32i32, 9999i32)", source)
        self.assertIn("if cursor != argv.len() { return m1_refused()? }", source)
        self.assertIn("if length > argv.len() - cursor", source)
        self.assertIn("outside declared array-project transport\\n", source)
        self.assertIn("verified IR invariant violated\\n", source)
        self.assertNotEqual(source, emitter.emit_blood_ts_array_project_v2(subset_plan(), DOMAIN))

    def test_full_v2_proof_precedes_delegation_or_rendering(self):
        for program in (without_plan(), subset_plan()):
            with self.subTest(result=program.functions[program.root].result):
                with patch.object(emitter, "_prove_ts_array_project_v2",
                                  side_effect=Unsupported("proof rejected")) as prove, \
                     patch.object(emitter, "emit_blood_ts_array_project") as delegate, \
                     patch.object(emitter, "_ArrayRenderer") as render:
                    with self.assertRaisesRegex(Unsupported, "proof rejected"):
                        emitter.emit_blood_ts_array_project_v2(program, DOMAIN)
                    prove.assert_called_once_with(program, DOMAIN)
                    delegate.assert_not_called()
                    render.assert_not_called()

    def test_unadmitted_boolean_programs_and_domains_refused(self):
        helper_bool = Function((V,), BOOL, IsEmpty(Ref(0)))
        cases = (
            (boolean(Lit(True)), TsArrayDomain(1, 32, 9999)),
            (boolean(IsEmpty(Lit(0))), TsArrayDomain(1, 32, 9999)),
            (boolean(IsEmpty(Ref(True))), TsArrayDomain(1, 32, 9999)),
            (boolean(IsEmpty(Ref(1))), TsArrayDomain(1, 32, 9999)),
            (Program((helper_bool, Function((V,), BOOL, Call(0, (Ref(0),)))), 1),
             TsArrayDomain(1, 32, 9999)),
            (boolean(IsEmpty(VecConcat(VecConcat(Ref(0), Ref(0)), Ref(0)))),
             TsArrayDomain(1, 32, 9999)),
            (subset_plan(), TsArrayDomain(1, 32, 9999)),
            (subset_plan(), TsArrayDomain(2, 33, 9999)),
            (subset_plan(), TsArrayDomain(True, 32, 9999)),
            (subset_plan(), TsArrayDomain(2, 32, 10000)),
        )
        with patch.object(emitter, "_ArrayRenderer") as render, \
             patch.object(emitter, "emit_blood_ts_array_project") as delegate:
            for program, domain in cases:
                with self.subTest(program=program, domain=domain), self.assertRaises(Unsupported):
                    emitter.emit_blood_ts_array_project_v2(program, domain)
            render.assert_not_called()
            delegate.assert_not_called()
