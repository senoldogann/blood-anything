"""Deterministic publication faults on real local files, not a native-build claim.

Only trusted tool observations are modeled; every copy, staged file, receipt,
publication and cleanup under test uses the real production filesystem logic.
ENOSPC is injected at the failing operation, never by filling the disk.
"""

import contextlib
import errno
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
import unittest
from unittest.mock import patch

from blood_anything import cli
from blood_anything.evidence import Observation


SOURCE = b"print(6 * 7)\n"
BINARY_BYTES = b"\x00fixture native bytes\xff"  # modeled build, never executed
OTHER = b"unrelated sibling must survive"
FOREIGN = b"preexisting or concurrently replaced record"


def disk_full():
    return OSError(errno.ENOSPC, "No space left on device")


class OutputPublicationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source.py"
        self.source.write_bytes(SOURCE)
        self.output = self.root / "out"
        self.compiler = str(self.root / "modeled-blood")
        self.binary = self.output / cli.BINARY
        self.receipt = self.output / "receipt.json"
        self.sibling = self.output / "unrelated.txt"
        self.target_hook = lambda: None

    def _modeled_tool(self, argv, cwd, stdin=b"", timeout=15, *, environment=None):
        # The source/native observations are intentionally modeled here; these
        # are publication failures, not compiler or migration equivalence tests.
        if argv[0] == self.compiler and argv[1:] == ["--version"]:
            return Observation(b"blood 0.0.28\n", b"", 0)
        if argv[0] == self.compiler and argv[1] == "build":
            Path(argv[argv.index("-o") + 1]).write_bytes(BINARY_BYTES)
            return Observation(b"", b"", 0)
        if len(argv) == 1 and Path(argv[0]).name == cli.BINARY:
            self.assertEqual(Path(argv[0]).read_bytes(), BINARY_BYTES)
            self.sibling.write_bytes(OTHER)
            self.target_hook()
            return Observation(b"42\n", b"", 0)
        self.assertEqual(stdin, SOURCE)
        return Observation(b"42\n", b"", 0)

    def migrate(self):
        stderr = io.StringIO()
        with patch.object(cli, "_run", side_effect=self._modeled_tool), contextlib.redirect_stderr(stderr):
            code = cli.migrate(self.source, self.output, self.compiler)
        self.assertEqual(self.source.read_bytes(), SOURCE)
        self.assertEqual(self.sibling.read_bytes(), OTHER)
        return code, stderr.getvalue()

    def assert_only_expected_files(self, *names):
        self.assertEqual({p.name for p in self.output.iterdir()},
                         {"main.blood", "package.blood", "unrelated.txt", *names})

    def assert_failed_receipt(self):
        row = json.loads(self.receipt.read_bytes())
        self.assertEqual(row["status"], "failed", row)
        self.assertNotIn("binary_sha256", row)
        self.assertTrue(row["source_executed"] and row["native_executed"])
        self.assert_only_expected_files("receipt.json")
        self.assertFalse(self.binary.exists())
        return row

    def test_partial_binary_copy_enospc_is_not_published(self):
        def partial(source, destination, *args, **kwargs):
            destination.write(source.read(3))
            raise disk_full()
        with patch.object(shutil, "copyfileobj", side_effect=partial) as copying:
            code, _ = self.migrate()
        self.assertEqual(copying.call_count, 1)
        self.assertEqual(code, 1)
        self.assertIn("No space", self.assert_failed_receipt()["reason"])

    def test_short_binary_copy_digest_mismatch_is_not_published(self):
        def short(source, destination, *args, **kwargs):
            destination.write(source.read(3))
        with patch.object(shutil, "copyfileobj", side_effect=short) as copying:
            code, _ = self.migrate()
        self.assertEqual(copying.call_count, 1)
        self.assertEqual(code, 1)
        self.assertIn("differs", self.assert_failed_receipt()["reason"])

    def _is_output_name(self, path, final):
        return path.parent == self.output and (path.name == final or path.name.startswith("." + final + "."))

    def test_binary_chmod_failure_is_not_published(self):
        normal = Path.chmod
        hits = []
        def fail(path, mode, *args, **kwargs):
            if self._is_output_name(path, cli.BINARY):
                hits.append(path)
                raise disk_full()
            return normal(path, mode, *args, **kwargs)
        with contextlib.ExitStack() as patches:
            patches.enter_context(patch.object(Path, "chmod", fail))
            if hasattr(os, "fchmod"):
                normal_fd = os.fchmod
                def fail_fd(fd, mode):
                    for path in self.output.iterdir():
                        if self._is_output_name(path, cli.BINARY) and os.path.samestat(os.fstat(fd), path.lstat()):
                            hits.append(path)
                            raise disk_full()
                    return normal_fd(fd, mode)
                patches.enter_context(patch.object(os, "fchmod", fail_fd))
            code, _ = self.migrate()
        self.assertEqual(len(hits), 1)
        self.assertEqual(code, 1)
        self.assertIn("No space", self.assert_failed_receipt()["reason"])

    def _fault_after_open(self, stream, fault):
        @contextlib.contextmanager
        def wrapper():
            with stream:
                if fault in ("partial", "short"):
                    class Partial:
                        def fileno(self):
                            return stream.fileno()

                        def write(self, data):
                            count = stream.write(data[:3])
                            if fault == "short":
                                return count
                            raise disk_full()
                    yield Partial()
                else:
                    yield stream
            if fault == "close":
                raise disk_full()
        return wrapper()

    def _fail_file_writer(self, name, fault):
        normal = Path.open
        hits = []
        def fail(path, mode="r", *args, **kwargs):
            if self._is_output_name(path, name) and any(ch in mode for ch in "xwa"):
                hits.append(path)
                if fault == "open":
                    raise disk_full()
                return self._fault_after_open(normal(path, mode, *args, **kwargs), fault)
            return normal(path, mode, *args, **kwargs)
        return patch.object(Path, "open", fail), hits

    def test_binary_close_failure_is_not_published(self):
        fault, hits = self._fail_file_writer(cli.BINARY, "close")
        with fault:
            code, _ = self.migrate()
        self.assertEqual(len(hits), 1)
        self.assertEqual(code, 1)
        self.assertIn("No space", self.assert_failed_receipt()["reason"])

    def _assert_receipt_failure(self, failure):
        fault, hits = self._fail_file_writer("receipt.json", failure)
        with fault:
            code, diagnostics = self.migrate()
        self.assertEqual(len(hits), 1, "receipt writer fault must actually fire")
        self.assertEqual(code, 1)
        self.assertIn("No space", diagnostics)
        self.assertFalse(self.receipt.exists(), "partial receipt must not be public")
        self.assertFalse(self.binary.exists(), "verified-looking executable without a valid receipt")
        self.assert_only_expected_files()

    def test_receipt_open_failure_leaves_no_public_binary(self):
        self._assert_receipt_failure("open")

    def test_receipt_partial_write_leaves_no_public_binary_or_receipt(self):
        self._assert_receipt_failure("partial")

    def test_receipt_close_failure_leaves_no_public_binary_or_receipt(self):
        self._assert_receipt_failure("close")

    def test_receipt_short_write_is_not_published(self):
        fault, hits = self._fail_file_writer("receipt.json", "short")
        with fault:
            code, diagnostics = self.migrate()
        self.assertEqual(len(hits), 1)
        self.assertEqual(code, 1)
        self.assertTrue(diagnostics)
        self.assertFalse(self.binary.exists())
        self.assertFalse(self.receipt.exists())
        self.assert_only_expected_files()

    def test_binary_publication_link_failure_writes_only_failed_receipt(self):
        normal = os.link
        hits = []
        def fail(src, dst, *args, **kwargs):
            if Path(dst) == self.binary:
                hits.append(dst)
                raise disk_full()
            return normal(src, dst, *args, **kwargs)
        with patch.object(os, "link", fail):
            code, _ = self.migrate()
        self.assertEqual(len(hits), 1, "publication fault must fire")
        self.assertEqual(code, 1)
        self.assertIn("No space", self.assert_failed_receipt()["reason"])

    def test_receipt_publication_link_failure_rolls_back_own_binary(self):
        normal = os.link
        hits = []
        def fail(src, dst, *args, **kwargs):
            if Path(dst) == self.receipt:
                hits.append(dst)
                self.assertEqual(self.binary.read_bytes(), BINARY_BYTES)
                raise disk_full()
            return normal(src, dst, *args, **kwargs)
        with patch.object(os, "link", fail):
            code, diagnostics = self.migrate()
        self.assertEqual(len(hits), 1, "publication fault must fire")
        self.assertEqual(code, 1)
        self.assertIn("No space", diagnostics)
        self.assertFalse(self.binary.exists())
        self.assertFalse(self.receipt.exists())
        self.assert_only_expected_files()

    def test_binary_link_takes_effect_then_reports_error(self):
        normal = os.link
        hits = []
        def link_then_fail(src, dst, *args, **kwargs):
            normal(src, dst, *args, **kwargs)
            if Path(dst) == self.binary:
                hits.append(dst)
                self.assertEqual(self.binary.read_bytes(), BINARY_BYTES)
                raise disk_full()
        with patch.object(os, "link", link_then_fail):
            code, _ = self.migrate()
        self.assertEqual(len(hits), 1)
        self.assertEqual(code, 1)
        self.assertIn("No space", self.assert_failed_receipt()["reason"])

    def test_receipt_link_takes_effect_then_reports_error(self):
        normal = os.link
        hits = []
        def link_then_fail(src, dst, *args, **kwargs):
            normal(src, dst, *args, **kwargs)
            if Path(dst) == self.receipt:
                hits.append(dst)
                self.assertEqual(json.loads(self.receipt.read_bytes())["status"], "verified")
                raise disk_full()
        with patch.object(os, "link", link_then_fail):
            code, diagnostics = self.migrate()
        self.assertEqual(len(hits), 1)
        self.assertEqual(code, 1)
        self.assertIn("No space", diagnostics)
        self.assertFalse(self.binary.exists())
        self.assertFalse(self.receipt.exists(), "verified-looking receipt left after ambiguous publication")
        self.assert_only_expected_files()

    def test_same_inode_receipt_collision_does_not_create_dangling_receipt(self):
        normal = os.link
        hits = []
        def alias_then_collide(src, dst, *args, **kwargs):
            normal(src, dst, *args, **kwargs)
            if Path(dst) == self.receipt:
                hits.append(dst)
                raise FileExistsError(errno.EEXIST, "File exists")
        with patch.object(os, "link", alias_then_collide):
            code, diagnostics = self.migrate()
        self.assertEqual(len(hits), 1)
        self.assertEqual(code, 1)
        self.assertIn("File exists", diagnostics)
        self.assertEqual(json.loads(self.receipt.read_bytes())["binary_sha256"], sha256(BINARY_BYTES).hexdigest())
        self.assertTrue(self.binary.is_file(), "conservative collision preservation left a dangling receipt")
        self.assertEqual(self.binary.read_bytes(), BINARY_BYTES)
        self.assert_only_expected_files(cli.BINARY, "receipt.json")

    def test_receipt_effect_error_with_failed_cleanup_keeps_matching_binary(self):
        normal_link = os.link
        normal_unlink = Path.unlink
        hits = []
        def link_then_fail(src, dst, *args, **kwargs):
            normal_link(src, dst, *args, **kwargs)
            if Path(dst) == self.receipt:
                raise disk_full()
        def cannot_remove(path, *args, **kwargs):
            if path == self.receipt:
                hits.append(path)
                raise OSError(errno.EACCES, "Permission denied")
            return normal_unlink(path, *args, **kwargs)
        with patch.object(os, "link", link_then_fail), patch.object(Path, "unlink", cannot_remove):
            code, diagnostics = self.migrate()
        self.assertEqual(len(hits), 1)
        self.assertEqual(code, 1)
        self.assertIn("Cannot clean", diagnostics)
        self.assertIn("No space", diagnostics)
        self.assertEqual(self.binary.read_bytes(), BINARY_BYTES)
        row = json.loads(self.receipt.read_bytes())
        self.assertEqual(row["binary_sha256"], sha256(BINARY_BYTES).hexdigest())
        self.assert_only_expected_files(cli.BINARY, "receipt.json")

    def test_binary_effect_error_never_unlinks_foreign_replacement(self):
        normal = os.link
        hits = []
        def link_replace_fail(src, dst, *args, **kwargs):
            normal(src, dst, *args, **kwargs)
            if Path(dst) == self.binary:
                hits.append(dst)
                replacement = self.output / "replacement"
                replacement.write_bytes(FOREIGN)
                os.replace(replacement, self.binary)
                raise disk_full()
        with patch.object(os, "link", link_replace_fail):
            code, _ = self.migrate()
        self.assertEqual(len(hits), 1)
        self.assertEqual(code, 1)
        self.assertEqual(self.binary.read_bytes(), FOREIGN)
        self.assertEqual(json.loads(self.receipt.read_bytes())["status"], "failed")
        self.assertNotIn("binary_sha256", json.loads(self.receipt.read_bytes()))
        self.assert_only_expected_files(cli.BINARY, "receipt.json")

    def test_receipt_effect_error_preserves_foreign_replacement(self):
        normal = os.link
        hits = []
        def link_replace_fail(src, dst, *args, **kwargs):
            normal(src, dst, *args, **kwargs)
            if Path(dst) == self.receipt:
                hits.append(dst)
                replacement = self.output / "replacement"
                replacement.write_bytes(FOREIGN)
                os.replace(replacement, self.receipt)
                raise disk_full()
        with patch.object(os, "link", link_replace_fail):
            code, diagnostics = self.migrate()
        self.assertEqual(len(hits), 1)
        self.assertEqual(code, 1)
        self.assertIn("No space", diagnostics)
        self.assertEqual(self.receipt.read_bytes(), FOREIGN)
        self.assertFalse(self.binary.exists())
        self.assert_only_expected_files("receipt.json")

    def test_receipt_collision_at_publication_preserves_foreign_receipt(self):
        normal = os.link
        hits = []
        def collide(src, dst, *args, **kwargs):
            if Path(dst) == self.receipt:
                hits.append(dst)
                self.receipt.write_bytes(FOREIGN)
            return normal(src, dst, *args, **kwargs)
        with patch.object(os, "link", collide):
            code, _ = self.migrate()
        self.assertEqual(len(hits), 1, "publication race must fire")
        self.assertEqual(code, 1)
        self.assertEqual(self.receipt.read_bytes(), FOREIGN)
        self.assertFalse(self.binary.exists())
        self.assert_only_expected_files("receipt.json")

    def test_receipt_failure_never_unlinks_a_replaced_binary(self):
        normal = os.link
        hits = []
        def replace_then_fail(src, dst, *args, **kwargs):
            if Path(dst) == self.receipt:
                hits.append(dst)
                self.assertEqual(self.binary.read_bytes(), BINARY_BYTES)
                replacement = self.output / "replacement"
                replacement.write_bytes(FOREIGN)
                os.replace(replacement, self.binary)
                raise disk_full()
            return normal(src, dst, *args, **kwargs)
        with patch.object(os, "link", replace_then_fail):
            code, diagnostics = self.migrate()
        self.assertEqual(len(hits), 1, "publication race must fire")
        self.assertEqual(code, 1)
        self.assertIn("No space", diagnostics)
        self.assertEqual(self.binary.read_bytes(), FOREIGN)
        self.assertFalse(self.receipt.exists())
        self.assert_only_expected_files(cli.BINARY)

    @unittest.skipUnless(os.name == "posix", "requires replacement of an open file and POSIX modes")
    def test_replaced_stage_during_read_is_not_chmoded(self):
        normal = Path.open
        replaced = []
        def replace(path, mode="r", *args, **kwargs):
            stream = normal(path, mode, *args, **kwargs)
            if (path.parent == self.output and path.name.startswith("." + cli.BINARY + ".")
                    and mode == "rb" and not replaced):
                replacement = self.output / "replacement"
                replacement.write_bytes(FOREIGN)
                replacement.chmod(0o600)
                os.replace(replacement, path)
                replaced.append(path)
            return stream
        with patch.object(Path, "open", replace):
            code, _ = self.migrate()
        self.assertEqual(len(replaced), 1)
        self.assertEqual(code, 1)
        self.assertEqual(replaced[0].read_bytes(), FOREIGN)
        self.assertEqual(stat.S_IMODE(replaced[0].stat().st_mode), 0o600,
                         "chmod touched a foreign replacement inode")
        self.assertFalse(self.binary.exists())
        self.assertEqual(json.loads(self.receipt.read_bytes())["status"], "failed")
        self.assert_only_expected_files("receipt.json", replaced[0].name)

    @unittest.skipUnless(os.name == "posix", "requires replacement of an open file")
    def test_replaced_stage_name_is_not_treated_as_our_open_file(self):
        normal = Path.open
        replaced = []
        def replace(path, mode="r", *args, **kwargs):
            stream = normal(path, mode, *args, **kwargs)
            if path.parent == self.output and path.name.startswith("." + cli.BINARY + ".") and "x" in mode:
                replacement = self.output / "replacement"
                replacement.write_bytes(FOREIGN)
                os.replace(replacement, path)
                replaced.append(path)
            return stream
        with patch.object(Path, "open", replace):
            code, _ = self.migrate()
        self.assertEqual(len(replaced), 1)
        self.assertEqual(code, 1)
        self.assertTrue(replaced[0].is_file(), "cleanup removed a replacement inode")
        self.assertEqual(replaced[0].read_bytes(), FOREIGN)
        self.assertFalse(self.binary.exists())
        row = json.loads(self.receipt.read_bytes())
        self.assertEqual(row["status"], "failed")
        self.assertNotIn("binary_sha256", row)
        self.assert_only_expected_files("receipt.json", replaced[0].name)

    def test_preexisting_binary_is_never_overwritten_or_removed(self):
        self.target_hook = lambda: self.binary.write_bytes(FOREIGN)
        code, _ = self.migrate()
        self.assertEqual(code, 1)
        self.assertEqual(self.binary.read_bytes(), FOREIGN)
        row = json.loads(self.receipt.read_bytes())
        self.assertEqual(row["status"], "failed")
        self.assertNotIn("binary_sha256", row)
        self.assert_only_expected_files(cli.BINARY, "receipt.json")

    def test_preexisting_receipt_is_preserved_and_no_new_binary_remains(self):
        self.target_hook = lambda: self.receipt.write_bytes(FOREIGN)
        code, _ = self.migrate()
        self.assertEqual(code, 1)
        self.assertEqual(self.receipt.read_bytes(), FOREIGN)
        self.assertFalse(self.binary.exists())
        self.assert_only_expected_files("receipt.json")

    def test_success_exports_exact_bytes_and_complete_receipt(self):
        code, diagnostics = self.migrate()
        self.assertEqual(code, 0, diagnostics)
        row = json.loads(self.receipt.read_bytes())
        self.assertEqual(row["status"], "verified")
        self.assertEqual(row["binary_sha256"], sha256(BINARY_BYTES).hexdigest())
        self.assertEqual(self.binary.read_bytes(), BINARY_BYTES)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(self.binary.stat().st_mode), 0o700)
        self.assert_only_expected_files(cli.BINARY, "receipt.json")


if __name__ == "__main__":
    unittest.main()
