"""Public-CLI, synthetic, independent regression suite.

If the reviewed native compiler is available, set BLOOD_ANYTHING_REAL_COMPILER
to its absolute path for the native lane. The no-compiler lane is unconditional.
These are fixed regression cases, not a secret post-publication holdout.
"""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
REAL_COMPILER = os.environ.get("BLOOD_ANYTHING_REAL_COMPILER")


class IndependentMigrationContract(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)

    def invoke(self, contents, tag, compiler=None):
        source = self.work / (tag + ".py")
        source.write_bytes(contents)
        output = self.work / (tag + "-result")
        command = [
            sys.executable, "-m", "blood_anything", "migrate", str(source),
            "--out", str(output), "--blood",
            str(compiler or self.work / "intentionally-missing-compiler"),
        ]
        run = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=30, check=False)
        self.assertEqual(source.read_bytes(), contents, "migration modified its source")
        return run, output

    def assert_receipt(self, run, output, status, code):
        self.assertEqual(run.returncode, code, (run.stdout, run.stderr))
        receipt = json.loads((output / "receipt.json").read_bytes())
        self.assertEqual(receipt["status"], status, receipt)
        return receipt

    def test_explicit_missing_compiler_does_not_certify_an_emitted_candidate(self):
        run, output = self.invoke(b"print(17 - 8)\n", "alpha")
        self.assert_receipt(run, output, "not_run", 3)
        self.assertTrue((output / "main.blood").read_bytes())

    def test_different_programs_get_distinct_candidates_and_renaming_is_not_semantics(self):
        outcomes = []
        for tag, program in (("x", b"print(20 - 3)\n"),
                             ("y", b"print(20 - 4)\n"),
                             ("z", b"print(20 - 3)\n")):
            run, output = self.invoke(program, tag)
            self.assert_receipt(run, output, "not_run", 3)
            outcomes.append((output / "main.blood").read_bytes())
        # Fresh names cannot be used as evidence of different program behavior.
        # The canonical output fixture has no path-dependent code.
        self.assertNotEqual(outcomes[0], outcomes[1])
        self.assertEqual(outcomes[0], outcomes[2])

    def test_intermediate_overflow_is_unsupported_even_if_result_fits(self):
        run, output = self.invoke(b"print((2147483647 + 1) - 1)\n", "overflow")
        self.assert_receipt(run, output, "unsupported", 2)
        self.assertFalse((output / "main.blood").exists())

    def test_unknown_code_is_rejected_without_running_the_input(self):
        marker = self.work / "must-not-exist"
        contents = f"open({str(marker)!r}, 'w').close()\nprint(12)\n".encode()
        run, output = self.invoke(contents, "unsupported")
        self.assertFalse(marker.exists(), "unsupported source was executed")
        self.assert_receipt(run, output, "unsupported", 2)
        self.assertFalse((output / "main.blood").exists())

    @unittest.skipUnless(REAL_COMPILER, "real Blood verification not run: set BLOOD_ANYTHING_REAL_COMPILER")
    def test_native_migration_matches_independent_process_gold(self):
        for tag, program, expected in (("left", b"print(11 - (3 + 5))\n", b"3\n"),
                                       ("right", b"print((12 - 2) * 3)\n", b"30\n")):
            with self.subTest(tag=tag):
                run, output = self.invoke(program, tag, REAL_COMPILER)
                self.assert_receipt(run, output, "verified", 0)
                # Recompile exactly the emitted target outside the migration tool.
                # This lane must never substitute the source program as a runner.
                isolated = self.work / (tag + "-independent")
                isolated.mkdir()
                target = isolated / "main.blood"
                target.write_bytes((output / "main.blood").read_bytes())
                (isolated / "package.blood").write_bytes((output / "package.blood").read_bytes())
                native = isolated / ("check.exe" if os.name == "nt" else "check")
                built = subprocess.run(
                    [REAL_COMPILER, "build", "migrant.main", "-o", str(native), "--offline"],
                    cwd=isolated, capture_output=True, check=False, timeout=90,
                )
                self.assertEqual(built.returncode, 0, (built.stdout, built.stderr))
                # Do not let the target find commands through PATH. This is
                # hygiene for this bounded fixture, not a hermetic sandbox.
                process = subprocess.run(
                    [str(native)], cwd=isolated, env={"PATH": "", "LC_ALL": "C"},
                    capture_output=True, check=False, timeout=5,
                )
                self.assertEqual((process.stdout, process.stderr, process.returncode),
                                 (expected, b"", 0))
