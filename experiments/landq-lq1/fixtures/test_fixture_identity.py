"""Isolated static checks only: no upstream package or test imports."""
import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
PIN = "50a1921b5702da0e5eadf7767ff9c0642e196942"
TREE = "cdd6aed7da75e57f553c87190f0de3995510a6b0"
EXPECTATIONS_SHA256 = "86f4a23509a9dabc16cdc051ea4807300465a52f5507805d922637f100e45b4d"
PINS = {
  "LICENSE": [
    10174,
    "f433b1a53f5b830a205fd2df78e2b34974656c7b"
  ],
  "src/landq/__init__.py": [
    104,
    "53c1335a00aa6b1fb08efcf57654f89640aea156"
  ],
  "src/landq/core/__init__.py": [
    185,
    "55e519417bf7ed6948c77bac0c0bc00e53c54af1"
  ],
  "src/landq/core/bisect.py": [
    1377,
    "8e60291b71ed09ee95e3efe4ee644fb2f9b6c4ca"
  ],
  "src/landq/core/model.py": [
    5464,
    "c00ed273708b7d5a2e62d10f2cda63c9c9add861"
  ],
  "src/landq/core/settle.py": [
    6699,
    "60ad4724d37a5451b8875f5e70ae1e781c4283e7"
  ],
  "tests/__init__.py": [
    0,
    "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
  ],
  "tests/scenarios.py": [
    1336,
    "2be1b31d06329eb9654ae0d0b10c46f84b2734e5"
  ],
  "tests/test_settle.py": [
    7597,
    "d8b47b0118b8011d2d48a4588c1361f290d2c54e"
  ]
}
ROOTS = {"decide", "window_after", "blame_split", "halves_outcome", "keep_other_verdict"}

class StaticFixtureTest(unittest.TestCase):
    def assert_regular(self, path):
        mode = path.lstat().st_mode
        self.assertTrue(stat.S_ISREG(mode), f"Not a regular file: {path}")
        # Git records the executable bit, not the checkout's read/write bits.
        self.assertFalse(mode & 0o111, f"Unexpected executable permission: {path}")

    def assert_archive_layout(self, upstream):
        expected_dirs = {
            str(parent) for name in PINS for parent in Path(name).parents
        }
        found_files = set()
        found_dirs = set()
        pending = [upstream]
        while pending:
            directory = pending.pop()
            name = str(directory.relative_to(upstream))
            self.assertTrue(stat.S_ISDIR(directory.lstat().st_mode),
                            f"Not a real directory: {directory}")
            self.assertIn(name, expected_dirs, f"Unexpected directory: {directory}")
            found_dirs.add(name)
            for entry in directory.iterdir():
                if stat.S_ISDIR(entry.lstat().st_mode):
                    pending.append(entry)
                else:
                    self.assert_regular(entry)
                    found_files.add(str(entry.relative_to(upstream)))
        self.assertEqual(found_dirs, expected_dirs)
        self.assertEqual(found_files, set(PINS))

    def test_source_files_match_git_tree_and_manifest(self):
        self.assert_regular(HERE / "provenance.json")
        manifest = json.loads((HERE / "provenance.json").read_text())
        self.assertEqual((manifest["repository"], manifest["commit"], manifest["tree"]), ("senoldogann/landq", PIN, TREE))
        self.assertEqual({r["path"] for r in manifest["files"]}, set(PINS))
        self.assertEqual(len(manifest["files"]), len(PINS))
        upstream = HERE / "upstream"
        self.assert_archive_layout(upstream)
        for row in manifest["files"]:
            with self.subTest(path=row["path"]):
                f = upstream / row["path"]
                self.assertEqual(row["mode"], "100644", f"Pinned nonexecutable git mode mismatch: {f}")
                b = f.read_bytes()
                size, oid = PINS[row["path"]]
                self.assertEqual(len(b), size)
                self.assertEqual(row["size"], size)
                self.assertEqual(row["blob"], oid)
                self.assertEqual(hashlib.sha1(b"blob " + str(size).encode() + b"\x00" + b).hexdigest(), oid)
                self.assertEqual(hashlib.sha256(b).hexdigest(), row["sha256"])

    def test_static_expectations_cover_selected_source_calls(self):
        path = HERE / "expectations.json"
        self.assert_regular(path)
        payload = path.read_bytes()
        # This binds the reviewed static fixture; it is not a behavior oracle.
        self.assertEqual(hashlib.sha256(payload).hexdigest(), EXPECTATIONS_SHA256,
                         "The reviewed expectations bytes have changed")
        expectations = json.loads(payload)
        self.assertEqual(expectations["commit"], PIN)
        self.assert_archive_layout(HERE / "upstream")
        tree = ast.parse((HERE / "upstream/tests/test_settle.py").read_bytes())
        tests = {n.name:n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")}
        self.assertEqual(len(tests), 17)
        catalog = {x["name"]:x for x in expectations["tests"]}
        self.assertEqual(set(catalog), set(tests))
        self.assertEqual(len(expectations["tests"]), len(tests))
        self.assertEqual(sum(r["selected"] for r in catalog.values()),16)
        sites = []
        for name, node in tests.items():
            record = catalog[name]
            self.assertEqual(record["test_span"], [node.lineno,node.end_lineno])
            self.assertEqual(record["assert_lines"], sorted(n.lineno for n in ast.walk(node) if isinstance(n,ast.Assert)))
            if not record["selected"]:
                self.assertTrue(record["excluded_reason"])
                self.assertEqual(record["observations"], [])
                continue
            calls = sorted((n.lineno,n.col_offset,n.func.id) for n in ast.walk(node) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id in ROOTS)
            observed = [(o["line"],o["column"],o["root"]) for o in record["observations"]]
            self.assertEqual(calls, sorted(set(observed)))
            for site in calls:
                # The single bounded three-iteration loop is independently pinned by the source AST.
                parents = [n for n in ast.walk(node) if isinstance(n, ast.For) and n.lineno < site[0] <= n.end_lineno]
                multiplier = 1
                if parents:
                    self.assertEqual(len(parents), 1)
                    self.assertEqual(ast.unparse(parents[0].iter), "range(3)")
                    multiplier = 3
                self.assertEqual(observed.count(site), multiplier)
            self.assertTrue(all("expected" in o and "arguments" in o and "assertion_scope" in o for o in record["observations"]))
            sites.extend(observed)
        self.assertEqual(len(sites),34)
        self.assertEqual(len(set(sites)),32)
        self.assertEqual(sum(len(x["assert_lines"]) for x in catalog.values() if x["selected"]),32)

class FixtureMutationTest(unittest.TestCase):
    def setUp(self):
        # Mutations never touch the original archive. Copies are strictly local.
        original = HERE
        directory = tempfile.TemporaryDirectory(dir=original)
        self.addCleanup(directory.cleanup)
        self.copy = Path(directory.name)
        shutil.copytree(original / "upstream", self.copy / "upstream")
        for name in ("provenance.json", "expectations.json"):
            shutil.copyfile(original / name, self.copy / name)
        replacement = patch.dict(globals(), {"HERE": self.copy})
        replacement.start()
        self.addCleanup(replacement.stop)

    def assert_archive_rejects(self):
        with self.assertRaises(AssertionError):
            StaticFixtureTest().test_source_files_match_git_tree_and_manifest()

    def test_unexpected_symlink_directory_rejected(self):
        (self.copy / "upstream/hidden").symlink_to(self.copy, target_is_directory=True)
        self.assert_archive_rejects()

    def test_expected_directory_replaced_by_symlink_rejected(self):
        original = self.copy / "upstream/src"
        moved = self.copy / "moved-src"
        original.rename(moved)
        original.symlink_to(moved, target_is_directory=True)
        self.assert_archive_rejects()

    def test_root_directory_replaced_by_symlink_rejected(self):
        original = self.copy / "upstream"
        moved = self.copy / "moved-upstream"
        original.rename(moved)
        original.symlink_to(moved, target_is_directory=True)
        self.assert_archive_rejects()

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO requires POSIX")
    def test_unexpected_nonregular_entry_rejected(self):
        os.mkfifo(self.copy / "upstream/not-a-file")
        self.assert_archive_rejects()

    def test_unexpected_empty_directory_rejected(self):
        (self.copy / "upstream/hidden").mkdir()
        self.assert_archive_rejects()

    def test_executable_bit_rejected(self):
        (self.copy / "upstream/LICENSE").chmod(0o755)
        self.assert_archive_rejects()

    def test_manifest_git_mode_mismatch_rejected(self):
        p = self.copy / "provenance.json"
        manifest = json.loads(p.read_bytes())
        manifest["files"][0]["mode"] = "100755"
        p.write_text(json.dumps(manifest), encoding="utf-8")
        self.assert_archive_rejects()

    def test_expected_payload_mutation_rejected(self):
        p = self.copy / "expectations.json"
        original = p.read_bytes()
        # Alter a field that the original coverage-only check did not inspect.
        mutated = original.replace(b'"half": 2', b'"half": 3', 1)
        self.assertNotEqual(mutated, original)
        p.write_bytes(mutated)
        with self.assertRaises(AssertionError):
            StaticFixtureTest().test_static_expectations_cover_selected_source_calls()

    def test_expectations_symlink_rejected_even_with_unchanged_bytes(self):
        p = self.copy / "expectations.json"
        moved = self.copy / "moved-expectations.json"
        p.rename(moved)
        p.symlink_to(moved)
        with self.assertRaises(AssertionError):
            StaticFixtureTest().test_static_expectations_cover_selected_source_calls()

if __name__ == "__main__":
    unittest.main()
