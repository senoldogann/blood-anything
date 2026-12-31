"""Pure function migration admission and actual-source receipt contract."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from blood_anything import cli

PROFILE = 'python/bounded-data-function/v1'
SOURCE = 'def pair(n):\n    return (n, "ok")\n'


def case(case_id, argv, value, *, schema=None, stderr='', exit_code=0):
    if schema is None:
        schema = {'tuple': ['i32', 'ascii']}
    stdout = json.dumps({'schema': schema, 'value': value}, separators=(',', ':')) + '\n'
    return {'id': case_id, 'argv': argv,
            'expected': {'stdout': stdout, 'stderr': stderr, 'exit_code': exit_code}}


class DataOrchestrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'fixture.py'
        self.source.write_text(SOURCE)
        self.manifest = self.root / 'cases.json'
        self.out = self.root / 'out'
        self.write_cases(case('one', ['1'], [1, 'ok']))

    def write_cases(self, *rows):
        self.manifest.write_text(json.dumps({'schema_version': 1, 'cases': list(rows)}))

    def migrate(self, **overrides):
        kwargs = {'profile': PROFILE, 'function': 'pair', 'arg_count': 1,
                  'max_arg_value': 99, 'cases_path': self.manifest}
        kwargs.update(overrides)
        return cli.migrate(self.source, self.out, str(self.root / 'no-blood'), **kwargs)

    def receipt(self):
        return json.loads((self.out / 'receipt.json').read_text())

    def assert_rejected(self, reason, **overrides):
        with patch.object(cli, '_run', side_effect=AssertionError('unexpected process')):
            self.assertEqual(self.migrate(**overrides), 2)
        receipt = self.receipt()
        self.assertIn(reason, receipt['reason'])
        self.assertFalse(receipt['source_executed'])
        self.assertFalse((self.out / 'main.blood').exists())

    def test_function_and_domain_are_required_not_inferred(self):
        self.assert_rejected('function', function=None)

    def test_domain_must_be_explicit(self):
        self.assert_rejected('domain', arg_count=None)

    def test_argv_outside_domain_never_executes(self):
        self.write_cases(case('outside', ['100'], [100, 'ok']))
        self.assert_rejected('domain')

    def test_function_errors_are_not_accepted_as_gold(self):
        self.write_cases(case('nonzero', ['1'], [1, 'ok'], exit_code=1))
        self.assert_rejected('successful')

    def test_function_stderr_is_not_accepted_as_gold(self):
        self.write_cases(case('stderr', ['1'], [1, 'ok'], stderr='error'))
        self.assert_rejected('successful')

    def test_source_full_module_not_just_selected_function_must_be_admitted(self):
        self.source.write_text('print("unexpected")\n' + SOURCE)
        self.assert_rejected('module')

    def test_known_bad_oracle_mismatch_cannot_be_masked_by_missing_compiler(self):
        self.write_cases(case('bad-schema', ['1'], [1, 'ok'], schema={'vector': 'i32'}))
        self.assertEqual(self.migrate(), 1)
        receipt = self.receipt()
        self.assertTrue(receipt['source_executed'])
        self.assertEqual(receipt['mismatches'], ['bad-schema.source.stdout'])
        self.assertFalse(receipt['target_compiled'])
        self.assertFalse((self.out / cli.BINARY).exists())

    def test_missing_compiler_preserves_executed_source_cases_and_shape(self):
        self.write_cases(case('one', ['0001'], [1, 'ok']), case('other', ['99'], [99, 'ok']))
        self.assertEqual(self.migrate(), 3)
        receipt = self.receipt()
        self.assertEqual(receipt['profile'], PROFILE)
        self.assertEqual(receipt['schema_version'], 2)
        self.assertEqual(receipt['function'], 'pair')
        self.assertEqual(receipt['result_schema'], {'tuple': ['i32', 'ascii']})
        self.assertEqual(receipt['case_count'], 2)
        self.assertTrue(all(c['source_executed'] for c in receipt['cases']))
        self.assertFalse(receipt['target_compiled'])
        self.assertFalse(receipt['native_executed'])
        self.assertFalse(receipt['runtime_isolation_verified'])
        self.assertTrue((self.out / 'main.blood').exists())

    def test_other_profile_cannot_silently_ignore_function_selector(self):
        self.source.write_text('print(1)\n')
        with patch.object(cli, '_run', side_effect=AssertionError('unexpected process')):
            self.assertEqual(cli.migrate(self.source, self.out, None, function='pair'), 2)
        self.assertIn('function', self.receipt()['reason'])
        self.assertFalse((self.out / 'main.blood').exists())
