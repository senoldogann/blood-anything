"""Rust frontend/toolchain availability and exact compiler command boundaries."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from blood_anything import cli
from blood_anything.evidence import Observation

PROFILE = 'rust/closed-i32-print/v1'
SOURCE = b'fn main() { println!("{}", 8 * 2); }\n'
FRONTEND_VERSION = b'blood-anything-rust-frontend 0.1.0 (syn 2.0.98)\n'
RUSTC_VERSION = b'''rustc 1.85.1 (4eb161250 2025-03-15)
binary: rustc
commit-hash: 4eb161250e340c8f48f66e2b929ef4a5bed7c181
commit-date: 2025-03-15
host: x86_64-unknown-linux-gnu
release: 1.85.1
LLVM version: 19.1.7
'''
ADMITTED = Observation(b'{"schema_version":1,"profile":"rust/closed-i32-print/v1","parser_version":"syn/2.0.98","value":16,"expression":"(8 * 2)"}\n', b'', 0)


class RustOrchestrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'fixture.rs'
        self.source.write_bytes(SOURCE)
        self.output = self.root / 'out'
        self.rustc = str(self.root / 'rustc')
        self.frontend = str(self.root / 'rust-frontend')
        self.blood = str(self.root / 'missing-blood')

    def migrate(self, **kwargs):
        return cli.migrate(self.source, self.output, self.blood, profile=PROFILE, **kwargs)

    def receipt(self):
        return json.loads((self.output / 'receipt.json').read_text())

    def test_missing_explicit_tooling_prevents_emission_and_execution(self):
        env = {'BLOOD_ANYTHING_RUSTC': '', 'BLOOD_ANYTHING_RUST_FRONTEND': '', 'BLOOD_ANYTHING_RUST_LIBRARY_PATH': ''}
        with patch.dict('os.environ', env), patch.object(cli, '_run', side_effect=AssertionError('unexpected process')):
            self.assertEqual(self.migrate(), 3)
        receipt = self.receipt()
        self.assertFalse(receipt['source_compiled'])
        self.assertFalse(receipt['source_executed'])
        self.assertFalse((self.output / 'main.blood').exists())

    def test_wrong_version_cannot_invoke_parser_or_compile_source(self):
        calls = []
        def run(argv, cwd, *args, **kwargs):
            calls.append(argv)
            if argv[0] == self.frontend and argv[1:] == ['--version']:
                return Observation(FRONTEND_VERSION, b'', 0)
            if argv[0] == self.rustc and argv[1:] == ['--version', '--verbose']:
                return Observation(RUSTC_VERSION.replace(b'1.85.1', b'1.85.0'), b'', 0)
            self.fail(f'unexpected process {argv}')
        with patch.object(cli, '_run', side_effect=run):
            self.assertEqual(self.migrate(rustc=self.rustc, rust_frontend=self.frontend), 3)
        self.assertFalse(self.receipt()['source_compiled'])
        self.assertFalse((self.output / 'main.blood').exists())
        self.assertLessEqual(len(calls), 2)

    def test_known_official_and_reviewed_distro_compiler_version_replies(self):
        from blood_anything.rust_source import verify_rustc_version, FrontendUnavailable
        official = RUSTC_VERSION.splitlines()[0].decode()
        distro = RUSTC_VERSION.replace(b"2025-03-15)\n", b"2025-03-15) (built from a source tarball)\n", 1)
        self.assertEqual(verify_rustc_version(Observation(RUSTC_VERSION, b"", 0)), official)
        self.assertEqual(verify_rustc_version(Observation(distro, b"", 0)), official + " (built from a source tarball)")
        with self.assertRaises(FrontendUnavailable):
            verify_rustc_version(Observation(RUSTC_VERSION.replace(b"4eb161250e340c8f48f66e2b929ef4a5bed7c181", b"0"*40), b"", 0))
        with self.assertRaises(FrontendUnavailable):
            verify_rustc_version(Observation(RUSTC_VERSION.replace(b"2025-03-15)\n", b"2025-03-15) (unreviewed)\n", 1), b"", 0))

    def test_rustc_compiles_exact_private_snapshot_with_checked_overflow_flags(self):
        calls = []
        def run(argv, cwd, stdin=b'', timeout=15, *, environment=None):
            calls.append(argv)
            if argv[0] == self.frontend:
                self.assertEqual(environment, {'PATH': '', 'LC_ALL': 'C'})
                return Observation(FRONTEND_VERSION, b'', 0) if argv[1:] == ['--version'] else ADMITTED
            if argv[0] == self.rustc:
                self.assertEqual(environment, {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'})
                if argv[1:] == ['--version', '--verbose']:
                    return Observation(RUSTC_VERSION, b'', 0)
                self.assertEqual(argv[1:12], ['--edition=2021', '-C', 'overflow-checks=yes', '-C', 'opt-level=0',
                                              '-D', 'arithmetic_overflow', '-D', 'overflowing_literals', '--crate-name', 'fixture'])
                snapshot = Path(argv[12])
                self.assertEqual(snapshot.read_bytes(), SOURCE)
                self.assertEqual(snapshot.parent, cwd)
                self.assertNotEqual(snapshot, self.source)
                self.assertEqual(argv[13], '-o')
                Path(argv[14]).write_bytes(b'deliberate modeled original binary')
                return Observation(b'', b'', 0)
            if argv[0] == self.blood:
                self.assertEqual(argv[1:], ['--version'])
                return Observation(b'', b'', None, 'missing compiler')
            self.assertEqual(len(argv), 1)
            self.assertTrue(Path(argv[0]).is_file())
            self.assertEqual(environment, {'PATH': '', 'LC_ALL': 'C'})
            return Observation(b'16\n', b'', 0)
        with patch.dict('os.environ', {'BLOOD_ANYTHING_RUST_LIBRARY_PATH': '', 'RUSTC_WRAPPER': '/untrusted', 'RUSTFLAGS': '--bad'}), patch.object(cli, '_run', side_effect=run):
            self.assertEqual(self.migrate(rustc=self.rustc, rust_frontend=self.frontend), 3)
        receipt = self.receipt()
        self.assertTrue(receipt['source_compiled'] and receipt['source_executed'])
        self.assertIn('source_binary_sha256', receipt)
        self.assertEqual(receipt['source_adapter_version'], 'syn/2.0.98')
        self.assertEqual(receipt['source_compiler_commit'], '4eb161250e340c8f48f66e2b929ef4a5bed7c181')
        self.assertFalse(receipt['native_executed'])
        self.assertFalse((self.output / cli.BINARY).exists())
        self.assertEqual(len(calls), 6)

    def test_known_source_compiler_failure_does_not_run_target(self):
        def run(argv, cwd, *args, **kwargs):
            if argv[0] == self.frontend:
                return Observation(FRONTEND_VERSION, b'', 0) if argv[1:] == ['--version'] else ADMITTED
            if argv[0] == self.rustc:
                if argv[1:] == ['--version', '--verbose']:
                    return Observation(RUSTC_VERSION, b'', 0)
                return Observation(b'', b'compiler rejected snapshot', 1)
            self.fail(f'unexpected execution {argv}')
        with patch.object(cli, '_run', side_effect=run):
            self.assertEqual(self.migrate(rustc=self.rustc, rust_frontend=self.frontend), 1)
        self.assertIn('source build failed', self.receipt()['reason'])
        self.assertFalse(self.receipt()['source_compiled'])
        self.assertFalse(self.receipt()['source_executed'])

    def test_source_snapshot_changed_during_compilation_cannot_be_certified(self):
        def run(argv, cwd, *args, **kwargs):
            if argv[0] == self.frontend:
                return Observation(FRONTEND_VERSION, b'', 0) if argv[1:] == ['--version'] else ADMITTED
            if argv[0] == self.rustc:
                if argv[1:] == ['--version', '--verbose']:
                    return Observation(RUSTC_VERSION, b'', 0)
                Path(argv[12]).write_bytes(b'changed source')
                Path(argv[14]).write_bytes(b'unverified modeled binary')
                return Observation(b'', b'', 0)
            return Observation(b'16\n', b'', 0) if argv[0] != self.blood else Observation(b'', b'', None, 'missing compiler')
        with patch.object(cli, '_run', side_effect=run) as runner:
            self.assertEqual(self.migrate(rustc=self.rustc, rust_frontend=self.frontend), 1)
        self.assertEqual(runner.call_count, 4)
        receipt = self.receipt()
        self.assertIn('source snapshot changed', receipt['reason'])
        self.assertFalse(receipt['source_compiled'])
        self.assertFalse(receipt['source_executed'])
        self.assertNotIn('source_binary_sha256', receipt)

    def test_rust_specific_options_on_other_profile_fail_before_execution(self):
        source = self.root / 'other.py'
        source.write_text('print(1)')
        with patch.object(cli, '_run', side_effect=AssertionError('unexpected process')):
            self.assertEqual(cli.migrate(source, self.output, self.blood, rustc=self.rustc), 2)
        self.assertFalse((self.output / 'main.blood').exists())
