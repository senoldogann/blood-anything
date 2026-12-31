"""Strict data-only timing verification and one-capture regression tests."""

import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "benchmarks" / "nano-roman"
CURRENT = ROOT / "verify_timing_summary.py"
VARIANTS = (("manual", ROOT), ("automatic", ROOT / "automatic"))
SUMMARY_PINS = {"manual": "cd8faf3b352277a5dda5cd7ab8c8d20217db0b23a97688449cc3a599467e6b78",
                "automatic": "647cf0c531039b1e9440ab714a4536ac4062d7d6d8641daefdfb3d8699e963f8"}
OPTIMIZED = b"Python optimization (-O/-OO) is unsupported for timing verification"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def invoke(variant, args, cwd, optimize=0):
    command = [sys.executable, "-I", "-S", "-B"]
    if optimize:
        command.append("-" + "O" * optimize)
    command.extend([str(CURRENT), variant, *map(str, args)])
    env = {"PATH": "", "LC_ALL": "C"}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    return subprocess.run(command, cwd=cwd, input=b"", env=env, capture_output=True, check=False, timeout=30)


def jsonl(rows):
    return ("".join(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n" for row in rows)).encode("ascii")


def copied_case(variant, fresh):
    raw = (variant / "paired-session-0.jsonl").read_bytes()
    copied = fresh / "paired-session-0.jsonl"
    copied.write_bytes(raw)
    errors = fresh / "paired-session-0.stderr"
    errors.write_bytes(b"")
    return raw, copied, errors


def rows_for(raw):
    return [json.loads(line) for line in raw.splitlines()]


def first_timed(rows):
    return next(row for row in rows if row.get("kind") == "pair" and row.get("timed"))


class StrictTimingSnapshotTests(unittest.TestCase):
    def reject(self, result, optimize=0):
        self.assertNotEqual(result.returncode, 0, "invalid timing data was certified")
        self.assertEqual(result.stdout, b"", "failure must never emit a verified summary")
        self.assertTrue(result.stderr)
        if optimize:
            self.assertIn(OPTIMIZED, result.stderr)

    def test_booleans_cannot_satisfy_numeric_observations(self):
        # Actual historical normal-mode RED: False == 0 and True > 0.
        for variant_name, variant in VARIANTS:
            with tempfile.TemporaryDirectory() as work:
                fresh = Path(work)
                raw, copied, _ = copied_case(variant, fresh)
                for key, wrong in (("exit_code", False), ("wall_ns", True)):
                    with self.subTest(variant=variant_name, field=key):
                        rows = rows_for(raw)
                        self.assertEqual(first_timed(rows)["target"]["exit_code"], 0)
                        first_timed(rows)["target"][key] = wrong
                        copied.write_bytes(jsonl(rows))
                        self.reject(invoke(variant_name, ["0", "--results-dir", fresh], fresh))
                self.assertEqual((variant / copied.name).read_bytes(), raw)

    def test_exact_schema_schedule_and_aggregate_rejections(self):
        def changed_row(raw, label):
            rows = rows_for(raw)
            head, pair, end = rows[0], first_timed(rows), rows[-1]
            source, target = pair["source"], pair["target"]
            if label == "duplicate-key":
                return raw.replace(b'"exit_code":0', b'"exit_code":99,"exit_code":0', 1)
            if label == "duplicate-header":
                return raw.replace(b'"session":0', b'"session":2,"session":0', 1)
            if label == "float-wall": target["wall_ns"] = 1.5
            elif label == "nan-wall": target["wall_ns"] = float("nan")
            elif label == "infinity-wall": target["wall_ns"] = float("inf")
            elif label == "negative-wall": target["wall_ns"] = -1
            elif label == "zero-wall": target["wall_ns"] = 0
            elif label == "huge-wall": target["wall_ns"] = 120_000_000_001
            elif label == "aggregate-wall":
                source["wall_ns"], target["wall_ns"] = 60_000_000_000, 60_000_000_000
            elif label == "float-exit": target["exit_code"] = 0.0
            elif label == "wrong-status": target["status"] = "failed"
            elif label == "wrong-stdout": target["stdout_sha256"] = "0" * 64
            elif label == "wrong-stderr": source["stderr_sha256"] = "0" * 64
            elif label == "extra-observation": target["extra"] = True
            elif label == "extra-pair": pair["extra"] = 1
            elif label == "header-schema-bool": head["schema_version"] = True
            elif label == "pair-session-bool": pair["session"] = False
            elif label == "pair-index-bool": pair["pair"] = False
            elif label == "timed-int": pair["timed"] = 1
            elif label == "header-count-float": head["case_count"] = 12.0
            elif label == "header-cpu-bool": head["cpu_affinity_count"] = True
            elif label == "header-hash-format": head["source_executable_sha256"] = "z" * 64
            elif label == "header-escaped-control": head["machine"] = "x86\n64"
            elif label == "header-escaped-unicode": head["machine"] = "x86\u00e9"
            elif label == "header-string-too-long": head["source_version"] = "x" * 2048
            elif label == "header-timer": head["timer"] = "other"
            elif label == "extra-header": head["unexpected"] = "x"
            elif label == "completion-int": end["all_observations_verified"] = 1
            elif label == "extra-completion": end["unknown"] = True
            elif label == "warmup-order": rows[1], rows[2] = rows[2], rows[1]
            elif label == "timed-order": rows[6], rows[7] = rows[7], rows[6]
            elif label == "balanced-wrong-order":
                counterpart = next(row for row in rows[7:-1] if row["case_id"] == pair["case_id"] and row["order"] != pair["order"])
                pair["order"], counterpart["order"] = counterpart["order"], pair["order"]
            elif label == "missing-pair": del rows[6]
            elif label == "extra-row": rows.insert(-1, pair.copy())
            elif label == "blank-line": return raw + b"\n"
            elif label == "missing-newline": return raw.rstrip(b"\n")
            elif label == "crlf": return raw.replace(b"\n", b"\r\n")
            elif label == "bom": return b"\xef\xbb\xbf" + raw
            elif label == "too-long-integer": return raw.replace(b'"wall_ns":', b'"wall_ns":999999999999999999999999999999', 1)
            elif label == "malformed": return b"not json\n" + raw
            else: raise AssertionError(label)
            return jsonl(rows)

        labels = ("duplicate-key", "duplicate-header", "float-wall", "nan-wall", "infinity-wall",
                  "negative-wall", "zero-wall", "huge-wall", "aggregate-wall", "float-exit", "wrong-status",
                  "wrong-stdout", "wrong-stderr", "extra-observation", "extra-pair", "header-schema-bool",
                  "pair-session-bool", "pair-index-bool", "timed-int", "header-count-float", "header-cpu-bool",
                  "header-hash-format", "header-escaped-control", "header-escaped-unicode", "header-string-too-long",
                  "header-timer", "extra-header", "completion-int", "extra-completion", "warmup-order",
                  "timed-order", "balanced-wrong-order", "missing-pair", "extra-row", "blank-line",
                  "missing-newline", "crlf", "bom", "too-long-integer", "malformed")
        # Run the identical matrix through the actual supported main path in
        # this fresh unittest process. Argument parsing, fixed stats hash load,
        # directory/record capture, schema/schedule/envelope checks and error
        # handling all remain real. Avoid interpreter startup per mutant; the
        # representative subprocess checks below retain CLI entry/optimization
        # behavior and the other tests still exercise the full public CLI.
        spec = importlib.util.spec_from_file_location("strict_timing_matrix_test", CURRENT)
        module = importlib.util.module_from_spec(spec)
        self.assertEqual(len(labels), 40)
        seen = []
        with patch.dict(sys.modules, {spec.name: module}):
            spec.loader.exec_module(module)
            for variant_name, variant in VARIANTS:
                with tempfile.TemporaryDirectory() as work:
                    fresh = Path(work)
                    raw, copied, _ = copied_case(variant, fresh)
                    for label in labels:
                        with self.subTest(variant=variant_name, mutation=label):
                            mutated = changed_row(raw, label)
                            self.assertNotEqual(mutated, raw)
                            copied.write_bytes(mutated)
                            seen.append((variant_name, label))
                            output, stderr = io.StringIO(), io.StringIO()
                            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(stderr):
                                exit_code = module.main([variant_name, "0", "--results-dir", str(fresh)])
                            self.assertEqual(exit_code, 1, "invalid timing data was certified or not rejected as data")
                            self.assertEqual(output.getvalue(), "", "failure must never emit a verified summary")
                            self.assertTrue(stderr.getvalue())
                    # Representative actual standalone CLI checks cover JSON,
                    # number, schedule, aggregate and unknown-field failures.
                    for label in ("duplicate-key", "float-wall", "infinity-wall", "timed-order", "aggregate-wall", "extra-observation"):
                        copied.write_bytes(changed_row(raw, label))
                        self.reject(invoke(variant_name, ["0", "--results-dir", fresh], fresh))
                    # Representative strict-schema mutations under -O/-OO must
                    # fail explicitly before any historical/data verification.
                    for label in ("duplicate-key", "infinity-wall"):
                        copied.write_bytes(changed_row(raw, label))
                        for optimize in (1, 2):
                            self.reject(invoke(variant_name, ["0", "--results-dir", fresh], fresh, optimize), optimize)
                    self.assertEqual((variant / copied.name).read_bytes(), raw)
        self.assertEqual(len(set(seen)), 80)

    def test_strict_file_boundary_and_missing_inputs(self):
        for variant_name, variant in VARIANTS:
            with tempfile.TemporaryDirectory() as work:
                fresh = Path(work)
                raw, copied, errors = copied_case(variant, fresh)
                args = ["0", "--results-dir", fresh]
                copied.write_bytes(b"x" * (1024 * 1024 + 1))
                self.reject(invoke(variant_name, args, fresh))
                copied.unlink()
                self.reject(invoke(variant_name, args, fresh))
                if os.name == "posix":
                    copied.symlink_to(variant / copied.name)
                    self.reject(invoke(variant_name, args, fresh))
                    copied.unlink()
                    os.mkfifo(copied)
                    self.reject(invoke(variant_name, args, fresh))
                    copied.unlink()
                copied.write_bytes(raw)
                errors.write_bytes(b"unexpected stderr\n")
                self.reject(invoke(variant_name, args, fresh))
                errors.unlink()
                self.reject(invoke(variant_name, args, fresh))
                if os.name == "posix":
                    errors.symlink_to(variant / errors.name)
                    self.reject(invoke(variant_name, args, fresh))
                    errors.unlink()
                errors.write_bytes(b"")
                if os.name == "posix":
                    alias = fresh / "alias"
                    alias.symlink_to(fresh, target_is_directory=True)
                    self.reject(invoke(variant_name, ["0", "--results-dir", alias], fresh))
                if variant_name == "automatic":
                    canonical = fresh / "canonical"
                    canonical.mkdir()
                    selected = canonical / "roman-gold-96.jsonl"
                    selected.write_bytes(b"not the pinned canonical oracle\n")
                    self.reject(invoke(variant_name, [*args, "--canonical-dir", canonical], fresh))
                    if os.name == "posix":
                        selected.unlink()
                        selected.symlink_to(ROOT / selected.name)
                        self.reject(invoke(variant_name, [*args, "--canonical-dir", canonical], fresh))

    def test_intact_archived_and_fresh_structural_summaries(self):
        for variant_name, variant in VARIANTS:
            archived = invoke(variant_name, ["0", "1", "2"], ROOT)
            expected = (variant / "paired-summary-three-sessions.json").read_bytes()
            self.assertEqual(sha(expected), SUMMARY_PINS[variant_name])
            self.assertEqual(archived.returncode, 0, archived.stderr)
            self.assertEqual(archived.stdout, expected)
            with tempfile.TemporaryDirectory() as work:
                fresh = Path(work)
                raw, copied, _ = copied_case(variant, fresh)
                # A nonarchived but schema-consistent synthetic timing value
                # is accepted only as internal consistency; no archived labels.
                rows = rows_for(raw)
                first_timed(rows)["target"]["wall_ns"] += 1
                rows[0]["cpu_affinity_count"] = None  # documented null allowed
                copied.write_bytes(jsonl(rows))
                new = invoke(variant_name, ["0", "--results-dir", fresh], fresh)
                self.assertEqual(new.returncode, 0, new.stderr)
                report = json.loads(new.stdout)
                self.assertEqual(report["pooled"]["pairs"], 360)
                self.assertIsNone(report["cpu_model_observed"])
                self.assertIsNone(report["visible_memory_kib"])
                self.assertIsNone(report["available_affinity_cpus"])
                self.assertEqual(report["sessions"][0]["raw_sha256"], sha(copied.read_bytes()))
                self.assertEqual((variant / copied.name).read_bytes(), raw)

    @unittest.skipUnless(os.name == "posix", "strict timing snapshot dirfd scope is POSIX")
    def test_one_capture_used_after_input_file_changes(self):
        # Load our reviewed wrapper only, not the historical source or a timing
        # worker. Instrument the actual public main path, not a surrogate.
        spec = importlib.util.spec_from_file_location("strict_timing_snapshot_test", CURRENT)
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {spec.name: module}):
            spec.loader.exec_module(module)
            for variant_name, variant in VARIANTS:
                with tempfile.TemporaryDirectory() as work:
                    fresh = Path(work)
                    raw, copied, _ = copied_case(variant, fresh)
                    clean = invoke(variant_name, ["0", "--results-dir", fresh], fresh)
                    self.assertEqual(clean.returncode, 0, clean.stderr)
                    real_read = module.read_regular_at
                    calls = []
                    rows = rows_for(raw)
                    first_timed(rows)["target"]["wall_ns"] = True
                    changed = jsonl(rows)
                    def read_and_replace(dirfd, name, limit):
                        value = real_read(dirfd, name, limit)
                        calls.append(name)
                        if name == copied.name:
                            copied.write_bytes(changed)  # after capture, before parse/stats
                        return value
                    output, stderr = io.StringIO(), io.StringIO()
                    with patch.object(module, "read_regular_at", side_effect=read_and_replace), contextlib.redirect_stdout(output), contextlib.redirect_stderr(stderr):
                        exit_code = module.main([variant_name, "0", "--results-dir", str(fresh)])
                    self.assertEqual(exit_code, 0, stderr.getvalue())
                    self.assertEqual(output.getvalue().encode("utf-8"), clean.stdout)
                    self.assertEqual(sorted(calls), sorted(["summarize_roman_timing.py", "roman-gold-96.jsonl", copied.name, "paired-session-0.stderr"]))
                    self.assertEqual(copied.read_bytes(), changed)
                    # If the invalid bytes are present before capture they must
                    # fail. An accepted result above used only the old snapshot.
                    self.reject(invoke(variant_name, ["0", "--results-dir", fresh], fresh))
                    self.assertEqual((variant / copied.name).read_bytes(), raw)


if __name__ == "__main__":
    unittest.main()
