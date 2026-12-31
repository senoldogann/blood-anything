"""Integrity and cross-reference checks for the archived, data-only evidence."""

import hashlib
import json
from pathlib import Path
import unittest

from test_pylint_exit_independent import (
    CLOSURE_SHA, GOLD_SHA, LICENSE_SHA, ROOTS, SOURCE_SHA, SPANS, reviewed_spans,
)

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "benchmarks" / "pylint-exit"
ARCHIVE = BENCH / "evidence"
MANIFEST_SHA = "1402e7f9829e8663aa9e2b6af6699e8273c36394a2ab97d1bf7740ac41bd5f25"
DATA_NAMES = ("closure.json", "receipt.json", "seed.json", "observations.jsonl")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class PylintExitArchiveTests(unittest.TestCase):
    def test_archived_evidence_is_internally_consistent(self):
        manifest = (ARCHIVE / "manifest.sha256").read_bytes()
        self.assertEqual(sha(manifest), MANIFEST_SHA)
        names = {f"{root}/{name}" for root in ROOTS for name in DATA_NAMES}
        names.add("summary.json")
        listed = {}
        for record in manifest.decode("ascii").splitlines():
            digest, label = record.split("  ./", 1)
            self.assertIn(label, names)
            self.assertNotIn(label, listed)
            self.assertRegex(digest, r"^[0-9a-f]{64}$")
            listed[label] = digest
        self.assertEqual(set(listed), names)
        entries = list(ARCHIVE.rglob("*"))
        self.assertFalse(any(path.is_symlink() for path in entries))
        self.assertEqual({p.relative_to(ARCHIVE).as_posix() for p in entries if p.is_file()},
                         names | {"manifest.sha256"})
        for name, digest in listed.items():
            self.assertEqual(sha((ARCHIVE / name).read_bytes()), digest)

        raw = (BENCH / "pylint_exit.py").read_bytes()
        self.assertEqual(sha(raw), SOURCE_SHA)
        self.assertEqual(sha((BENCH / "LICENSE").read_bytes()), LICENSE_SHA)
        audited = reviewed_spans(raw)
        self.assertEqual(set(audited), set(SPANS))
        for root, (first, last, source) in audited.items():
            self.assertEqual((first, last, sha(source)), SPANS[root])
        offsets = (0,) + tuple(i + 1 for i, char in enumerate(raw) if char == 10)
        summary = json.loads((ARCHIVE / "summary.json").read_bytes())
        self.assertEqual(summary["scope"], "selected roots only; no original module initialization; no timing")
        self.assertEqual([r["root"] for r in summary["records"]], list(ROOTS))
        count, additional = 0, 0
        for record in summary["records"]:
            root = record["root"]
            schema = ROOTS[root]
            directory = ARCHIVE / root
            with self.subTest(root=root):
                gold_raw = (BENCH / f"{root}-all64.json").read_bytes()
                self.assertEqual(sha(gold_raw), GOLD_SHA[root])
                gold = json.loads(gold_raw)["cases"]
                self.assertEqual(len(gold), 64)
                seed_raw = (directory / "seed.json").read_bytes()
                self.assertEqual(json.loads(seed_raw), {
                    "schema_version": 1, "cases": [gold[0], gold[-1]],
                })

                inventory_raw = (directory / "closure.json").read_bytes()
                inventory = json.loads(inventory_raw)
                self.assertEqual(inventory["source_sha256"], SOURCE_SHA)
                self.assertEqual(inventory["extraction_separator"], "LF")
                self.assertEqual(inventory["root"], root)
                self.assertIs(inventory["module_initialized"], False)
                self.assertIs(inventory["source_executed"], False)
                cursor, chosen, chosen_names = 0, [], []
                for item in inventory["spans"]:
                    start, end = item["byte_start"], item["byte_end"]
                    self.assertEqual(start, cursor)
                    self.assertGreater(end, start)
                    self.assertLessEqual(end, len(raw))
                    self.assertEqual(start, offsets[item["start_line"] - 1])
                    self.assertEqual(end, offsets[item["end_line"]])
                    self.assertEqual(sha(raw[start:end]), item["sha256"])
                    cursor = end
                    self.assertIs(type(item["selected"]), bool)
                    if item["selected"]:
                        chosen.append(raw[start:end])
                        chosen_names.extend(item["names"])
                self.assertEqual(cursor, len(raw))
                expected_names = ["exit_code_list", "decode"] + ([] if root == "decode" else [root])
                self.assertEqual(chosen_names, expected_names)
                expected_bytes = b"\n\n".join(audited[n][2] for n in expected_names) + b"\n"
                self.assertEqual(b"\n".join(chosen), expected_bytes)
                self.assertEqual(sha(expected_bytes), CLOSURE_SHA[root])
                self.assertEqual(inventory["extracted_sha256"], CLOSURE_SHA[root])

                receipt = json.loads((directory / "receipt.json").read_bytes())
                for field, expected in {
                    "profile": "python/declared-function-closure/v1",
                    "status": "verified",
                    "function": root,
                    "source_executed_scope": "selected-declarations-only",
                    "observation": "declared-function-closure-result/v1",
                    "source_sha256": SOURCE_SHA,
                    "declared_closure_sha256": CLOSURE_SHA[root],
                    "closure_manifest_sha256": sha(inventory_raw),
                    "cases_manifest_sha256": sha(seed_raw),
                    "result_schema": schema,
                    "case_count": 2,
                    "mismatches": [],
                }.items():
                    self.assertEqual(receipt[field], expected)
                self.assertIs(receipt["module_initialized"], False)
                self.assertIs(receipt["runtime_isolation_verified"], False)
                for flag in ("source_executed", "native_executed", "target_compiled"):
                    self.assertIs(receipt[flag], True)
                self.assertEqual(receipt["static_bounds"]["arg_count"], 1)
                self.assertEqual(receipt["static_bounds"]["max_arg_value"], 63)
                self.assertEqual([c["id"] for c in receipt["cases"]], ["mask-00", "mask-63"])
                for case in receipt["cases"]:
                    self.assertEqual(case["status"], "verified")
                    self.assertIs(case["source_executed"], True)
                    self.assertIs(case["native_executed"], True)
                    self.assertEqual(case["mismatches"], [])
                self.assertEqual(record, {
                    "root": root, "schema": schema, "observations": 64,
                    "additional_cases": 62, "declared_cases": 2,
                    "source_sha256": SOURCE_SHA, "closure_sha256": CLOSURE_SHA[root],
                    "target_binary_sha256": receipt["binary_sha256"],
                })
                self.assertRegex(receipt["binary_sha256"], r"^[0-9a-f]{64}$")

                observations = [json.loads(line) for line in
                                (directory / "observations.jsonl").read_bytes().splitlines()]
                self.assertEqual(len(observations), 64)
                for index, (seen, expected) in enumerate(zip(observations, gold, strict=True)):
                    with self.subTest(mask=index):
                        self.assertEqual(expected["argv"], [str(index)])
                        self.assertEqual(seen, {
                            "id": expected["id"], "argv": expected["argv"],
                            "gold": expected["expected"], "source": expected["expected"],
                            "native": expected["expected"],
                            "supplied_to_migration": index in (0, 63),
                        })
                        self.assertIs(seen["supplied_to_migration"], index in (0, 63))
                        count += 1
                        additional += not seen["supplied_to_migration"]
        self.assertEqual((count, additional), (192, 186))
