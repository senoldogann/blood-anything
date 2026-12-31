"""Exercise orchestration with actual observations or deliberate runner outcomes."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from blood_anything import cli
from blood_anything.evidence import Observation

SOURCE = '''import sys
if len(sys.argv) != 2:
    print("usage", file=sys.stderr)
    sys.exit(2)
if not sys.argv[1].isdigit() or len(sys.argv[1]) > 4:
    print("invalid", file=sys.stderr)
    sys.exit(3)
n = int(sys.argv[1])
if n < 100:
    print(n * 2)
else:
    print(n - 3)
'''


def _case(case_id, argv, stdout='', stderr='', exit_code=0):
    return {'id': case_id, 'argv': argv, 'expected': {
        'stdout': stdout, 'stderr': stderr, 'exit_code': exit_code,
    }}


class ArgvOrchestrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'fixture.py'
        self.source.write_text(SOURCE)
        self.manifest = self.root / 'cases.json'
        self.output = self.root / 'out'

    def write_cases(self, *cases):
        self.manifest.write_text(json.dumps({'schema_version': 1, 'cases': list(cases)}))

    def migrate(self):
        return cli.migrate(self.source, self.output, str(self.root / 'missing'),
                           profile='python/argv-small-int/v1', cases_path=self.manifest)

    def receipt(self):
        return json.loads((self.output / 'receipt.json').read_text())

    def test_bad_manifest_prevents_execution(self):
        self.write_cases(_case('a', ['9'], '18\n'), _case('a', ['100'], '97\n'))
        with patch.object(cli, '_run', side_effect=AssertionError('unexpected execution')):
            self.assertEqual(self.migrate(), 2)
        self.assertEqual(self.receipt()['status'], 'unsupported')
        self.assertFalse((self.output / 'main.blood').exists())

    def test_missing_compiler_retains_all_real_source_observations(self):
        self.write_cases(_case('good', ['1'], '2\n'),
                         _case('usage', [], stderr='usage\n', exit_code=2),
                         _case('bad', ['-1'], stderr='invalid\n', exit_code=3))
        self.assertEqual(self.migrate(), 3)
        result = self.receipt()
        self.assertEqual(result['schema_version'], 2)
        self.assertEqual(result['status'], 'not_run')
        self.assertEqual(len(result['cases']), 3)
        for case in result['cases']:
            self.assertEqual(case['status'], 'not_run')
            self.assertTrue(case['source_executed'])
            self.assertFalse(case['native_executed'])
        self.assertFalse((self.output / cli.BINARY).exists())

    def test_source_disagreement_cannot_be_hidden_by_missing_compiler(self):
        self.write_cases(_case('bad-gold', ['1'], '3\n'),
                         _case('good-gold', ['100'], '97\n'))
        self.assertEqual(self.migrate(), 1)
        receipt = self.receipt()
        self.assertEqual(receipt['status'], 'failed')
        self.assertEqual(receipt['cases'][0]['status'], 'failed')
        self.assertIn('source.stdout', receipt['cases'][0]['mismatches'])
        self.assertEqual(receipt['cases'][1]['status'], 'not_run')
        self.assertFalse(receipt['native_executed'])

    def test_known_mismatch_wins_even_with_incomplete_other_case(self):
        self.write_cases(_case('mismatch', ['1'], '3\n'), _case('missing', ['2'], '4\n'))
        results = [Observation(b'2\n', b'', 0), Observation(b'', b'', None, 'timeout')]
        with patch.object(cli, '_run', side_effect=results):
            self.assertEqual(self.migrate(), 1)
        self.assertEqual([x['status'] for x in self.receipt()['cases']], ['failed', 'not_run'])
