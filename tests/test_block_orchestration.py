"""Declared domain, generic typed proof and complete multi-case orchestration."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from blood_anything import cli

PROFILE = 'python/bounded-cli/v1'
GCD = '''import sys
def common(a, b):
    while b > 0:
        a, b = b, a % b
    return a
if __name__ == "__main__":
    print(common(int(sys.argv[1]), int(sys.argv[2])))
'''


def _case(case_id, argv, stdout):
    return {'id': case_id, 'argv': argv, 'expected': {'stdout': stdout, 'stderr': '', 'exit_code': 0}}


class BlockOrchestrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'fixture.py'
        self.source.write_text(GCD)
        self.manifest = self.root / 'cases.json'
        self.output = self.root / 'out'

    def write_cases(self, *cases):
        self.manifest.write_text(json.dumps({'schema_version': 1, 'cases': list(cases)}))

    def migrate(self, **kwargs):
        return cli.migrate(self.source, self.output, str(self.root / 'missing'),
                           profile=PROFILE, cases_path=self.manifest, **kwargs)

    def receipt(self):
        return json.loads((self.output / 'receipt.json').read_text())

    def test_domain_must_be_explicit_never_inferred_from_case_manifest(self):
        self.write_cases(_case('a', ['48','18'], '6\n'))
        with patch.object(cli, '_run', side_effect=AssertionError('unexpected process')):
            self.assertEqual(self.migrate(), 2)
        self.assertIn('domain', self.receipt()['reason'])
        self.assertFalse((self.output / 'main.blood').exists())

    def test_outside_declared_argv_value_fails_before_any_process(self):
        self.write_cases(_case('outside', ['100','10'], '10\n'))
        with patch.object(cli, '_run', side_effect=AssertionError('unexpected process')):
            self.assertEqual(self.migrate(arg_count=2, max_arg_value=99), 2)
        self.assertIn('domain', self.receipt()['reason'])
        self.assertFalse(self.receipt()['source_executed'])
        self.assertFalse((self.output / 'main.blood').exists())

    def test_proof_covers_domain_not_only_sampled_safe_inputs(self):
        self.source.write_text('''import sys
if __name__ == "__main__":
    print(2147483600 + int(sys.argv[1]))
''')
        self.write_cases(_case('sample-safe', ['1'], '2147483601\n'))
        with patch.object(cli, '_run', side_effect=AssertionError('unexpected process')):
            self.assertEqual(self.migrate(arg_count=1,max_arg_value=99),2)
        self.assertIn('i32', self.receipt()['reason'])
        self.assertFalse((self.output / 'main.blood').exists())

    def test_missing_compiler_retains_all_actual_source_cases_and_certificates(self):
        self.write_cases(_case('euclid', ['48','18'], '6\n'), _case('zero', ['0','0'], '0\n'),
                         _case('boundary', ['9999','9998'], '1\n'))
        self.assertEqual(self.migrate(arg_count=2, max_arg_value=9999), 3)
        receipt = self.receipt()
        self.assertEqual(receipt['status'], 'not_run')
        self.assertEqual(receipt['case_count'], 3)
        self.assertEqual(receipt['static_bounds']['arg_count'], 2)
        self.assertEqual(receipt['static_bounds']['max_arg_value'], 9999)
        self.assertGreater(receipt['static_bounds']['max_steps'], 0)
        self.assertLessEqual(receipt['static_bounds']['max_steps'], 200000)
        self.assertLessEqual(receipt['static_bounds']['max_output_bytes'], 4096)
        for record in receipt['cases']:
            self.assertTrue(record['source_executed'])
            self.assertFalse(record['native_executed'])
            self.assertEqual(record['status'], 'not_run')
        self.assertTrue((self.output / 'main.blood').exists())

    def test_expected_stream_bound_rejects_before_source(self):
        self.write_cases(_case('oversized', ['1','2'], 'x'*4097))
        with patch.object(cli, '_run', side_effect=AssertionError('unexpected process')):
            self.assertEqual(self.migrate(arg_count=2,max_arg_value=9999),2)
        self.assertIn('expected stream exceeds', self.receipt()['reason'])

    def test_block_domain_options_are_not_silently_used_on_other_profiles(self):
        self.source.write_text('print(1)')
        with patch.object(cli, '_run', side_effect=AssertionError('unexpected process')):
            self.assertEqual(cli.migrate(self.source, self.output, None, arg_count=1, max_arg_value=9), 2)
        self.assertFalse((self.output/'main.blood').exists())

    def test_cli_rejects_non_ascii_snapshot_even_when_codec_strips_bom(self):
        self.source.write_bytes(b'\xef\xbb\xbf' + GCD.encode('ascii'))
        self.write_cases(_case('euclid', ['48', '18'], '6\n'))
        with patch.object(cli, '_run', side_effect=AssertionError('unexpected process')):
            self.assertEqual(cli.main([
                'migrate', str(self.source), '--out', str(self.output), '--profile', PROFILE,
                '--cases', str(self.manifest), '--arg-count', '2', '--max-arg-value', '99',
            ]), 2)
        receipt = self.receipt()
        self.assertIn('ASCII', receipt['reason'])
        self.assertFalse(receipt['source_executed'])
        self.assertFalse((self.output / 'main.blood').exists())

    def test_known_bad_oracle_cannot_become_not_run_when_compiler_is_missing(self):
        self.write_cases(_case('correct', ['48', '18'], '6\n'), _case('wrong', ['27', '18'], '8\n'))
        self.assertEqual(self.migrate(arg_count=2, max_arg_value=99), 1)
        receipt = self.receipt()
        self.assertEqual(receipt['status'], 'failed')
        self.assertEqual(receipt['mismatches'], ['wrong.source.stdout'])
        self.assertTrue(all(case['source_executed'] for case in receipt['cases']))
        self.assertFalse(receipt['target_compiled'])
        self.assertFalse((self.output / cli.BINARY).exists())
