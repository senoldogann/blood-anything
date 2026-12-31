"""Profile-specific case boundaries and multi-case evidence orchestration."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from blood_anything import cli

PROFILE = 'python/ordered-ascii-table-cli/v1'
SOURCE = '''import sys
symbols = "AB C".split(); weights = [1000, 1]; rows = list(zip(symbols, weights))
def compress(count):
    out = ""
    for token, weight in rows:
        times, count = divmod(int(count), weight); out += token * times
    return out
def expand(text):
    text = text.upper(); index = total = 0
    for token, weight in rows:
        width = len(token)
        while text[index:index + width] == token:
            total += weight; index += width
            if index >= len(text): break
        if index >= len(text): break
    return total
def run():
    value = " ".join(sys.argv[1:])
    if not value: return print("example usage")
    print(compress(value) if value.isdigit() else expand(value))
if __name__ == "__main__": run()
'''


def _case(case_id, argv, stdout):
    return {'id': case_id, 'argv': argv, 'expected': {'stdout': stdout, 'stderr': '', 'exit_code': 0}}


class TextOrchestrationTests(unittest.TestCase):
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

    def migrate(self, profile=PROFILE):
        return cli.migrate(self.source, self.output, str(self.root / 'missing'),
                           profile=profile, cases_path=self.manifest)

    def receipt(self):
        return json.loads((self.output / 'receipt.json').read_text())

    def test_domain_checks_complete_join_before_any_process(self):
        self.write_cases(_case('oversized-join', ['x'*32, 'y'*32], '0\n'))
        with patch.object(cli, '_run', side_effect=AssertionError('unexpected process')):
            self.assertEqual(self.migrate(), 2)
        self.assertIn('joined', self.receipt()['reason'])
        self.assertFalse((self.output / 'main.blood').exists())

    def test_domain_checks_decimal_value_before_any_process(self):
        self.write_cases(_case('too-large', ['1000000'], 'not in domain\n'))
        with patch.object(cli, '_run', side_effect=AssertionError('unexpected process')):
            self.assertEqual(self.migrate(), 2)
        self.assertFalse((self.output / 'main.blood').exists())
        self.assertEqual(self.receipt()['status'], 'unsupported')
        self.assertRegex(self.receipt()['reason'], r'decimal|integer|numeric')

    def test_text_profile_accepts_long_bounded_expected_stream(self):
        self.write_cases(_case('long', ['999000'], 'AB'*999 + '\n'),
                         _case('unpack', ['abCc'], '1002\n'),
                         _case('usage', [], 'example usage\n'))
        self.assertEqual(self.migrate(), 3)
        receipt = self.receipt()
        self.assertTrue(receipt['source_executed'])
        self.assertEqual(receipt['case_count'], 3)
        self.assertTrue(all(case['source_executed'] and case['status'] == 'not_run' for case in receipt['cases']))
        self.assertTrue((self.output / 'main.blood').exists())

    def test_profile_specific_expected_stream_caps_do_not_loosen_old_contract(self):
        self.write_cases(_case('over-old-cap', ['1'], 'x'*257))
        with patch.object(cli, '_run', side_effect=AssertionError('unexpected process')):
            self.assertEqual(self.migrate('python/argv-small-int/v1'), 2)
        self.assertIn('expected stream exceeds', self.receipt()['reason'])

    def test_stream_above_text_cap_fails_before_execution(self):
        self.write_cases(_case('oversized-golden', ['1'], 'x'*4098))
        with patch.object(cli, '_run', side_effect=AssertionError('unexpected process')):
            self.assertEqual(self.migrate(), 2)
        self.assertIn('expected stream exceeds', self.receipt()['reason'])
