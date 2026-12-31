"""Authored synthetic host-gate tests: no external source or Blood native execution."""
import hashlib
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prepare
import verify_record


class RecordEnvelopeTests(unittest.TestCase):
    def setUp(self):
        self.case = {"warm_value":5,"warm_checksum":10,"checksum":100}
        self.valid = b"V11_BASELINE 5 10 100 100 1000000 0 0 0 2 3 4\n"

    def test_completed_elapsed_must_fit_child_deadline_and_parent_wall(self):
        result = verify_record.verify(self.valid,b"",0,self.case,outer_wall_ns=2_000_000)
        self.assertEqual(result["elapsed_ns"],1_000_000)
        for elapsed,outer in [
            (2**64-1,5_000_000_000),(5_000_000_001,10_000_000_000),
            (100_000_000,1_000_000),
        ]:
            with self.subTest(elapsed=elapsed,outer=outer):
                raw=self.valid.replace(b" 1000000 ",f" {elapsed} ".encode())
                with self.assertRaises(ValueError):
                    verify_record.verify(raw,b"",0,self.case,outer_wall_ns=outer)
        # Exact child cap and a small wall-clock margin remain admissible.
        self.assertEqual(verify_record.verify(self.valid.replace(b" 1000000 ",b" 5000000000 "),
                         b"",0,self.case,outer_wall_ns=5_000_000_000)["elapsed_ns"],5_000_000_000)
        self.assertEqual(verify_record.verify(self.valid,b"",0,self.case,
                         outer_wall_ns=999_999)["elapsed_ns"],1_000_000)

    def test_parent_wall_must_be_an_actual_positive_integer(self):
        for wall in (None,0,-1,True,1.0,"1000000"):
            with self.subTest(wall=wall),self.assertRaises(ValueError):
                verify_record.verify(self.valid,b"",0,self.case,outer_wall_ns=wall)


@unittest.skipUnless(os.name=="posix", "host guard is for Linux Git checkouts")
class CheckoutTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(prefix="blood-baseline-guard-test-")
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.repo=self.root/"repo";self.repo.mkdir()
        self.git=shutil.which("git")
        if not self.git:self.fail("trusted git unavailable")
        self.files={".gitignore":b"__pycache__/\n*.pyc\nnode_modules/\n",
                    "main.blood":b"namespace example\n","doc/note.txt":b"fixture\n"}
        for path,raw in self.files.items():
            f=self.repo/path;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(raw)
        self.command("init","--quiet")
        self.command("add","--",".")
        self.command("-c","user.name=Authored fixture","-c","user.email=fixture@example.invalid",
                     "-c","core.hooksPath=/dev/null","commit","--quiet","-m","fixture")
        self.head=self.command("rev-parse","HEAD").decode().strip()
        self.tree=self.command("rev-parse","HEAD^{tree}").decode().strip()
        self.manifest=hashlib.sha256("".join(f"{hashlib.sha256(raw).hexdigest()}  {path}\n"
                                    for path,raw in sorted(self.files.items())).encode()).hexdigest()

    def command(self,*args):
        return subprocess.run([self.git,*args],cwd=self.repo,check=True,capture_output=True,
                              env={"PATH":"/usr/bin:/bin","LC_ALL":"C","HOME":str(self.root),
                                   "GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null"},
                              timeout=5).stdout

    def check(self,repo=None,**kwargs):
        options=dict(expected_head=self.head,expected_tree=self.tree,
                     expected_manifest=self.manifest,expected_count=len(self.files),npm_installed=False)
        options.update(kwargs)
        return prepare.verify_checkout(self.repo if repo is None else repo,**options)

    def test_exact_fresh_regular_checkout_accepted(self):
        self.check()

    def test_wrong_git_head_or_tree_never_accepted(self):
        for kw in ({"expected_head":"0"*40},{"expected_tree":"0"*40}):
            with self.subTest(kw=kw),self.assertRaises(ValueError):self.check(**kw)

    def test_same_size_tracked_content_mutation_rejected(self):
        (self.repo/"doc/note.txt").write_bytes(b"changed\n")
        with self.assertRaises(ValueError):self.check()

    def test_staged_only_index_drift_rejected_even_when_worktree_restored(self):
        f=self.repo/"doc/note.txt"
        f.write_bytes(b"staged other")
        self.command("add","--","doc/note.txt")
        f.write_bytes(self.files["doc/note.txt"])
        with self.assertRaises(ValueError):self.check()

    def test_tracked_executable_mode_drift_rejected(self):
        f=self.repo/"main.blood";f.chmod(f.stat().st_mode | stat.S_IXUSR)
        with self.assertRaises(ValueError):self.check()

    def test_ignored_pycache_and_unknown_empty_directory_rejected(self):
        for path in ("__pycache__","empty-surprise"):
            directory=self.repo/path;directory.mkdir()
            with self.assertRaises(ValueError):self.check()
            directory.rmdir()

    def test_untracked_regular_file_and_fifo_rejected_without_reading(self):
        extra=self.repo/"extra";extra.write_bytes(b"not tracked")
        with self.assertRaises(ValueError):self.check()
        extra.unlink()
        os.mkfifo(extra)
        try:
            with self.assertRaises(ValueError):self.check()
        finally:extra.unlink()

    def test_tracked_file_replaced_by_same_content_symlink_is_rejected(self):
        f=self.repo/"doc/note.txt";outside=self.root/"same"
        outside.write_bytes(f.read_bytes());f.unlink();f.symlink_to(outside)
        with self.assertRaises(ValueError):self.check()

    def test_root_directory_and_git_metadata_symlinks_rejected(self):
        link=self.root/"repo-link";link.symlink_to(self.repo,target_is_directory=True)
        with self.assertRaises(ValueError):self.check(link)
        metadata=self.repo/".git";displaced=self.root/"metadata"
        metadata.rename(displaced)
        metadata.symlink_to(displaced,target_is_directory=True)
        with self.assertRaises(ValueError):self.check()

    def test_untracked_directory_link_and_unexpected_node_modules_rejected(self):
        outside=self.root/"outside";outside.mkdir()
        link=self.repo/"unknown";link.symlink_to(outside,target_is_directory=True)
        with self.assertRaises(ValueError):self.check()
        link.unlink()
        (self.repo/"node_modules").mkdir()
        with self.assertRaises(ValueError):self.check()

    def test_tracked_symlink_tree_mode_rejected_even_when_expected_head_matches(self):
        p=self.repo/"linked";p.symlink_to("main.blood")
        self.command("add","--","linked")
        self.command("-c","user.name=Authored fixture","-c","user.email=fixture@example.invalid",
                     "-c","core.hooksPath=/dev/null","commit","--quiet","-m","symlink fixture")
        head=self.command("rev-parse","HEAD").decode().strip()
        tree=self.command("rev-parse","HEAD^{tree}").decode().strip()
        with self.assertRaises(ValueError):self.check(expected_head=head,expected_tree=tree,expected_count=4)


class NpmGateTests(unittest.TestCase):
    def test_regular_tree_manifest_does_not_follow_links_or_ignore_dirs(self):
        with tempfile.TemporaryDirectory(prefix="blood-npm-inventory-test-") as tmp:
            root=Path(tmp);(root/"a").write_bytes(b"a");(root/"sub").mkdir()
            (root/"sub/b").write_bytes(b"b")
            rows=f"{hashlib.sha256(b'a').hexdigest()}  a\n{hashlib.sha256(b'b').hexdigest()}  sub/b\n"
            got=prepare.regular_package_inventory(root)
            self.assertEqual(got,(2,1,2,hashlib.sha256(rows.encode()).hexdigest(),
                                  hashlib.sha256(b"sub\n").hexdigest()))
            (root/"sub/empty").mkdir()
            self.assertNotEqual(prepare.regular_package_inventory(root),got)
            (root/"sub/link").symlink_to(root/"a")
            with self.assertRaises(ValueError):prepare.regular_package_inventory(root)

    def test_verified_local_package_bytes_and_explicit_link_refusal(self):
        location=os.environ.get("BLOOD_BASELINE_NPM_FIXTURE")
        if not location:
            self.fail("verified pinned npm test fixture path not supplied")
        local=Path(location).absolute()
        # Read-only fixture path supplied by test host. The actual prepare gate
        # additionally requires exact pristine Git checkout before npm install.
        if not (local/"node_modules/typescript/lib/typescript.js").is_file():
            self.fail("known pinned read-only npm test fixture absent")
        prepare.verify_npm_install(local)
        with tempfile.TemporaryDirectory(prefix="blood-npm-link-test-") as tmp:
            root=Path(tmp);shutil.copy2(local/"package-lock.json",root/"package-lock.json")
            (root/"node_modules").symlink_to(local/"node_modules",target_is_directory=True)
            with self.assertRaises(ValueError):prepare.verify_npm_install(root)


if __name__=="__main__":
    unittest.main()
