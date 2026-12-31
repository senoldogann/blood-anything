"""Contract checks for the real command; no compiler is simulated."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class MigrationCLITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source.py"
        self.out = self.root / "port"
        self.missing = self.root / "does-not-exist"

    def migrate(self):
        return subprocess.run(
            [sys.executable, "-B", "-m", "blood_anything", "migrate", str(self.source),
             "--out", str(self.out), "--blood", str(self.missing)],
            cwd=ROOT, capture_output=True, timeout=15, check=False,
        )

    def receipt(self):
        return json.loads((self.out / "receipt.json").read_text())

    def test_missing_compiler_preserves_source_and_never_awards_a_pass(self):
        original = b"print(6 * 7)\n"
        self.source.write_bytes(original)
        result = self.migrate()
        self.assertEqual(result.returncode, 3, result.stderr)
        receipt = self.receipt()
        self.assertEqual(receipt["status"], "not_run")
        self.assertEqual(receipt["source_sha256"], hashlib.sha256(original).hexdigest())
        self.assertTrue(receipt["source_executed"])
        self.assertFalse(receipt["target_compiled"])
        self.assertFalse(receipt["native_executed"])
        self.assertFalse(receipt["runtime_isolation_verified"])
        self.assertNotEqual(receipt["reason"], "")
        self.assertEqual(self.source.read_bytes(), original)
        self.assertTrue((self.out / "main.blood").is_file())

    def test_rejects_complete_program_with_one_unsupported_statement(self):
        self.source.write_text("print(7)\npass\n")
        result = self.migrate()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(self.receipt()["status"], "unsupported")
        self.assertFalse(self.receipt()["source_executed"])
        self.assertFalse((self.out / "main.blood").exists())

    @unittest.skipUnless(os.environ.get("BLOOD_ANYTHING_REAL_COMPILER"), "native compiler unavailable")
    def test_build_uses_private_source_snapshot_and_detects_changed_publication(self):
        from blood_anything import cli

        self.source.write_text("print( 6 * 7 )")
        invoke, native_used_exported_path = cli._run, []
        def intervene(argv, cwd, *args, **kwargs):
            if "--version" in argv:
                (self.out / "main.blood").write_text("unrelated in-progress edit")
            if len(argv) == 1 and Path(argv[0]).name == cli.BINARY:
                native_used_exported_path.append(Path(argv[0]).parent == self.out)
            return invoke(argv, cwd, *args, **kwargs)

        with patch.object(cli, "_run", side_effect=intervene):
            rc = cli.migrate(self.source, self.out, os.environ["BLOOD_ANYTHING_REAL_COMPILER"])
        receipt = self.receipt()
        self.assertEqual(rc, 1)
        self.assertEqual(receipt["status"], "failed")
        self.assertTrue(receipt["target_compiled"], receipt)
        self.assertTrue(receipt["native_executed"], receipt)
        self.assertEqual(native_used_exported_path, [False])
        self.assertFalse((self.out / cli.BINARY).exists())
        self.assertIn("changed", receipt["reason"])

    def test_existing_directory_and_marker_are_preserved(self):
        self.source.write_text("print(0)")
        self.out.mkdir()
        (self.out / "receipt.json").write_text("mine")
        result = self.migrate()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.out / "receipt.json").read_text(), "mine")
        self.assertFalse((self.out / "main.blood").exists())

    def test_invalid_utf8_yields_actionable_receipt(self):
        self.source.write_bytes(b"\xff")
        result = self.migrate()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(self.receipt()["status"], "unsupported")
        self.assertIn("UTF-8", self.receipt()["reason"])

    def test_source_encoding_must_agree_with_admitted_text(self):
        self.source.write_bytes(b"# coding: latin-1\nprint(7)\n")
        result = self.migrate()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse(self.receipt()["source_executed"])
        self.assertIn("UTF-8", self.receipt()["reason"])

    def test_bare_cr_second_line_codec_is_checked_before_execution(self):
        self.source.write_bytes(b"\r# coding: utf-16\rprint(1)\r")
        result = self.migrate()
        self.assertEqual(result.returncode, 2, result.stderr)
        receipt = self.receipt()
        self.assertIn("UTF-8", receipt["reason"])
        self.assertFalse(receipt["source_executed"])
        self.assertFalse((self.out / "main.blood").exists())

    def test_bare_cr_utf8_cookie_preserves_exact_observed_source_snapshot(self):
        original = b"\r# coding: utf-8\rprint(1)\r"
        self.source.write_bytes(original)
        self.assertEqual(self.migrate().returncode, 3)  # intentionally missing compiler
        receipt = self.receipt()
        self.assertTrue(receipt["source_executed"])
        self.assertEqual(receipt["source_sha256"], hashlib.sha256(original).hexdigest())
        self.assertEqual(self.source.read_bytes(), original)

    def test_large_source_is_rejected_without_emitting(self):
        self.source.write_bytes(b" " * 20480 + b"print(0)")
        result = self.migrate()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(self.receipt()["status"], "unsupported")
        self.assertFalse((self.out / "main.blood").exists())


if __name__ == "__main__":
    unittest.main()
