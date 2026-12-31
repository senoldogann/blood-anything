"""Independent black-box argv profile checks with hand-authored golden outputs.

The native binary is built once. Additional cases are not passed in its case
manifest and are exercised separately against the resulting artifact. They are
public regression cases, not secret holdouts or a claim of runtime isolation.
"""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
REAL_COMPILER = os.environ.get("BLOOD_ANYTHING_REAL_COMPILER")
PROFILE = "python/argv-small-int/v1"
BINARY = "migrant.exe" if os.name == "nt" else "migrant"
PROGRAM = b'''import sys
if len(sys.argv) != 2:
    print("expected a quantity", file=sys.stderr)
    sys.exit(64)
if not sys.argv[1].isdigit() or len(sys.argv[1]) > 4:
    print("invalid quantity", file=sys.stderr)
    sys.exit(65)
quantity = int(sys.argv[1])
if quantity < 17:
    print(quantity * 3 + 5)
else:
    if quantity == 17:
        print(65 - quantity)
    else:
        print((quantity - 200) * -2)
'''


def case(identifier, args, stdout="", stderr="", exit_code=0):
    return {"id": identifier, "argv": args, "expected": {
        "stdout": stdout, "stderr": stderr, "exit_code": exit_code,
    }}


def manifest(cases):
    return json.dumps({"schema_version": 1, "cases": cases}, indent=2).encode()


# Supply these cases to the migration's public receipt gate.
DECLARED = [
    case("zero", ["0"], "5\n"),
    case("branch-left", ["16"], "53\n"),
    case("branch-boundary", ["17"], "48\n"),
    case("branch-right", ["18"], "364\n"),
    case("missing-arg", [], stderr="expected a quantity\n", exit_code=64),
    case("invalid-arg", ["!"], stderr="invalid quantity\n", exit_code=65),
]

# These inputs are absent from DECLARED. They must work after one build without
# the original program, case manifest, or old interpreter on PATH.
ADDITIONAL = [
    case("leading-zero", ["0007"], "26\n"),
    case("boundary-spelled-differently", ["0017"], "48\n"),
    case("all-zeroes", ["0000"], "5\n"),
    case("larger-intermediate", ["9999"], "-19598\n"),
    case("sign-is-invalid", ["-1"], stderr="invalid quantity\n", exit_code=65),
    case("spaces-are-invalid", [" 12"], stderr="invalid quantity\n", exit_code=65),
    case("five-digits", ["00001"], stderr="invalid quantity\n", exit_code=65),
    case("empty-is-argument", [""], stderr="invalid quantity\n", exit_code=65),
    case("literal-switch", ["--help"], stderr="invalid quantity\n", exit_code=65),
    case("several-args", ["12", "17"], stderr="expected a quantity\n", exit_code=64),
    case("four-args", ["a", "b", "c", "d"], stderr="expected a quantity\n", exit_code=64),
]


class ArgvIndependentContract(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.source = self.work / "example.py"
        self.source.write_bytes(PROGRAM)
        self.serial = 0

    def invoke(self, manifest_bytes, compiler=None):
        self.serial += 1
        cases_file = self.work / ("cases-" + str(self.serial) + ".json")
        cases_file.write_bytes(manifest_bytes)
        output = self.work / ("result-" + str(self.serial))
        command = [sys.executable, "-m", "blood_anything", "migrate", str(self.source),
                   "--profile", PROFILE, "--cases", str(cases_file), "--out", str(output),
                   "--blood", str(compiler or self.work / "missing-blood")]
        process = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=150, check=False)
        self.assertEqual(self.source.read_bytes(), PROGRAM, "source changed during migration")
        self.assertEqual(cases_file.read_bytes(), manifest_bytes, "manifest changed during migration")
        return process, output

    def receipt(self, process, output, status, exit_code):
        self.assertEqual(process.returncode, exit_code, (process.stdout, process.stderr))
        file = output / "receipt.json"
        self.assertTrue(file.is_file(), (process.stdout, process.stderr))
        receipt = json.loads(file.read_bytes())
        self.assertEqual(receipt["status"], status, receipt)
        self.assertFalse(receipt["runtime_isolation_verified"], receipt)
        return receipt

    def assert_case_ids(self, receipt):
        identifiers = [result["id"] for result in receipt["cases"]]
        self.assertCountEqual(identifiers, [item["id"] for item in DECLARED])
        self.assertEqual(len(set(identifiers)), len(DECLARED))

    def assert_process_gold(self, process, expected):
        self.assertEqual((process.stdout, process.stderr, process.returncode),
                         (expected["stdout"].encode(), expected["stderr"].encode(),
                          expected["exit_code"]))

    def test_source_has_independent_expected_behavior(self):
        # The input program is team-authored, not downloaded or installed.
        for item in [*DECLARED, *ADDITIONAL]:
            with self.subTest(case=item["id"]):
                process = subprocess.run([sys.executable, "-I", "-S", "-B", str(self.source), *item["argv"]],
                                         cwd=self.work, input=b"", capture_output=True, timeout=3,
                                         env={"PATH": "", "LC_ALL": "C"}, check=False)
                self.assert_process_gold(process, item["expected"])

    def test_manifest_validation_rejects_missing_duplicate_and_bad_cases(self):
        duplicate_id = [case("same", ["0"], "5\n"), case("same", ["1"], "8\n")]
        duplicate_argv = [case("first", ["0"], "5\n"), case("second", ["0"], "5\n")]
        missing_field = case("missing-field", [], exit_code=64)
        del missing_field["expected"]["stderr"]
        duplicate_key = b'{"schema_version":1,"cases":[{"id":"a","id":"b","argv":["1"],"expected":{"stdout":"8\\n","stderr":"","exit_code":0}}]}'
        fixtures = {
            "empty": manifest([]),
            "duplicate-id": manifest(duplicate_id),
            "duplicate-argv": manifest(duplicate_argv),
            "missing-stderr": manifest([missing_field]),
            "boolean-exit": manifest([case("boolean", ["0"], "5\n", exit_code=False)]),
            "non-ascii-arg": manifest([case("unicode", ["٣٢"], "336\n")]),
            "arg-nul": manifest([case("nul", ["x\u0000y"], stderr="invalid quantity\n", exit_code=65)]),
            "too-many-args": manifest([case("many", ["a", "b", "c", "d", "e"], stderr="expected a quantity\n", exit_code=64)]),
            "too-long-arg": manifest([case("long", ["x" * 65], stderr="invalid quantity\n", exit_code=65)]),
            "duplicate-key": duplicate_key,
        }
        for description, data in fixtures.items():
            with self.subTest(description=description):
                run, output = self.invoke(data)
                receipt = self.receipt(run, output, "unsupported", 2)
                self.assertFalse(receipt.get("source_executed"), receipt)
                self.assertFalse(receipt.get("native_executed"), receipt)
                self.assertFalse((output / BINARY).exists())

    def test_multiple_declared_cases_cannot_pass_without_native_process(self):
        data = manifest(DECLARED)
        run, output = self.invoke(data)
        receipt = self.receipt(run, output, "not_run", 3)
        self.assert_case_ids(receipt)
        self.assertEqual(receipt["case_count"], len(DECLARED))
        self.assertEqual(receipt["cases_manifest_sha256"], hashlib.sha256(data).hexdigest())
        for result in receipt["cases"]:
            self.assertEqual(result["status"], "not_run", result)
            self.assertTrue(result["source_executed"], result)
            self.assertFalse(result["native_executed"], result)
        self.assertFalse((output / BINARY).exists())

    def test_known_source_mismatch_fails_even_without_compiler(self):
        cases = [case("correct", ["16"], "53\n"),
                 case("mistaken", ["17"], "999\n")]
        run, output = self.invoke(manifest(cases))
        receipt = self.receipt(run, output, "failed", 1)
        results = {result["id"]: result for result in receipt["cases"]}
        self.assertEqual(set(results), {"correct", "mistaken"})
        self.assertEqual(results["correct"]["status"], "not_run")
        self.assertEqual(results["mistaken"]["status"], "failed")
        self.assertIn("source.stdout", results["mistaken"]["mismatches"])
        self.assertFalse((output / BINARY).exists())

    @unittest.skipUnless(REAL_COMPILER, "independent native argv test not run: set BLOOD_ANYTHING_REAL_COMPILER")
    def test_native_all_declared_and_additional_cases(self):
        data = manifest(DECLARED)
        run, output = self.invoke(data, REAL_COMPILER)
        receipt = self.receipt(run, output, "verified", 0)
        self.assert_case_ids(receipt)
        self.assertEqual(receipt["case_count"], len(DECLARED))
        self.assertEqual(receipt["cases_manifest_sha256"], hashlib.sha256(data).hexdigest())
        for result in receipt["cases"]:
            self.assertEqual(result["status"], "verified", result)
            self.assertTrue(result["source_executed"], result)
            self.assertTrue(result["native_executed"], result)
            self.assertEqual(result["mismatches"], [], result)
        tested_binary = output / BINARY
        digest = hashlib.sha256(tested_binary.read_bytes()).hexdigest()
        self.assertEqual(receipt["binary_sha256"], digest)
        # Copy only the already verified native artifact, not source or manifest.
        execution = self.work / "native-only"
        execution.mkdir()
        binary = execution / BINARY
        shutil.copy2(tested_binary, binary)
        self.assertEqual(hashlib.sha256(binary.read_bytes()).hexdigest(), digest)
        for item in [*DECLARED, *ADDITIONAL]:
            with self.subTest(case=item["id"]):
                process = subprocess.run([str(binary), *item["argv"]], cwd=execution,
                                         input=b"", capture_output=True, check=False,
                                         env={"PATH": "", "LC_ALL": "C"}, timeout=5)
                self.assert_process_gold(process, item["expected"])
        self.assertEqual(list(execution.iterdir()), [binary])
        self.assertEqual(hashlib.sha256(binary.read_bytes()).hexdigest(), digest)

    @unittest.skipUnless(REAL_COMPILER, "independent native argv test not run: set BLOOD_ANYTHING_REAL_COMPILER")
    def test_independent_wrong_gold_cannot_be_overruled_by_matching_programs(self):
        # Both processes have source-defined exit 65 and empty stdout; the gold
        # deliberately lies only on status. Correctness gate must reject this.
        false_gold = [case("correct", ["16"], "53\n"),
                      case("false", ["x"], stderr="invalid quantity\n", exit_code=0)]
        run, output = self.invoke(manifest(false_gold), REAL_COMPILER)
        receipt = self.receipt(run, output, "failed", 1)
        verdicts = {result["id"]: result for result in receipt["cases"]}
        self.assertEqual(set(verdicts), {"correct", "false"})
        self.assertEqual(verdicts["false"]["status"], "failed")
        self.assertIn("source.exit_code", verdicts["false"]["mismatches"])
        self.assertFalse((output / BINARY).exists())


if __name__ == "__main__":
    unittest.main()
