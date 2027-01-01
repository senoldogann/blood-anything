"""V2 typed array-project proof and independent gold, without source execution."""

from itertools import product
import json
import unittest
from unittest.mock import patch

from blood_anything import data_ir as ir
from blood_anything import ts_array_project_v2_ir as v2
from blood_anything.blood_ts_array_project_emit import emit_blood_ts_array_project

V = ir.VectorT(ir.I32)
A, B = ir.Ref(0), ir.Ref(1)


def function(body, result=V, arity=2):
    return ir.Function((V,) * arity, result, body)


def one(body, result=V, arity=2):
    return ir.Program((function(body, result, arity),), 0)


def compositions():
    # A pure set snapshot is captured before filtering. The enclosing functions
    # consume a packed vector or test the returned vector's emptiness.
    helper = function(ir.Let(B, ir.MembershipFilter(A, ir.Ref(2), False)))
    packed = ir.Program((helper, function(ir.Call(0, (A, B)))), 1)
    emptiness = ir.Program((helper, function(ir.IsEmpty(ir.Call(0, (B, A))), ir.BOOL)), 1)
    operand = ir.Program((helper, function(ir.Call(0, (B, A)))), 1)
    return packed, emptiness, operand


def argv(*vectors):
    return tuple(token for items in vectors
                 for token in (str(len(items)), *(str(x) for x in items)))


def wire(kind, value):
    return (json.dumps({"schema": ir.type_schema(kind), "value": value},
                       ensure_ascii=True, separators=(",", ":")) + "\n").encode("ascii")


class TsArrayProjectV2ProofTests(unittest.TestCase):
    def admitted(self, program, domain):
        try:
            return v2._admit_ts_array_case_argv_v2(program, domain)
        except ir.Unsupported as exc:
            self.fail(f"valid V2 proof was refused: {exc}")

    def test_fixed_upstream_derived_golds_and_exact_bool_wire(self):
        packed, emptiness, _ = compositions()
        d = ir.TsArrayDomain(2, 32, 9999)
        for program, left, right, expected in (
            (packed, [], [1, 2, 3], []),
            (packed, [1, 2, 3], [], [1, 2, 3]),
            (packed, [1, 2, 3, 4, 5], [2, 4], [1, 3, 5]),
            (packed, [1, 2, 3], [4, 5], [1, 2, 3]),
            (emptiness, [1, 2, 3, 4], [1, 3], True),
            (emptiness, [1, 2, 3, 4], [1, 5], False),
        ):
            with self.subTest(expected=expected, left=left, right=right):
                certificate, _ = self.admitted(program, d)
                observed = v2.predict_ts_array_project_v2(program, d, argv(left, right))
                self.assertIs(type(observed), type(expected))
                self.assertEqual(observed, expected)
                self.assertLessEqual(len(wire(program.functions[program.root].result, observed)),
                                     certificate.max_output_bytes)
        self.assertEqual(wire(ir.BOOL, True), b'{"schema":"bool","value":true}\n')
        self.assertEqual(wire(ir.BOOL, False), b'{"schema":"bool","value":false}\n')

    def test_two_compositions_exhaustive_independent_oracle(self):
        packed, emptiness, _ = compositions()
        domain = ir.TsArrayDomain(2, 4, 2)
        programs = (packed, emptiness)
        proof = [self.admitted(p, domain) for p in programs]
        runtimes = [ir._ArrayProjectRuntime(p) for p in programs]
        universe = [p for n in range(5) for p in product(range(3), repeat=n)]
        self.assertEqual(len(universe), 121)
        count = 0
        for a in universe:
            for b in universe:
                expected = ([item for item in a if all(item != key for key in b)],
                            all(any(item == key for key in a) for item in b))
                for i, program in enumerate(programs):
                    cert, validate = proof[i]
                    observed = runtimes[i].expression(program.functions[program.root].body,
                                                       validate(argv(a, b)))
                    self.assertIs(type(observed), type(expected[i]))
                    self.assertEqual(observed, expected[i])
                    self.assertLessEqual(len(wire(program.functions[program.root].result, observed)),
                                         cert.max_output_bytes)
                    count += 1
        self.assertEqual(count, 29282)

    def test_bool_proof_charges_operand_then_scalar_without_vector_wire_requirement(self):
        _, emptiness, operand = compositions()
        d = ir.TsArrayDomain(2, 32, 9999)
        cert, _ = self.admitted(emptiness, d)
        vector_cert = ir.check_ts_array_project(operand, d)
        self.assertIs(type(cert), ir.TsArrayCertificate)
        self.assertEqual(cert.max_work, vector_cert.max_work + 2)
        self.assertEqual(cert.max_materialized_cells, vector_cert.max_materialized_cells + 1)
        self.assertEqual(cert.max_result_cells, 1)
        self.assertEqual(cert.max_output_bytes, len(wire(ir.BOOL, False)))
        # Only the actual returned boolean gets a wire bound; a vector used
        # internally must still be materialized and charged, not serialized.
        with patch.object(ir, "MAX_OUTPUT_BYTES", cert.max_output_bytes):
            self.assertEqual(v2.check_ts_array_project_v2(emptiness, d), cert)
            with self.assertRaisesRegex(ir.Unsupported, "output"):
                ir.check_ts_array_project(operand, d)
        for name, limit, error in (
            ("MAX_VALUE_CELLS", cert.max_materialized_cells, "materializ"),
            ("MAX_WORK", cert.max_work, "work"),
            ("MAX_OUTPUT_BYTES", cert.max_output_bytes, "output"),
        ):
            with self.subTest(bound=name):
                with patch.object(ir, name, limit):
                    self.assertEqual(v2.check_ts_array_project_v2(emptiness, d), cert)
                with patch.object(ir, name, limit - 1), self.assertRaisesRegex(ir.Unsupported, error):
                    v2.check_ts_array_project_v2(emptiness, d)
        direct = one(ir.IsEmpty(A), ir.BOOL, 1)
        with patch.object(ir, "MAX_VISITS", 1), self.assertRaisesRegex(ir.Unsupported, "analysis work"):
            v2.check_ts_array_project_v2(direct, ir.TsArrayDomain(1, 1, 1))
        oversized = one(ir.IsEmpty(ir.VecConcat(ir.VecConcat(A, B), A)), ir.BOOL)
        with self.assertRaisesRegex(ir.Unsupported, "vector length"):
            v2.check_ts_array_project_v2(oversized, d)

    def test_empty_fact_and_borrowed_operand_are_allowed_but_not_escaped(self):
        direct = one(ir.IsEmpty(A), ir.BOOL, 1)
        zero = ir.TsArrayDomain(1, 0, 0)
        cert, validate = self.admitted(direct, zero)
        self.assertEqual(validate(("0000",)), ((),))
        self.assertEqual(cert.max_output_bytes, len(wire(ir.BOOL, True)))
        self.assertIs(v2.predict_ts_array_project_v2(direct, zero, ("0",)), True)
        self.assertIs(v2.predict_ts_array_project_v2(direct, ir.TsArrayDomain(1, 1, 0),
                                                    ("1", "0")), False)
        _, emptiness, _ = compositions()
        packed, _, _ = compositions()
        for p in (packed, emptiness):
            self.admitted(p, ir.TsArrayDomain(2, 32, 9999))
            shared = [2, 1, 2]
            result = ir._ArrayProjectRuntime(p).expression(p.functions[p.root].body, (shared, shared))
            self.assertEqual(shared, [2, 1, 2])
            if p is packed:
                self.assertEqual(result, [])
                self.assertIsNot(result, shared)
            else:
                self.assertIs(result, True)

    def test_maximum_domain_asymmetry_preserves_duplicates_and_input_order(self):
        packed, subset, _ = compositions()
        d = ir.TsArrayDomain(2, 32, 9999)
        left = tuple(range(32))
        right = tuple(range(9968, 10000))
        same = (9999,) * 32
        for program, a, b, expected in (
            (packed, left, right, list(left)),
            (packed, same, (), list(same)),
            (packed, same, same, []),
            (subset, left, right, False),
            (subset, left, (), True),
            (subset, (), left, False),
            (subset, same, (9999,), True),
            (subset, (9999,), same, True),
        ):
            with self.subTest(expected=expected, left=len(a), right=len(b)):
                cert, _ = self.admitted(program, d)
                value = v2.predict_ts_array_project_v2(program, d, argv(a, b))
                self.assertIs(type(value), type(expected))
                self.assertEqual(value, expected)
                self.assertLessEqual(len(wire(program.functions[program.root].result, value)),
                                     cert.max_output_bytes)

    def test_transport_refusals_and_transaction_local_immutable_domain(self):
        packed, subset, _ = compositions()
        for p in (packed, subset):
            d = ir.TsArrayDomain(2, 2, 3)
            cert, validate = self.admitted(p, d)
            self.assertEqual(cert, v2.check_ts_array_project_v2(p, d))
            self.assertEqual(validate(("0001", "0003", "0")), ((3,), ()))
            # Mutation of even a frozen domain object by a hostile direct
            # caller cannot broaden the already-proved private validator.
            object.__setattr__(d, "max_vector_length", 32)
            object.__setattr__(d, "max_arg_value", 9999)
            bad = ((), ("0",), ("0", "0", "0"), ("1", "3"), ("3", "0", "1", "2", "0"),
                   ("1", "4", "0"), ("0", "1", "-0"), ("0", "1", "+0"),
                   ("0", "1", "00000"), ("0", "1", "\u0660"), ("0", "1", ""),
                   ("0", "1", "0 "), (0, "0"), (True, "0"), ["0", "0"],
                   ("0",) * 67)
            for args in bad:
                with self.subTest(args=args), self.assertRaises(ir.Unsupported):
                    validate(args)
            self.assertEqual(validate(("0", "0")), ((), ()))
            for domain in (ir.TsArrayDomain(True, 2, 3), ir.TsArrayDomain(2, True, 3),
                           ir.TsArrayDomain(2, 2, True), ir.TsArrayDomain(1, 2, 3),
                           ir.TsArrayDomain(2, -1, 3), ir.TsArrayDomain(2, 33, 3),
                           ir.TsArrayDomain(2, 2, 10000), (2, 2, 3)):
                with self.subTest(domain=domain), self.assertRaises(ir.Unsupported):
                    v2.check_ts_array_project_v2(p, domain)

    def test_bool_root_shape_rejects_other_nodes_helpers_and_borrowed_returns(self):
        bool_direct = function(ir.IsEmpty(A), ir.BOOL)
        vector_borrow = function(A)
        unknown = function(ir.IsEmpty(ir.Call(1, (A, B))), ir.BOOL)
        invalid = (
            one(ir.Lit(True), ir.BOOL),
            one(ir.Nonzero(ir.Lit(1)), ir.BOOL),
            one(ir.IsEmpty(ir.Rows(ir.I32, (ir.Lit(1),))), ir.BOOL),
            one(ir.IsEmpty(ir.Let(ir.Lit(0), A)), ir.BOOL),
            one(ir.IsEmpty(ir.MembershipFilter(A, B, 1)), ir.BOOL),
            one(ir.Let(ir.IsEmpty(A), ir.Ref(2)), ir.BOOL),
            one(ir.IsEmpty(ir.StableDistinct(A)), V),
            ir.Program((bool_direct, function(ir.Call(0, (A, B)), ir.BOOL)), 1),
            ir.Program((vector_borrow, function(ir.IsEmpty(ir.Call(0, (A, B))), ir.BOOL)), 1),
            ir.Program((function(ir.StableDistinct(A)), bool_direct), 1),
            ir.Program((unknown,), 0),
            ir.Program((function(ir.IsEmpty(A), ir.BOOL),), True),
            ir.Program((ir.Function((ir.I32,), ir.BOOL, ir.IsEmpty(ir.Rows(ir.I32, (ir.Ref(0),)))),), 0),
        )
        for program in invalid:
            with self.subTest(program=program), self.assertRaises(ir.Unsupported):
                v2.check_ts_array_project_v2(program, ir.TsArrayDomain(2, 32, 9999))

    def test_v1_bool_array_project_gate_refuses_and_vector_output_remains_exact(self):
        packed, subset, _ = compositions()
        distinct = one(ir.StableDistinct(A), V, 1)
        common = one(ir.MembershipFilter(A, B, True))
        union = ir.Program((function(ir.StableDistinct(A), V, 1),
                            function(ir.Call(0, (ir.VecConcat(A, B),)))), 1)
        for p in (packed, distinct, common, union):
            d = ir.TsArrayDomain(len(p.functions[p.root].parameters), 32, 9999)
            before = emit_blood_ts_array_project(p, d).encode("ascii")
            old_shape, old_cert = ir._prove_ts_array_project(p, d)
            new_shape, new_cert = v2._prove_ts_array_project_v2(p, d)
            self.assertEqual(old_cert, new_cert)
            self.assertEqual(old_shape.sorts, new_shape.sorts)
            self.assertEqual(old_shape.edges, new_shape.edges)
            after = emit_blood_ts_array_project(p, d).encode("ascii")
            self.assertEqual(before, after)
        d = ir.TsArrayDomain(2, 32, 9999)
        for old in (lambda: ir.check_ts_array_project(subset, d),
                    lambda: ir.validate_ts_array_project_argv(subset, d, ("0", "0")),
                    lambda: ir.predict_ts_array_project(subset, d, ("0", "0")),
                    lambda: emit_blood_ts_array_project(subset, d)):
            with self.assertRaises(ir.Unsupported):
                old()
        self.admitted(subset, d)
        self.assertIs(v2.predict_ts_array_project_v2(subset, d, ("0", "0")), True)


if __name__ == "__main__":
    unittest.main()
