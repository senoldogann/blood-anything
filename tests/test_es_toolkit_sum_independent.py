"""Exact MIT es-toolkit sum valid-domain differential evidence.

Source and license identity, complete source-only archived observations, and
independent mathematical gold are checked before any permitted native lane.
Only four named seeds enter migration; 293 heldouts and all malformed inputs
are exercised directly against the exported native binary, without source.
The archived source observation does not itself establish native success.
"""

import collections
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BENCHMARK = ROOT / "benchmarks" / "es-toolkit-sum"
EVIDENCE = BENCHMARK / "source-evidence"
PROFILE = "typescript/bounded-data-function/v1"
SOURCE_PIN = "57e9ff55dfefb3d0b12e700e0d7c72d6ce0ff92d9856f2b9b4796b39c2e3205b"
LICENSE_PIN = "ed68888a2a28f32a05e88f24d4d4ee75075a1bda2b6372a1f2e00fa0576a5524"
GOLD_PIN = "7806622478b86f2f44488e2d1773cb379dbb1d07176f8ac349adf58dfd81c68e"
SEED_PIN = "dfe98e95433f6db69ffe38d863218b64be724ed6a4666f555fc1492ade565e15"
INVALID_PIN = "2cc195e341dbe74d6716849b4dfcf6891fbdc14eed2e666748cd44fe16871f0b"
PROVENANCE_PIN = "9417af94a0a6d8bc4acaf75c2fb99294e61eef5411992d0248e6c1fd9207e5d5"
NEUTRAL_PIN = "0597aea28ad9711c83a8007e60a41fab2cc2c9c427b7cb52e837f735e097ba16"
EMITTED_PIN = "2b591773b1f89acb83e9133d20bc1370e8f43de81cf6a84548b7ce126f7704a7"
SOURCE_OBSERVATIONS_PIN = "7f6a21b271f5d359562b44a1fafdc730c95f49c13455c73adbc41c09d9d2e6e1"
SUMMARY_PIN = "70eadf7220bc4f2b94c739be7f6e71744cb9fa3dbf12b2d497727ad3e391c72e"
EVIDENCE_MANIFEST_PIN = "e2786b3e1e61a919852334e1b9b9e387c86c989bd03800982457304eeab280e8"
REVIEWED_STAGE_PIN = "15da5fc4ffaad66a6512423df62c75c88608e49d087882b470e6ad86123bdce0"
HISTORICAL_GATES = {
    "data_ir.py": "9094072ab60842d54c79ec4d957319e2ed3a85c9138b9a3ed509253dcfa18573",
    "typescript_data.py": "fee1e174e3971c6661f58f8e55a3f6b3ee7227f7c4c5ef385b95e93306c790d8",
    "ts_function_observation.py": "39bf98538c654f985ddc0f515a06e9e320ead377c176e09978795ac4593a8eca",
    "typescript_data_frontend.mjs": "e55cdf785bf3f124cd7f61d68c76145071e21e9a7e2551ce73d82c6bece45f37",
    "cli.py": "f8d7b859dbae9dee3650f5b711d8703514af2d68cfad9bd4c21864c33a8a2441",
    "blood_ts_data_emit.py": "d2784e995e37832cf2e3e1e0b706672d22a9b48131dcbbcdf90a44b737f50df4",
}
# Historical evidence is immutable. A future separately reviewed live gate may
# differ after a capture/runner rebase, without changing any archived receipt.
# Update only these live pins after the exact changed gate is independently
# reviewed and explicitly authorized for the same external-source scope.
LIVE_REVIEWED_GATES = {
    **HISTORICAL_GATES,
    "data_ir.py": "fda3f5da03b3a0c97476defc67451181d6f6abea4c4688a244fc7aec30ee2a5c",
    "cli.py": "54e385b359977d1fbb32528287abe5c3f0e05d5a263004127c70f3547798c4c7",
    "process_capture.py": "3cc0a2d8b8bcafe9fe058d2bc57726545204e825a2b91a7f45f6e3afaa9ccdc4",
    "__init__.py": "c3aa46d2279f0a746d94a8b0e296d07a93baf55257b5ab26b39d36a21135582f",
    "__main__.py": "307299fda7b77d22c64cb51430ec75e5f59d78e9c948786afb3b2544fe45e4b7",
    "blood_emit.py": "d6b238242015885fe67988356d6858dece62d9d18565827a0963c11a329a9278",
    "rust_source.py": "4b0daf013646cc737ecd5beefc1676d7f5fb296374ea5c43887f7fccb5bab92e",
    "blood_state_emit.py": "32d511210a915ee7e21b133ecd25259ad5bc496916ed62997cc51bc79732731c",
    "blood_data_emit.py": "0bce48bb7e2ab1fb6d04eb830e9c4eaa7610c8e526145bfead13f3d06aa7af45",
    "blood_decimal_emit.py": "586a598810f5ec530edaf7ec1d7c6dc2a2a1663c82175603222dd31e825c9e3e",
    "process_environment.py": "6eed4d4c43dfd2c2cccfcd7e6102f886fdf7154cb2f989c1e00923fbab1f67fc",
    "output_publication.py": "be53ec7c52169607e54b5c36735ee030af37658d336861f478ab333ebfbcaf3d",
    "cases.py": "89c479d1f4163b857d4ab06f64c8345312f389737e79eea812aa944a74ca3239",
    "evidence.py": "601dd76c4907d6ba2a0850decc6747db751ef26560bf7ff236150cf38c479955",
    "typescript_source.py": "ce624ad8603ca2bda55791940060344a077a634badba136b4579ce37a2ec1611",
    "python_source.py": "8449bd94382ce72c6af9c08b137bf3d26649a8da193289adc406f7c8703a3ae7",
    "frontend.py": "3c170021cdbbc08e7dfe9f1c10c0a5d14ab315700eb7c598be277b94e7cceaae",
    "typescript_data.py": "00e501126972425f06922d0bd84e7136094bc8334f903c5f992c41af21bf913d",
}
BINARY = "migrant.exe" if os.name == "nt" else "migrant"
NODE = shutil.which("node")
COMPILER = os.environ.get("BLOOD_ANYTHING_REAL_COMPILER")
TS_AVAILABLE = bool(NODE and (ROOT / "node_modules" / "typescript" / "lib" / "typescript.js").is_file())


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def git_blob(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


def verify_pinned_copy(path, captured, pin):
    """Check a private snapshot immediately before use; no hostile-host claim."""
    if digest(captured) != pin or path.is_symlink():
        raise ValueError("private snapshot identity mismatch")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("private snapshot must be a regular file")
        actual = stream.read(len(captured) + 1)
    if actual != captured or digest(actual) != pin:
        raise ValueError("private snapshot bytes differ from captured reviewed content")


def write_pinned_copy(path, captured, pin):
    if digest(captured) != pin:
        raise ValueError("captured bytes do not match reviewed pin")
    with path.open("xb") as stream:
        if stream.write(captured) != len(captured):
            raise ValueError("short private snapshot write")
    verify_pinned_copy(path, captured, pin)


def valid_transport(argv):
    return (type(argv) is list and len(argv) <= 64 and
            all(type(arg) is str and re.fullmatch(r"[0-9]{1,4}", arg, re.ASCII) for arg in argv))


def independent_wire(argv):
    # Separate decimal-place and frequency arithmetic, not project IR or parser.
    values = (sum((ord(char) - 48) * 10 ** (len(token) - i - 1) for i, char in enumerate(token)) for token in argv)
    result = sum(value * count for value, count in collections.Counter(values).items())
    return {"stdout": '{"schema":"i32","value":' + str(result) + "}\n", "stderr": "", "exit_code": 0}


def observe(argv, cwd):
    env = {"PATH": "", "LC_ALL": "C"}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    actual = subprocess.run(argv, cwd=cwd, input=b"", env=env, capture_output=True, check=False, timeout=5)
    return {"stdout": actual.stdout.decode("ascii"), "stderr": actual.stderr.decode("ascii"), "exit_code": actual.returncode}


def compact_jsonl(rows):
    return ("".join(json.dumps(row, ensure_ascii=True, separators=(",", ":")) + "\n" for row in rows)).encode("ascii")


class EsToolkitSumIndependentTests(unittest.TestCase):
    def read_pinned(self, path, pin):
        self.assertTrue(path.is_file() and not path.is_symlink(), path.name)
        raw = path.read_bytes()
        self.assertEqual(digest(raw), pin, path.name)
        return raw

    def frozen(self):
        source = self.read_pinned(BENCHMARK / "sum.ts", SOURCE_PIN)
        license_raw = self.read_pinned(BENCHMARK / "LICENSE", LICENSE_PIN)
        self.assertEqual((len(source), git_blob(source)), (551, "44343c385ca587407084d293889519f198c26dd1"))
        self.assertEqual((len(license_raw), git_blob(license_raw)), (1424, "4f8206b6a7189b76fc03e7aedaaf85c2baeaf9e3"))
        provenance = json.loads(self.read_pinned(BENCHMARK / "expected-provenance.json", PROVENANCE_PIN))
        self.assertEqual(provenance["status"], "expected-only; no source/native execution observed")
        self.assertEqual(provenance["repository"], "toss/es-toolkit")
        self.assertEqual(provenance["commit"], "b8fdd549a063400a49eb9183340519513fa6586c")
        self.assertEqual(provenance["license"], "MIT")
        self.assertEqual(provenance["source"]["sha256"], SOURCE_PIN)
        self.assertEqual(provenance["license_file"]["sha256"], LICENSE_PIN)
        self.assertEqual((provenance["valid_rows"], provenance["seed_rows"], provenance["holdout_rows"], provenance["native_only_expected_refusals"]), (297, 4, 293, 25))
        self.assertEqual((provenance["domain"]["arg_count"], provenance["domain"]["max_vector_length"], provenance["domain"]["max_arg_value"]), (None, 64, 9999))
        self.assertEqual(provenance["domain"]["max_expected_value"], 639936)
        self.assertFalse(provenance["source_executed"] or provenance["native_executed"] or provenance["compiler_run"])
        gold_raw = self.read_pinned(BENCHMARK / "valid-gold.jsonl", GOLD_PIN)
        seed_raw = self.read_pinned(BENCHMARK / "seed-cases.json", SEED_PIN)
        invalid_raw = self.read_pinned(BENCHMARK / "native-refusals.expected.jsonl", INVALID_PIN)
        for name, raw in (("valid-gold.jsonl", gold_raw), ("seed-cases.json", seed_raw), ("native-refusals.expected.jsonl", invalid_raw)):
            self.assertEqual(provenance["files"][name], {"bytes": len(raw), "sha256": digest(raw)})
        rows = [json.loads(line) for line in gold_raw.splitlines()]
        seeds = json.loads(seed_raw)
        invalid = [json.loads(line) for line in invalid_raw.splitlines()]
        self.assertEqual(len(rows), 297)
        self.assertEqual(len({tuple(row["argv"]) for row in rows}), 297)
        self.assertEqual(len({row["id"] for row in rows}), 297)
        self.assertTrue(all(row["split"] == "seed" for row in rows[:4]))
        self.assertTrue(all(row["split"] == "holdout" for row in rows[4:]))
        self.assertEqual(seeds, {"schema_version": 1, "cases": [{key: row[key] for key in ("id", "argv", "expected")} for row in rows[:4]]})
        self.assertEqual([row["id"] for row in rows[:4]], ["seed-empty", "seed-three-items", "seed-full-max", "seed-leading-zero"])
        self.assertEqual(rows[0]["argv"], [])
        self.assertEqual(rows[2]["argv"], ["9999"] * 64)
        self.assertEqual(rows[2]["expected"]["stdout"], '{"schema":"i32","value":639936}\n')
        self.assertEqual(dict(collections.Counter(row["category"] for row in rows[4:])), provenance["holdout_categories"])
        for row in rows:
            self.assertTrue(valid_transport(row["argv"]), row["id"])
            self.assertEqual(row["expected"], independent_wire(row["argv"]), row["id"])
        self.assertEqual(len(invalid), 25)
        self.assertEqual(len({tuple(row["argv"]) for row in invalid}), 25)
        for row in invalid:
            self.assertFalse(valid_transport(row["argv"]))
            self.assertEqual(row["observation_scope"], "native-only-expected")
            self.assertEqual(row["expected"], {"stdout": "", "stderr": "outside declared integer transport\n", "exit_code": 126})

        self.assertEqual({path.name for path in EVIDENCE.iterdir()}, {"MANIFEST.sha256", "neutral.json", "source-observations.jsonl", "source-summary.json"})
        manifest = self.read_pinned(EVIDENCE / "MANIFEST.sha256", EVIDENCE_MANIFEST_PIN)
        summary_raw = self.read_pinned(EVIDENCE / "source-summary.json", SUMMARY_PIN)
        neutral = self.read_pinned(EVIDENCE / "neutral.json", NEUTRAL_PIN)
        observed_raw = self.read_pinned(EVIDENCE / "source-observations.jsonl", SOURCE_OBSERVATIONS_PIN)
        expected_manifest = "".join(f"{digest(raw)}  {name}\n" for name, raw in sorted({"neutral.json": neutral, "source-observations.jsonl": observed_raw, "source-summary.json": summary_raw}.items())).encode("ascii")
        self.assertEqual(manifest, expected_manifest)
        summary = json.loads(summary_raw)
        self.assertEqual(summary["status"], "source-only matched expected; native not run")
        self.assertEqual(summary["source_executed_scope"], "exact-original-module-valid-domain")
        self.assertIs(summary["source_executed"], True)
        self.assertIs(summary["native_executed"], False)
        self.assertIs(summary["target_compiled"], False)
        self.assertIs(summary["runtime_isolation_verified"], False)
        self.assertEqual(summary["observed_valid_cases"], 297)
        self.assertEqual(summary["seed_cases_observed"], 4)
        self.assertEqual(summary["heldout_source_cases_observed"], 293)
        self.assertEqual(summary["native_only_expected_refusals"], 25)
        self.assertEqual(summary["native_only_refusals_observed"], 0)
        self.assertEqual(summary["source_runtime_version"], "v24.24.0")
        self.assertEqual(summary["source_adapter_version"], "6.0.3")
        self.assertEqual(summary["reviewed_gate_sha256"], HISTORICAL_GATES)
        self.assertEqual(summary["reviewed_stage_manifest_sha256"], REVIEWED_STAGE_PIN)
        self.assertEqual(summary["source_sha256"], SOURCE_PIN)
        self.assertEqual(summary["license_sha256"], LICENSE_PIN)
        self.assertEqual(summary["frozen_gold_sha256"], GOLD_PIN)
        self.assertEqual(summary["source_observations_sha256"], SOURCE_OBSERVATIONS_PIN)
        self.assertEqual(summary["neutral_sha256"], NEUTRAL_PIN)
        self.assertEqual(summary["emitted_source_sha256"], EMITTED_PIN)
        self.assertEqual(summary["static_bounds"], {"max_work": 526, "max_result_cells": 1, "max_output_bytes": 32})
        observations = [json.loads(line) for line in observed_raw.splitlines()]
        self.assertEqual(len(observations), 297)
        for row, observed in zip(rows, observations, strict=True):
            self.assertEqual({key: observed[key] for key in ("id", "split", "argv", "expected")}, {key: row[key] for key in ("id", "split", "argv", "expected")})
            self.assertEqual(observed["source"], row["expected"])
            self.assertIsNone(observed["native"])
            self.assertEqual(observed["source_stdout_sha256"], digest(observed["source"]["stdout"].encode("ascii")))
            self.assertEqual(observed["source_stderr_sha256"], digest(b""))
        return source, license_raw, rows, invalid, observations

    def require_reviewed_gate(self):
        # Executing this exact upstream snapshot is independently scoped to the
        # reviewed gate. A later gate change requires renewed review; do not
        # silently relax this pin or edit the archived source evidence.
        for name, digest_pin in LIVE_REVIEWED_GATES.items():
            self.read_pinned(ROOT / "blood_anything" / name, digest_pin)

    def static_preflight(self, source):
        self.require_reviewed_gate()
        from blood_anything import cli
        from blood_anything.data_ir import TsDomain, Program, Function, VectorT, I32, Let, Lit, Fold, Ref, I32Binary, Certificate, check_ts_data, _admit_ts_case_argv
        from blood_anything.typescript_data import decode_ts_data_response
        from blood_anything.blood_ts_data_emit import emit_blood_ts_data
        domain = TsDomain(None, 9999, 64)
        expected_program = Program((Function((VectorT(I32),), I32,
            Let(Lit(0), Let(Fold(Ref(0), Ref(1), I32Binary("+", Ref(2), Ref(3))), Ref(2)))),), 0)
        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            settings = {}
            node, environment = cli._typescript_runtime(directory, settings, strict=True)
            self.assertEqual(settings["source_runtime_version"], "v24.24.0")
            neutral = cli._run([node, str(ROOT / "blood_anything" / "typescript_data_frontend.mjs")], directory, source, environment=environment)
            self.assertEqual((neutral.exit_code, neutral.error, neutral.stderr), (0, None, b""))
            self.assertEqual(digest(neutral.stdout), NEUTRAL_PIN)
            program = decode_ts_data_response(neutral, source, "sum", domain)
            self.assertEqual(program, expected_program)
            certificate, validate = _admit_ts_case_argv(program, domain)
            self.assertEqual(certificate, Certificate(526, 1, 32))
            self.assertEqual(check_ts_data(program, domain), certificate)
            emitted = emit_blood_ts_data(program, domain).encode("utf-8")
            self.assertEqual((digest(emitted), len(emitted)), (EMITTED_PIN, 3561))
        return validate

    def test_private_copy_uses_captured_bytes_without_clobber(self):
        # Harmless authored bytes model a source/seed snapshot; nothing runs.
        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            original = directory / "original.fixture"
            captured = b"reviewed harmless fixture"
            original.write_bytes(captured)
            observed = original.read_bytes()
            original.write_bytes(b"new unrelated contents")
            snapshot = directory / "private.fixture"
            write_pinned_copy(snapshot, observed, digest(observed))
            verify_pinned_copy(snapshot, captured, digest(captured))
            self.assertEqual(original.read_bytes(), b"new unrelated contents")
            with self.assertRaises(FileExistsError):
                write_pinned_copy(snapshot, b"different bytes", digest(b"different bytes"))
            self.assertEqual(snapshot.read_bytes(), captured)
            absent = directory / "wrong-pin.fixture"
            with self.assertRaises(ValueError):
                write_pinned_copy(absent, captured, "0" * 64)
            self.assertFalse(absent.exists())

    def test_private_snapshot_preexecution_rejects_replaced_or_changed_file(self):
        # Harmless nonexecutable bytes; the actual pre-invocation gate is tested
        # without running an original source, compiler, or native executable.
        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            captured = b"model-artifact-bytes"
            path = directory / "private-artifact"
            write_pinned_copy(path, captured, digest(captured))
            verify_pinned_copy(path, captured, digest(captured))
            changed = b"other-artifact-bytes"
            self.assertEqual(len(changed), len(captured))
            path.write_bytes(changed)
            with self.assertRaises(ValueError):
                verify_pinned_copy(path, captured, digest(captured))
            path.write_bytes(captured + b"extra")
            with self.assertRaises(ValueError):
                verify_pinned_copy(path, captured, digest(captured))
            path.unlink()
            if os.name == "posix":
                original = directory / "matching-other-file"
                original.write_bytes(captured)
                path.symlink_to(original)
                with self.assertRaises(ValueError):
                    verify_pinned_copy(path, captured, digest(captured))
                path.unlink()
                os.mkfifo(path)
                with self.assertRaises(ValueError):
                    verify_pinned_copy(path, captured, digest(captured))
                self.assertEqual(original.read_bytes(), captured)

    def test_archived_source_only_evidence_exact_and_complete(self):
        # Data-only: no uploaded, upstream, or generated source is executed.
        self.frozen()

    @unittest.skipUnless(TS_AVAILABLE, "requires pinned Node24.24/TypeScript parser for static admission")
    def test_exact_original_static_admission_and_emission(self):
        source, _, rows, invalid, _ = self.frozen()
        validate = self.static_preflight(source)
        from blood_anything.python_source import UnsupportedSource
        for row in rows:
            validate(tuple(row["argv"]))
        # Only the static transport validator sees invalid inputs, never the
        # original function, source observer or a compiler.
        for row in invalid:
            with self.subTest(case=row["id"]):
                with self.assertRaises(UnsupportedSource):
                    validate(tuple(row["argv"]))
        self.require_reviewed_gate()

    @unittest.skipUnless(TS_AVAILABLE and COMPILER, "requires actual Node24.24/parser/Blood for pinned external sum")
    def test_native_exact_sum_seed_and_holdouts(self):
        source, license_raw, rows, invalid, observations = self.frozen()
        validate = self.static_preflight(source)
        for row in rows:
            validate(tuple(row["argv"]))
        self.require_reviewed_gate()
        seed_raw = self.read_pinned(BENCHMARK / "seed-cases.json", SEED_PIN)
        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            output = directory / "out"
            private_source, private_seed = directory / "sum.ts", directory / "seed-cases.json"
            write_pinned_copy(private_source, source, SOURCE_PIN)
            write_pinned_copy(private_seed, seed_raw, SEED_PIN)
            # Run only the already captured exact reviewed bytes, not a later
            # reopening of the live benchmark's source or case manifest.
            self.require_reviewed_gate()
            verify_pinned_copy(private_source, source, SOURCE_PIN)
            verify_pinned_copy(private_seed, seed_raw, SEED_PIN)
            result = subprocess.run([sys.executable, "-B", "-m", "blood_anything", "migrate", str(private_source),
                "--out", str(output), "--profile", PROFILE, "--function", "sum", "--max-vector-length", "64", "--max-arg-value", "9999",
                "--cases", str(private_seed), "--blood", COMPILER], cwd=ROOT, capture_output=True, check=False, timeout=150)
            verify_pinned_copy(private_source, source, SOURCE_PIN)
            verify_pinned_copy(private_seed, seed_raw, SEED_PIN)
            self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
            receipt_raw = (output / "receipt.json").read_bytes()
            receipt = json.loads(receipt_raw)
            self.assertEqual(receipt["status"], "verified")
            self.assertEqual(receipt["profile"], PROFILE)
            self.assertEqual(receipt["observation"], "typescript-typed-function-result/v1")
            self.assertEqual(receipt["source_executed_scope"], "exact-original-module-valid-domain")
            self.assertIs(receipt["module_initialized"], True)
            self.assertEqual(receipt["source_runtime_version"], "v24.24.0")
            self.assertEqual(receipt["source_adapter_version"], "6.0.3")
            self.assertEqual(receipt["function"], "sum")
            self.assertEqual(receipt["result_schema"], "i32")
            self.assertEqual(receipt["source_sha256"], SOURCE_PIN)
            self.assertEqual(receipt["cases_manifest_sha256"], SEED_PIN)
            self.assertEqual(receipt["case_count"], 4)
            self.assertEqual([row["id"] for row in receipt["cases"]], [row["id"] for row in rows[:4]])
            self.assertTrue(all(row["status"] == "verified" and row["source_executed"] and row["native_executed"] and not row["mismatches"] for row in receipt["cases"]))
            self.assertIs(receipt["source_executed"], True)
            self.assertIs(receipt["native_executed"], True)
            self.assertIs(receipt["target_compiled"], True)
            self.assertIs(receipt["runtime_isolation_verified"], False)
            self.assertEqual(receipt["mismatches"], [])
            self.assertEqual(receipt["static_bounds"], {"arg_count": None, "max_vector_length": 64, "max_arg_value": 9999,
                "max_work": 526, "max_result_cells": 1, "max_output_bytes": 32})
            self.assertEqual(receipt["target_source_sha256"], EMITTED_PIN)
            self.assertEqual(digest((output / "main.blood").read_bytes()), EMITTED_PIN)
            self.assertEqual(digest((output / "package.blood").read_bytes()), receipt["target_manifest_sha256"])
            artifact = output / BINARY
            self.assertTrue(artifact.is_file() and not artifact.is_symlink())
            artifact_raw = artifact.read_bytes()
            self.assertEqual(digest(artifact_raw), receipt["binary_sha256"])
            verify_pinned_copy(artifact, artifact_raw, receipt["binary_sha256"])
            native_dir = directory / "native-only"
            native_dir.mkdir()
            executable = native_dir / BINARY
            write_pinned_copy(executable, artifact_raw, receipt["binary_sha256"])
            executable.chmod(0o700)
            observed_native = []
            # Confirm the captured, executable snapshot again immediately
            # before its first direct native invocation, not only after it.
            verify_pinned_copy(executable, artifact_raw, receipt["binary_sha256"])
            for row, prior_source in zip(rows, observations, strict=True):
                with self.subTest(case=row["id"], argv=row["argv"]):
                    actual = observe([str(executable), *row["argv"]], native_dir)
                    self.assertEqual(actual, row["expected"])
                    self.assertEqual(actual, prior_source["source"])
                    observed_native.append({"id": row["id"], "split": row["split"], "argv": row["argv"], "expected": row["expected"], "source": prior_source["source"], "native": actual})
            observed_refusals = []
            for row in invalid:
                with self.subTest(invalid=row["id"]):
                    actual = observe([str(executable), *row["argv"]], native_dir)
                    self.assertEqual(actual, row["expected"])
                    observed_refusals.append({"id": row["id"], "argv": row["argv"], "expected": row["expected"], "native": actual})
            self.assertEqual((len(observed_native), len(observed_refusals)), (297, 25))
            verify_pinned_copy(executable, artifact_raw, receipt["binary_sha256"])
            verify_pinned_copy(artifact, artifact_raw, receipt["binary_sha256"])
            self.assertEqual(list(native_dir.iterdir()), [executable])
            verify_pinned_copy(private_source, source, SOURCE_PIN)
            verify_pinned_copy(private_seed, seed_raw, SEED_PIN)
            self.assertEqual(self.read_pinned(BENCHMARK / "sum.ts", SOURCE_PIN), source)
            self.assertEqual(self.read_pinned(BENCHMARK / "LICENSE", LICENSE_PIN), license_raw)
            self.assertEqual(self.read_pinned(BENCHMARK / "seed-cases.json", SEED_PIN), seed_raw)
            self.require_reviewed_gate()
            # This small result line is emitted only after actual native checks.
            # It is separate from the historical source-only evidence and does
            # not imply whole-module/package migration or a speed comparison.
            print("ES_TOOLKIT_SUM_NATIVE_RESULT " + json.dumps({
                "valid_unique_cases": 297, "migration_seed_cases": 4, "native_heldouts": 293,
                "native_only_refusals": 25, "source_observations_sha256": SOURCE_OBSERVATIONS_PIN,
                "native_comparison_records_sha256": digest(compact_jsonl(observed_native)),
                "native_refusal_records_sha256": digest(compact_jsonl(observed_refusals)),
                "receipt_sha256": digest(receipt_raw), "binary_sha256": receipt["binary_sha256"],
                "source_sha256": SOURCE_PIN, "emitted_source_sha256": EMITTED_PIN,
                "source_runtime_version": receipt["source_runtime_version"], "compiler_version": receipt["compiler_version"],
                "live_reviewed_gate_sha256": LIVE_REVIEWED_GATES,
            }, sort_keys=True, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    unittest.main()
