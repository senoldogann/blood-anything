"""Public differential fixtures for the bounded block CLI.

Expected triples are frozen independently of the translator. Only two rows per
program are exposed in a migration manifest; the rest exercise the exported
binary from a new directory. This is not a process sandbox or a speed benchmark.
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
FIXTURES = ROOT / "tests" / "fixtures" / "block"
EXAMPLE = ROOT / "examples" / "block"
COMPILER = os.environ.get("BLOOD_ANYTHING_REAL_COMPILER")
BINARY = "migrant.exe" if os.name == "nt" else "migrant"

# Each change must alter the observation for its designated case, not just
# change source text. The original source and independent gold stay unchanged.
MUTATIONS = {
    "gcd": ("a, b = b, a % b", "a, b = b, b % b", ("48", "18")),
    "weighted_flags": ("total * 2", "total + 2", ("21",)),
    "priority_exit": ("return 3", "return 7", ("2",)),
    "digit_sum": ("range(4)", "range(3)", ("9009",)),
    "print_then_exit": ("sys.exit(7)", "sys.exit(8)", ("0",)),
    "acyclic_calls": ("value * value", "value + value", ("7",)),
    "signed_offset": ("n - 10000", "n - 9999", ("0",)),
}


def programs():
    return json.loads((FIXTURES / "gold.json").read_text(encoding="utf-8"))


def source_path(name):
    directory = EXAMPLE if name == "weighted_flags" else FIXTURES
    return directory / (name + ".py")


def observe(argv, directory, source=None):
    env = {"PATH": "", "LC_ALL": "C"}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    result = subprocess.run(argv, cwd=directory, input=source or b"", capture_output=True,
                            env=env, check=False, timeout=5)
    return (result.stdout, result.stderr, result.returncode)


def gold(row):
    return row[1].encode("ascii"), row[2].encode("ascii"), row[3]


def manifest_case(index, row):
    return {"id": f"case-{index}", "argv": row[0],
            "expected": {"stdout": row[1], "stderr": row[2], "exit_code": row[3]}}


class IndependentBlockTests(unittest.TestCase):
    def test_source_oracles_and_observable_mutations(self):
        checks = programs()
        self.assertEqual(set(checks), set(MUTATIONS))
        with tempfile.TemporaryDirectory() as work:
            for name, fixture in checks.items():
                with self.subTest(program=name):
                    source = source_path(name).read_bytes()
                    rows = fixture["rows"]
                    self.assertEqual(len({tuple(row[0]) for row in rows}), len(rows))
                    for row in rows:
                        with self.subTest(argv=row[0]):
                            args = [sys.executable, "-I", "-S", "-B", "-", *row[0]]
                            self.assertEqual(observe(args, work, source), gold(row))
                    before, after, key = MUTATIONS[name]
                    self.assertEqual(source.count(before.encode("ascii")), 1)
                    mutant = source.replace(before.encode("ascii"), after.encode("ascii"))
                    row = next(r for r in rows if tuple(r[0]) == key)
                    args = [sys.executable, "-I", "-S", "-B", "-", *row[0]]
                    if name == "gcd":
                        # This text-only difference must not change behavior.
                        neutral = source.replace(b"a % b", b"a % b + 0")
                        self.assertEqual(observe(args, work, neutral), gold(row))
                    self.assertNotEqual(observe(args, work, mutant), gold(row))

    @unittest.skipUnless(COMPILER, "real Blood compiler unavailable")
    def test_native_precommitted_gold_and_unseen_inputs(self):
        for name, fixture in programs().items():
            with self.subTest(program=name), tempfile.TemporaryDirectory() as work:
                source = source_path(name)
                root = Path(work)
                manifest = root / "declared.json"
                rows = fixture["rows"]
                manifest.write_text(json.dumps({
                    "schema_version": 1,
                    "cases": [manifest_case(i, row) for i, row in enumerate(rows[:2])],
                }), encoding="utf-8")
                output = root / "out"
                args = [sys.executable, "-B", "-m", "blood_anything", "migrate", str(source),
                        "--out", str(output), "--profile", "python/bounded-cli/v1",
                        "--arg-count", str(fixture["argc"]), "--max-arg-value", "9999",
                        "--cases", str(manifest), "--blood", str(COMPILER)]
                migrated = subprocess.run(args, cwd=ROOT, capture_output=True, check=False, timeout=120)
                self.assertEqual(migrated.returncode, 0, (migrated.stdout, migrated.stderr))
                receipt = json.loads((output / "receipt.json").read_text(encoding="utf-8"))
                self.assertEqual(receipt["status"], "verified")
                self.assertEqual(receipt["case_count"], 2)
                self.assertTrue(all(c["source_executed"] and c["native_executed"]
                                    for c in receipt["cases"]))
                self.assertIs(receipt["runtime_isolation_verified"], False)

                bare = root / "runtime"
                bare.mkdir()
                binary = Path(shutil.copy2(output / BINARY, bare / BINARY))
                digest = hashlib.sha256(binary.read_bytes()).digest()
                self.assertEqual([binary], list(bare.iterdir()))
                for row in rows[2:]:
                    with self.subTest(argv=row[0]):
                        self.assertEqual(observe([str(binary), *row[0]], bare), gold(row))
                self.assertEqual(hashlib.sha256(binary.read_bytes()).digest(), digest)
