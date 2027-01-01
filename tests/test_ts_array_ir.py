"""Independent bounded-array-project IR contract, no upstream source execution."""

from itertools import product
import json
import unittest
from unittest.mock import patch

from blood_anything import data_ir as ir


V = ir.VectorT(ir.I32)


def one(body, arity=1):
    return ir.Program((ir.Function((V,) * arity, V, body),), 0)


def compose():
    """Five reusable checked IR compositions; no source-name dispatcher."""
    a, b = ir.Ref(0), ir.Ref(1)
    distinct = ir.Function((V,), V, ir.StableDistinct(a))
    only_left = ir.Function((V, V), V, ir.MembershipFilter(a, b, False))
    common = ir.Function((V, V), V, ir.MembershipFilter(a, b, True))
    combined = ir.Function((V, V), V, ir.Call(0, (ir.VecConcat(a, b),)))
    symmetric = ir.Function((V, V), V, ir.Call(1, (ir.Call(3, (a, b)), ir.Call(2, (a, b)))))
    return (
        ir.Program((distinct,), 0),
        ir.Program((only_left,), 0),
        ir.Program((common,), 0),
        ir.Program((distinct, combined), 1),
        ir.Program((distinct, only_left, common, combined, symmetric), 4),
    )


def argv(*vectors):
    return tuple(token for vector in vectors for token in (str(len(vector)), *(str(x) for x in vector)))


def first_occurrences(values):
    return [x for i, x in enumerate(values) if all(values[j] != x for j in range(i))]


def occurs(value, values):
    return sum(int(value == candidate) for candidate in values) > 0


def independent(a, b):
    joined = tuple(a) + tuple(b)
    return (
        [x for x in a if not occurs(x, b)],
        [x for x in a if occurs(x, b)],
        first_occurrences(joined),
        [x for i, x in enumerate(joined)
         if occurs(x, a) != occurs(x, b) and all(joined[j] != x for j in range(i))],
    )


class TsArrayProjectProofTests(unittest.TestCase):
    def setUp(self):
        required = ("VecConcat", "StableDistinct", "MembershipFilter", "TsArrayDomain",
                    "TsArrayCertificate", "check_ts_array_project", "validate_ts_array_project_argv",
                    "_admit_ts_array_case_argv", "predict_ts_array_project", "_prove_ts_array_project",
                    "_ArrayProjectRuntime")
        self.assertEqual([name for name in required if not hasattr(ir, name)], [],
                         "bounded-array-project IR API is incomplete")

    def test_exact_prefix_transport_including_empty_and_leading_zeroes(self):
        uniq, _, _, union, _ = compose()
        self.assertEqual(ir.validate_ts_array_project_argv(uniq, ir.TsArrayDomain(1, 0, 0), ("0",)), ((),))
        self.assertEqual(ir.predict_ts_array_project(uniq, ir.TsArrayDomain(1, 0, 0), ("0000",)), [])
        d = ir.TsArrayDomain(2, 4, 9999)
        self.assertEqual(ir.validate_ts_array_project_argv(union, d, ("0002", "0001", "9999", "0")),
                         ((1, 9999), ()))
        self.assertEqual(ir.predict_ts_array_project(union, d, argv([2, 1, 2], [1, 3])), [2, 1, 3])
        self.assertEqual(ir.type_schema(V), {"vector": "i32"})

    def test_domain_and_transport_refuse_wrong_exact_types_or_length(self):
        p = compose()[-1]
        for domain in (ir.TsArrayDomain(True, 4, 9), ir.TsArrayDomain(2, True, 9),
                       ir.TsArrayDomain(2, 4, True), ir.TsArrayDomain(0, 4, 9),
                       ir.TsArrayDomain(3, 4, 9), ir.TsArrayDomain(2, -1, 9),
                       ir.TsArrayDomain(2, 33, 9), ir.TsArrayDomain(2, 4, 10000),
                       ir.TsArrayDomain(1, 4, 9), (2, 4, 9)):
            with self.subTest(domain=domain), self.assertRaises(ir.Unsupported):
                ir.check_ts_array_project(p, domain)
        domain = ir.TsArrayDomain(2, 4, 9)
        for args in ((), ("0",), ("0", "0", "1"), ("2", "1"), ("5", "0", "0", "0", "0", "0", "0"),
                     ("1", "10", "0"), ("0", "1", "10"), ("0", "-0"), ("0", "+0"),
                     ("0", "00000"), ("0", "\u0660"), ("0", ""), ("0", "0 "),
                     (0, "0"), (True, "0"), ["0", "0"], ("0",) * 67):
            with self.subTest(args=args), self.assertRaises(ir.Unsupported):
                ir.validate_ts_array_project_argv(p, domain, args)
        self.assertEqual(ir.predict_ts_array_project(p, ir.TsArrayDomain(2, 0, 0), ("0", "0")), [])

    def test_private_admitted_validator_captures_proved_primitive_domain(self):
        p = compose()[-1]
        domain = ir.TsArrayDomain(2, 1, 1)
        certificate, validate = ir._admit_ts_array_case_argv(p, domain)
        self.assertEqual(certificate, ir.check_ts_array_project(p, domain))
        self.assertEqual(validate(("1", "1", "0")), ((1,), ()))
        object.__setattr__(domain, "max_vector_length", 32)
        object.__setattr__(domain, "max_arg_value", 9999)
        for args in (("2", "0", "1", "0"), ("1", "9", "0")):
            with self.assertRaises(ir.Unsupported):
                validate(args)
        self.assertEqual(validate(("1", "1", "0")), ((1,), ()))

    def test_five_compositions_exhaustive_independent_order_and_duplicate_oracle(self):
        programs = compose()
        universe = [p for n in range(5) for p in product(range(3), repeat=n)]
        self.assertEqual(len(universe), 121)
        validators = []
        evaluators = []
        certificates = []
        for i, p in enumerate(programs):
            cert, validate = ir._admit_ts_array_case_argv(p, ir.TsArrayDomain(1 if i == 0 else 2, 4, 2))
            validators.append(validate)
            evaluators.append(ir._ArrayProjectRuntime(p))
            certificates.append(cert)

        def observed(index, args):
            p = programs[index]
            value = evaluators[index].expression(p.functions[p.root].body, validators[index](args))
            self.assertIs(type(value), list)
            wire = json.dumps({"schema": {"vector": "i32"}, "value": value}, separators=(",", ":")) + "\n"
            self.assertLessEqual(len(wire.encode("ascii")), certificates[index].max_output_bytes)
            return value

        observations = 0
        for a in universe:
            self.assertEqual(observed(0, argv(a)), first_occurrences(a))
            observations += 1
            for b in universe:
                expected = independent(a, b)
                for i, target in enumerate(expected, 1):
                    self.assertEqual(observed(i, argv(a, b)), target)
                    observations += 1
        self.assertEqual(observations, 58685)
        self.assertEqual(ir.predict_ts_array_project(programs[-1], ir.TsArrayDomain(2, 4, 2),
                                                     argv([2, 2, 1], [1, 0, 0])), [2, 0])

    def test_freshness_all_helpers_and_immutable_aliases(self):
        for body in (ir.Ref(0), ir.Let(ir.Ref(0), ir.Ref(1))):
            with self.assertRaisesRegex(ir.Unsupported, "fresh"):
                ir.check_ts_array_project(one(body), ir.TsArrayDomain(1, 32, 9999))
        borrower = ir.Function((V,), V, ir.Ref(0))
        caller = ir.Function((V,), V, ir.StableDistinct(ir.Call(0, (ir.Ref(0),))))
        with self.assertRaisesRegex(ir.Unsupported, "fresh"):
            ir.check_ts_array_project(ir.Program((borrower, caller), 1), ir.TsArrayDomain(1, 32, 9999))
        fresh = one(ir.Let(ir.StableDistinct(ir.Ref(0)), ir.Ref(1)))
        self.assertEqual(ir.predict_ts_array_project(fresh, ir.TsArrayDomain(1, 32, 9999),
                                                     argv([2, 1, 2])), [2, 1])
        # The concrete evaluator receives the same list object in both slots;
        # checked read-only semantics preserve both inputs and allocation identity.
        for p in compose()[1:]:
            domain = ir.TsArrayDomain(2, 32, 9999)
            ir.check_ts_array_project(p, domain)
            shared = [2, 1, 2]
            result = ir._ArrayProjectRuntime(p).expression(p.functions[p.root].body, (shared, shared))
            self.assertEqual(shared, [2, 1, 2])
            self.assertIsNot(result, shared)

    def test_shape_whitelist_even_unused_bindings_and_forged_nodes(self):
        domain = ir.TsArrayDomain(1, 32, 9999)
        a = ir.Ref(0)
        invalid = (
            ir.MembershipFilter(a, a, 1), ir.MembershipFilter(a, a, 0),
            ir.StableDistinct(ir.Rows(ir.I32, (ir.Lit(1),))),
            ir.Let(ir.Lit(0), ir.StableDistinct(a)),
            ir.VecConcat(a, ir.Rows(ir.BOOL, (ir.Lit(True),))),
            ir.Call(0, (a,)),
            ir.Call(1, (a,)),
        )
        for expr in invalid:
            with self.subTest(expr=expr), self.assertRaises(ir.Unsupported):
                ir.check_ts_array_project(one(expr), domain)
        p = one(ir.StableDistinct(a))
        with self.assertRaises(ir.Unsupported):
            ir.check_ts_array_project(ir.Program(p.functions * 2, 0), domain)
        scalar_root = ir.Program((ir.Function((ir.I32,), V, ir.Rows(ir.I32, (ir.Ref(0),))),), 0)
        with self.assertRaises(ir.Unsupported):
            ir.check_ts_array_project(scalar_root, domain)

    def test_work_output_and_aggregate_materialization_bounds(self):
        p = compose()[-1]
        domain = ir.TsArrayDomain(2, 32, 9999)
        cert = ir.check_ts_array_project(p, domain)
        self.assertIs(type(cert), ir.TsArrayCertificate)
        self.assertLessEqual(cert.max_result_cells, 65)
        self.assertGreater(cert.max_materialized_cells, cert.max_result_cells)
        self.assertLessEqual(cert.max_materialized_cells, ir.MAX_VALUE_CELLS)
        self.assertLessEqual(cert.max_work, ir.MAX_WORK)
        self.assertLessEqual(cert.max_output_bytes, ir.MAX_OUTPUT_BYTES)
        a, b = list(range(32)), list(range(9968, 10000))
        self.assertEqual(ir.predict_ts_array_project(p, domain, argv(a, b)), a+b)
        with patch.object(ir, "MAX_VALUE_CELLS", cert.max_materialized_cells):
            self.assertEqual(ir.check_ts_array_project(p, domain), cert)
        with patch.object(ir, "MAX_VALUE_CELLS", cert.max_materialized_cells - 1):
            with self.assertRaisesRegex(ir.Unsupported, "materializ"):
                ir.check_ts_array_project(p, domain)
        with patch.object(ir, "MAX_WORK", cert.max_work - 1):
            with self.assertRaisesRegex(ir.Unsupported, "work"):
                ir.check_ts_array_project(p, domain)
        with patch.object(ir, "MAX_OUTPUT_BYTES", cert.max_output_bytes - 1):
            with self.assertRaisesRegex(ir.Unsupported, "output"):
                ir.check_ts_array_project(p, domain)
        a, b = ir.Ref(0), ir.Ref(1)
        with self.assertRaisesRegex(ir.Unsupported, "vector length"):
            ir.check_ts_array_project(one(ir.VecConcat(ir.VecConcat(a, b), a), 2), domain)

    def test_legacy_public_proofs_and_emitters_refuse_new_forged_ir(self):
        from blood_anything.blood_data_emit import emit_blood_data
        from blood_anything.blood_state_emit import emit_blood_state
        from blood_anything.blood_schema_emit import emit_blood_schema
        from blood_anything.blood_ts_data_emit import emit_blood_ts_data
        from blood_anything.cli_schema import CliSchema
        rows = ir.Rows(ir.I32, (ir.Lit(1),))
        for value in (ir.VecConcat(rows, rows), ir.StableDistinct(rows),
                      ir.MembershipFilter(rows, rows, True)):
            scalar = ir.Program((ir.Function((), ir.I32, ir.Let(value, ir.Lit(0))),), 0)
            trace_kind = ir.TupleT((ir.VectorT(ir.ASCII), ir.I32))
            trace = ir.TupleOf((ir.Rows(ir.ASCII, ()), ir.Lit(0)))
            state = ir.Program((ir.Function((), trace_kind, ir.Let(value, trace)),), 0)
            for fn in (lambda: ir.checked_shape(scalar), lambda: ir.check(scalar, ()),
                       lambda: ir.validate_argv(scalar, (), ()), lambda: ir.predict(scalar, (), ()),
                       lambda: ir.check_ts_data(scalar, ir.TsDomain(0, 0)),
                       lambda: ir.validate_ts_data_argv(scalar, ir.TsDomain(0, 0), ()),
                       lambda: emit_blood_data(scalar, ()),
                       lambda: emit_blood_ts_data(scalar, ir.TsDomain(0, 0)),
                       lambda: ir.check_state_cli(state, ()), lambda: ir.check_schema_cli(state, ()),
                       lambda: ir.validate_state_argv(state, (), ()),
                       lambda: emit_blood_state(state, ()),
                       lambda: emit_blood_schema(state, CliSchema((), ()), ())):
                with self.assertRaises(ir.Unsupported):
                    fn()
