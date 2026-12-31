"""Whole-original CLI receipts must bind the executed bytes, not a projection."""
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from blood_anything import cli

PROFILE = "python/argparse-whole-cli/v1"
SOURCE = b'''from __future__ import print_function
import argparse
import sys
VERSION = __version__ = "fixture"
ROWS = [("north", 0), ("south", 1)]

def options():
    parser = argparse.ArgumentParser()
    parser.add_argument("mask", type=int)
    parser.add_argument("-a", "--activate", action="store_true")
    return parser.parse_args()

def report(mask):
    selected = [row for bit, row in zip(format(mask, "b")[::-1], ROWS) if int(bit)]
    for item in selected:
        print(item[0])
    codes = [row[1] for row in selected]
    return max(codes) if codes else 0

def unused():
    import unavailable_fixture_dependency
    unavailable_fixture_dependency.run()

def main():
    args = options()
    status = report(args.mask)
    sys.exit(status)

if __name__ == "__main__":
    main()
'''


class WholeSchemaOrchestrationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "original.py"
        self.source.write_bytes(SOURCE)
        self.cases = self.root / "cases.json"
        self.output = self.root / "export"
        self.write_cases(1)

    def write_cases(self, exit_status):
        self.cases.write_text(json.dumps({"schema_version": 1, "cases": [
            {"id": "both", "argv": ["-a", "3"], "expected": {
                "stdout": "north\nsouth\n", "stderr": "", "exit_code": exit_status}}]}))

    def migrate(self, compiler=None, **options):
        arguments = dict(profile=PROFILE, arg_count=1, max_arg_value=3, cases_path=self.cases)
        arguments.update(options)
        return cli.migrate(self.source, self.output, compiler or str(self.root / "missing"), **arguments)

    def receipt(self):
        return json.loads((self.output / "receipt.json").read_bytes())

    def rejected(self):
        with patch.object(cli, "_run", side_effect=AssertionError("unexpected process")):
            self.assertEqual(self.migrate(), 2)
        receipt = self.receipt()
        self.assertFalse(receipt["source_executed"])
        self.assertIs(receipt.get("module_initialized"), False)
        self.assertFalse((self.output / "module.json").exists())
        self.assertFalse((self.output / "main.blood").exists())
        return receipt

    def test_exact_original_bytes_and_complete_initialization_receipt(self):
        # The admitted original exceeds the earlier profile's source limit.
        raw = SOURCE + b"\n" + b"# exact original trivia\n" * 250
        self.assertGreater(len(raw), 4096)
        self.source.write_bytes(raw)
        invoke = cli._run
        observed = []

        def observe(argv, cwd, stdin=b"", *args, **kwargs):
            if "-I" in argv:
                observed.append(stdin)
            return invoke(argv, cwd, stdin, *args, **kwargs)

        with patch.object(cli, "_run", side_effect=observe):
            self.assertEqual(self.migrate(), 3)
        receipt = self.receipt()
        self.assertEqual(observed, [raw])
        self.assertEqual(receipt["profile"], PROFILE)
        self.assertEqual(receipt["observation"], "argparse-whole-cli-process/v1")
        self.assertEqual(receipt["source_executed_scope"], "exact-original-file-valid-domain")
        self.assertEqual(receipt["source_sha256"], sha256(raw).hexdigest())
        self.assertTrue(receipt["source_executed"])
        self.assertTrue(receipt["module_initialized"])
        self.assertFalse(receipt["target_compiled"])
        self.assertFalse(receipt["runtime_isolation_verified"])
        manifest_bytes = (self.output / "module.json").read_bytes()
        manifest = json.loads(manifest_bytes)
        self.assertEqual(receipt["module_inventory_sha256"], sha256(manifest_bytes).hexdigest())
        self.assertEqual(receipt["analysis_projection_sha256"], manifest["analysis_projection_sha256"])
        self.assertEqual(manifest["execution_snapshot"], "original")
        self.assertFalse(manifest["source_executed"])  # static inventory predates observation
        self.assertEqual(b"".join(raw[s["byte_start"]:s["byte_end"]] for s in manifest["spans"]), raw)
        self.assertEqual([s["names"] for s in manifest["spans"] if
                          s["kind"] == "function" and not s["selected"]], [["unused"]])
        self.assertFalse((self.output / "closure.py").exists())
        self.assertEqual(self.source.read_bytes(), raw)

    def test_proof_disagreement_rejects_before_source_and_exports(self):
        from blood_anything import python_whole_schema
        actual = python_whole_schema.parse_whole_schema(SOURCE, ((0, 3),))
        altered = replace(actual.module, analysis_projection=actual.module.analysis_projection + b"# forged\n")
        with patch.object(python_whole_schema, "parse_whole_schema", return_value=replace(actual, module=altered)):
            self.rejected()

    def test_independent_lowered_program_disagreement_rejects(self):
        from blood_anything import whole_schema_proof, python_whole_schema
        actual = python_whole_schema.parse_whole_schema(SOURCE, ((0, 3),))
        # A differently lowered but valid program must not replace the agreement.
        other = python_whole_schema.parse_whole_schema(SOURCE.replace(b'("south", 1)', b'("west", 1)'), ((0, 3),))
        with patch.object(whole_schema_proof, "verify_whole_schema", return_value=(other.program, actual.schema)):
            self.rejected()

    def test_unknown_module_initializer_rejected_before_source(self):
        self.source.write_bytes(SOURCE.replace(b'VERSION = __version__ = "fixture"',
                                               b'VERSION = unknown()'))
        self.rejected()

    def test_wrong_nonzero_gold_preserves_failed_source_precedence(self):
        self.write_cases(0)
        self.assertEqual(self.migrate(), 1)
        receipt = self.receipt()
        self.assertTrue(receipt["source_executed"])
        self.assertEqual(receipt["mismatches"], ["both.source.exit_code"])
        self.assertIs(receipt.get("module_initialized"), False)
        self.assertFalse(receipt["target_compiled"])
        self.assertFalse((self.output / cli.BINARY).exists())

    @unittest.skipUnless(os.environ.get("BLOOD_ANYTHING_REAL_COMPILER"), "real Blood compiler unavailable")
    def test_native_export_rejects_changed_public_module_inventory(self):
        invoke = cli._run

        def tamper(argv, cwd, *args, **kwargs):
            if "--version" in argv:
                (self.output / "module.json").write_text("{}")
            return invoke(argv, cwd, *args, **kwargs)

        with patch.object(cli, "_run", side_effect=tamper):
            self.assertEqual(self.migrate(os.environ["BLOOD_ANYTHING_REAL_COMPILER"]), 1)
        receipt = self.receipt()
        self.assertIn("exported module.json changed", receipt["reason"])
        self.assertFalse((self.output / cli.BINARY).exists())
        self.assertTrue(receipt["module_initialized"])
