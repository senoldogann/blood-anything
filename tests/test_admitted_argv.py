"""Bounded positional transport reuses only the current transaction's proof."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from blood_anything import cli, data_ir


PURE = b"def selected(n):\n    return n\n"
CLOSURE = b"import unavailable_authored_fixture\n" + PURE + b"\ndef unused():\n    return unavailable_authored_fixture\n"
OWNED = b'''import sys

def entry(n):
    rows = [("north", 1)]
    label, old = rows[0]
    rows[0] = label, n
    print(rows[0][0])
    return rows[0][1]

if __name__ == "__main__":
    sys.exit(entry(int(sys.argv[1])))
'''
PROFILES = ((cli.DATA_PROFILE, PURE, "selected"),
            (cli.CLOSURE_PROFILE, CLOSURE, "selected"),
            (cli.STATE_PROFILE, OWNED, None))


def case(profile, index, argv, value):
    if profile == cli.STATE_PROFILE:
        stdout, status = "north\n", value
    else:
        stdout = json.dumps({"schema": "i32", "value": value}, separators=(",", ":")) + "\n"
        status = 0
    return {"id": f"case-{index}", "argv": list(argv),
            "expected": {"stdout": stdout, "stderr": "", "exit_code": status}}


class AdmittedArgvTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.sequence = 0

    def migrate(self, profile, source, function, rows, maximum=99):
        work = self.root / str(self.sequence)
        self.sequence += 1
        work.mkdir()
        entry = work / "entry.py"
        entry.write_bytes(source)
        manifest = work / "cases.json"
        manifest.write_text(json.dumps({"schema_version": 1, "cases": rows}))
        output = work / "output"
        with redirect_stdout(StringIO()):
            rc = cli.migrate(entry, output, str(work / "missing-blood"), profile=profile,
                             function=function, arg_count=1, max_arg_value=maximum,
                             cases_path=manifest)
        receipt = json.loads((output / "receipt.json").read_bytes())
        return rc, receipt, output

    def test_graph_proofs_do_not_scale_with_case_count(self):
        for profile, source, function in PROFILES:
            counts = []
            with self.subTest(profile=profile):
                # Correct expected results are independent of the IR. Test
                # real CPython observations with distinct decimal spellings.
                for size in (1, 16):
                    rows = [case(profile, i, (f"{i:04d}",), i) for i in range(size)]
                    with patch.object(data_ir.Shape, "check", autospec=True,
                                      side_effect=data_ir.Shape.check) as graph:
                        rc, receipt, output = self.migrate(profile, source, function, rows)
                    counts.append(graph.call_count)
                    self.assertEqual(rc, 3)  # Only the compiler is intentionally missing.
                    self.assertEqual(receipt["case_count"], size)
                    self.assertTrue(receipt["source_executed"])
                    self.assertFalse(receipt["target_compiled"])
                    self.assertFalse(receipt["mismatches"])
                    self.assertTrue((output / "main.blood").is_file())
                self.assertGreater(counts[0], 0)  # Keep the actual graph gate.
                self.assertEqual(counts[0], counts[1], "per-case transport repeated a graph proof")

    def test_even_last_case_must_pass_transport_before_any_execution(self):
        bad = (((), "wrong argument count"), (("1", "2"), "wrong argument count"),
               (("１２",), "ASCII decimal digits"), (("١",), "ASCII decimal digits"),
               (("+1",), "ASCII decimal digits"), (("-1",), "ASCII decimal digits"),
               (("1_0",), "ASCII decimal digits"), ((" 1",), "ASCII decimal digits"),
               (("00001",), "ASCII decimal digits"), (("",), "ASCII decimal digits"),
               (("100",), "argument outside proof domain"))
        for profile, source, function in PROFILES:
            for argv, reason in bad:
                with self.subTest(profile=profile, argv=argv):
                    rows = [case(profile, 0, ("0",), 0), case(profile, 1, argv, 0)]
                    with patch.object(cli, "_run", side_effect=AssertionError("unexpected process")):
                        rc, receipt, output = self.migrate(profile, source, function, rows)
                    self.assertEqual(rc, 2)
                    self.assertIn(reason, receipt["reason"])
                    self.assertFalse(receipt["source_executed"])
                    self.assertFalse((output / "main.blood").exists())

    def test_public_transport_still_checks_forged_ir_and_domains(self):
        good = data_ir.Program((data_ir.Function((data_ir.I32,), data_ir.I32, data_ir.Ref(0)),), 0)
        forged = data_ir.Program((data_ir.Function((data_ir.I32,), data_ir.I32, data_ir.Ref(1)),), 0)
        for validate in (data_ir.validate_argv, data_ir.validate_state_argv):
            self.assertEqual(validate(good, ((2, 9),), ("0002",)), (2,))
            for program, domain, argv in ((forged, ((2, 9),), ("2",)),
                     (good, ((True, 9),), ("2",)), (good, ((9, 2),), ("2",)),
                     (good, ((0, 10000),), ("2",)), (good, [(2, 9)], ("2",)),
                     (good, ((2, 9),), ["2"]), (good, ((2, 9),), ("1",)),
                     (good, ((2, 9),), (2,))):
                with self.subTest(validate=validate.__name__, domain=domain, argv=argv), \
                        self.assertRaises(data_ir.Unsupported):
                    validate(program, domain, argv)

    def test_private_callback_requires_full_profile_proof_and_owns_its_domain(self):
        value = data_ir.Program((data_ir.Function((data_ir.I32,), data_ir.I32, data_ir.Ref(0)),), 0)
        empty_max = data_ir.Program((data_ir.Function((data_ir.I32,), data_ir.I32,
                            data_ir.MaxInt(data_ir.Rows(data_ir.I32, ()))),), 0)
        small_domain, large_domain = ((2, 9),), ((10, 99),)
        certificate, small = data_ir._admit_case_argv(value, small_domain, state_cli=False)
        _, large = data_ir._admit_case_argv(value, large_domain, state_cli=False)
        self.assertEqual(certificate, data_ir.check(value, small_domain))
        self.assertEqual(small(("0009",)), (9,))
        self.assertEqual(large(("0010",)), (10,))
        for callback, spelling in ((small, "10"), (large, "9")):
            with self.assertRaises(data_ir.Unsupported):
                callback((spelling,))
        # A shape-valid function can still fail the complete value proof, or
        # have a result incompatible with the state CLI's observable effects.
        for program, domain, is_state in ((empty_max, small_domain, False),
                (value, small_domain, True), (value, ((True, 9),), False)):
            with self.assertRaises(data_ir.Unsupported):
                data_ir._admit_case_argv(program, domain, state_cli=is_state)


if __name__ == "__main__":
    unittest.main()
