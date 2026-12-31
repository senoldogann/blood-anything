"""One reviewed real CLI, using its canonical independently frozen oracle."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from blood_anything.python_text import parse_python_text, validate_text_argv

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "benchmarks" / "nano-roman"
PINNED_SOURCE = "da906268fffe4ba021989168d87895c9b09b7418f1983e30449bd43ae7e146cf"
PINNED_NOTICE = "26d6023aa29464b9dd2d6915d5413c0040e622620422bf5c783f9bbbd15b846e"
PINNED_ORACLE = "46808e2aae204fb8f6247a24fb0e9ae0fa5cd6e3c82c0bbde26578520b21f3bd"
PINNED_MANIFEST = "c7a4ab68a33b95b87db74cbef5c5d74623b9eb2c7329d3e57958bb94956af387"
PROFILE = "python/ordered-ascii-table-cli/v1"
COMPILER = os.environ.get("BLOOD_ANYTHING_REAL_COMPILER")
BINARY = "migrant.exe" if os.name == "nt" else "migrant"


class NanoRomanAutomaticContract(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        # Review and pin the exact authorized bytes before any source execution.
        self.original = (FIXTURE / "app_min.py").read_bytes()
        for path, digest in (("app_min.py", PINNED_SOURCE), ("LICENSE", PINNED_NOTICE),
                             ("roman-gold-96.jsonl", PINNED_ORACLE)):
            self.assertEqual(hashlib.sha256((FIXTURE / path).read_bytes()).hexdigest(), digest)
        self.assertEqual(hashlib.sha256(self.original).hexdigest(), PINNED_SOURCE)
        self.manifest = self.work / "cases.json"
        prepared = subprocess.run([sys.executable, "-I", "-S", "-B",
                                   str(FIXTURE / "prepare_automatic_cases.py"), "--out", str(self.manifest)],
                                  capture_output=True, timeout=5, cwd=self.work, check=False)
        self.assertEqual(prepared.returncode, 0, (prepared.stdout, prepared.stderr))
        self.assertEqual(hashlib.sha256(self.manifest.read_bytes()).hexdigest(), PINNED_MANIFEST)
        self.cases = json.loads(self.manifest.read_bytes())["cases"]
        self.assertEqual(len(self.cases), 96)

    def test_pinned_input_and_oracle_admission_without_execution(self):
        plan = parse_python_text(self.original.decode("utf-8"))
        self.assertEqual(len(plan.table), 13)
        self.assertEqual(plan.encode.max_output_length, 1023)
        self.assertEqual(plan.decode.max_score, 64000)
        for case in self.cases:
            validate_text_argv(plan, tuple(case["argv"]))
        reconstructed = b"".join((json.dumps({"id": case["id"], "argv": case["argv"], **case["expected"]},
                                                sort_keys=True, separators=(",", ":")) + "\n").encode()
                                for case in self.cases)
        self.assertEqual(hashlib.sha256(reconstructed).hexdigest(), PINNED_ORACLE)

    def test_frozen_automatic_receipt_matches_reviewed_inputs(self):
        raw = (FIXTURE / "automatic-receipt.json").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "c5c95ad548167be7a90606a7490c4cd2e66a763bd079e493b253c808469890b8")
        receipt = json.loads(raw)
        self.assertEqual(receipt["source_sha256"], PINNED_SOURCE)
        self.assertEqual(receipt["cases_manifest_sha256"], PINNED_MANIFEST)
        self.assertEqual(receipt["target_source_sha256"],
                         "6cf51e5ea158c1003f297b85acf5750d3ca04ac574e73d007ef6e3f01068a8b4")
        self.assertEqual(receipt["binary_sha256"],
                         "808feb06fb85e88b08727f4005795c8afff3a7e99ac7b39e459bf7103406ebc3")
        self.assertEqual(receipt["case_count"], 96)
        self.assertEqual(len(receipt["cases"]), 96)
        self.assertEqual({row["id"] for row in receipt["cases"]}, {case["id"] for case in self.cases})
        self.assertTrue(all(row["status"] == "verified" and row["source_executed"] and row["native_executed"]
                            and row["mismatches"] == [] for row in receipt["cases"]))
        self.assertEqual(receipt["status"], "verified")
        self.assertFalse(receipt["runtime_isolation_verified"])

    @unittest.skipUnless(COMPILER, "reviewed real CLI native test not run: set BLOOD_ANYTHING_REAL_COMPILER")
    def test_native_pinned_nano_roman_automatic_migration(self):
        # Run the reviewed one-file snapshot only; no package installer or repo code.
        source = self.work / "reviewed.py"
        source.write_bytes(self.original)
        output = self.work / "native"
        run = subprocess.run([sys.executable, "-B", "-m", "blood_anything", "migrate", str(source),
                              "--profile", PROFILE, "--cases", str(self.manifest),
                              "--out", str(output), "--blood", COMPILER],
                             capture_output=True, timeout=180, cwd=ROOT, check=False)
        self.assertEqual(run.returncode, 0, (run.stdout, run.stderr))
        receipt = json.loads((output / "receipt.json").read_bytes())
        self.assertEqual(receipt["status"], "verified", receipt)
        self.assertEqual(receipt["profile"], PROFILE)
        self.assertEqual(receipt["source_sha256"], PINNED_SOURCE)
        self.assertEqual(receipt["cases_manifest_sha256"], PINNED_MANIFEST)
        self.assertEqual(receipt["case_count"], 96)
        self.assertEqual({row["id"] for row in receipt["cases"]}, {case["id"] for case in self.cases})
        self.assertEqual(len(receipt["cases"]), 96)
        for result in receipt["cases"]:
            self.assertEqual(result["status"], "verified", result)
            self.assertTrue(result["source_executed"] and result["native_executed"], result)
            self.assertEqual(result["mismatches"], [], result)
        self.assertFalse(receipt["runtime_isolation_verified"])
        self.assertEqual(receipt["static_bounds"]["max_encoded_bytes"], 1023)
        binary = output / BINARY
        digest = hashlib.sha256(binary.read_bytes()).hexdigest()
        self.assertEqual(receipt["binary_sha256"], digest)
        self.assertEqual(source.read_bytes(), self.original)
        self.assertEqual((FIXTURE / "app_min.py").read_bytes(), self.original)
        # A separate new input is not present in the frozen 96-case manifest.
        process = subprocess.run([str(binary), "12345"], cwd=self.work, env={"PATH": "", "LC_ALL": "C"},
                                 capture_output=True, timeout=5, check=False)
        self.assertEqual((process.stdout, process.stderr, process.returncode), (b"M"*12 + b"CCCXLV\n", b"", 0))
        self.assertEqual(hashlib.sha256(binary.read_bytes()).hexdigest(), digest)


if __name__ == "__main__":
    unittest.main()
