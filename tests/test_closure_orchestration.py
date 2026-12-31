"""Declared-closure profile: complete inventory, isolated execution and receipts."""

import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from blood_anything import cli

PROFILE = 'python/declared-function-closure/v1'
SOURCE = b'''from __future__ import print_function
import definitely_missing_fixture_module
TABLE = ["red", "blue"]
METADATA = "ignored"

def selected(n):
    return [label for bit, label in zip(format(n, "b")[::-1], TABLE) if int(bit)]

def unrelated():
    TABLE.append("mutation")

if __name__ == "__main__":
    raise Exception("must not execute")
'''


def case(name, argv, value):
    stdout = json.dumps({'schema': {'vector': 'ascii'}, 'value': value},
                        separators=(',', ':')) + '\n'
    return {'id': name, 'argv': argv, 'expected': {'stdout': stdout, 'stderr': '', 'exit_code': 0}}


class ClosureOrchestrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'original.py'
        self.source.write_bytes(SOURCE)
        self.out = self.root / 'export'
        self.manifest = self.root / 'cases.json'
        self.manifest.write_text(json.dumps({'schema_version': 1, 'cases':
            [case('empty', ['0'], []), case('both', ['3'], ['red', 'blue'])]}))

    def migrate(self, compiler=None, **options):
        args = dict(profile=PROFILE, function='selected', arg_count=1,
                    max_arg_value=3, cases_path=self.manifest)
        args.update(options)
        return cli.migrate(self.source, self.out, compiler or str(self.root / 'missing'), **args)

    def receipt(self):
        return json.loads((self.out / 'receipt.json').read_text())

    def test_only_exact_selected_closure_is_executed_and_recorded(self):
        self.assertEqual(self.migrate(), 3)
        receipt = self.receipt()
        self.assertEqual(receipt['status'], 'not_run')  # missing Blood only
        self.assertEqual(receipt['profile'], PROFILE)
        self.assertEqual(receipt['observation'], 'declared-function-closure-result/v1')
        self.assertFalse(receipt['module_initialized'])
        self.assertTrue(all(c['source_executed'] for c in receipt['cases']))
        self.assertEqual(receipt['source_sha256'], hashlib.sha256(SOURCE).hexdigest())
        closure = (self.out / 'closure.py').read_bytes()
        manifest = (self.out / 'closure.json').read_bytes()
        self.assertEqual(receipt['declared_closure_sha256'], hashlib.sha256(closure).hexdigest())
        self.assertEqual(receipt['closure_manifest_sha256'], hashlib.sha256(manifest).hexdigest())
        self.assertNotIn(b'definitely_missing', closure)
        self.assertNotIn(b'def unrelated', closure)
        self.assertNotIn(b'__main__', closure)
        self.assertIn(b'TABLE = ["red", "blue"]', closure)
        self.assertIn(b'def selected(n):', closure)
        self.assertEqual(self.source.read_bytes(), SOURCE)

    def test_independent_proof_rejects_mismatched_extracted_snapshot_before_execution(self):
        from dataclasses import replace
        from blood_anything import python_closure
        actual = python_closure.extract_python_closure(SOURCE, 'selected', ((0, 3),))
        forged = replace(actual, source=actual.source + b'\nprint("not admitted")\n')
        with patch.object(python_closure, 'extract_python_closure', return_value=forged), \
                patch.object(cli, '_run', side_effect=AssertionError('unexpected process')):
            self.assertEqual(self.migrate(), 2)
        receipt = self.receipt()
        self.assertFalse(receipt['source_executed'])
        self.assertFalse((self.out / 'closure.py').exists())
        self.assertFalse((self.out / 'main.blood').exists())

    def test_unknown_dependency_does_not_execute_any_source(self):
        self.source.write_bytes(SOURCE.replace(b'TABLE)', b'nonexistent)'))
        with patch.object(cli, '_run', side_effect=AssertionError('unexpected process')):
            self.assertEqual(self.migrate(), 2)
        receipt = self.receipt()
        self.assertFalse(receipt['source_executed'])
        self.assertFalse((self.out / 'closure.py').exists())
        self.assertFalse((self.out / 'main.blood').exists())

    @unittest.skipUnless(os.environ.get('BLOOD_ANYTHING_REAL_COMPILER'), 'real Blood compiler unavailable')
    def test_native_export_rejects_changed_public_closure_manifest(self):
        invoke = cli._run
        def tamper(argv, cwd, *args, **kwargs):
            if '--version' in argv:
                (self.out / 'closure.json').write_text('{}')
            return invoke(argv, cwd, *args, **kwargs)
        with patch.object(cli, '_run', side_effect=tamper):
            self.assertEqual(self.migrate(os.environ['BLOOD_ANYTHING_REAL_COMPILER']), 1)
        receipt = self.receipt()
        self.assertIn('exported closure.json changed', receipt['reason'])
        self.assertFalse((self.out / cli.BINARY).exists())
        self.assertFalse(receipt['module_initialized'])
