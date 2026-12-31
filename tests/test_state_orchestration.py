"""Owned-state CLI through the actual migration admission/receipt boundary."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from blood_anything import cli

PROFILE = 'python/owned-state-cli/v1'
SOURCE = '''import sys

def main(n):
    rows = [("north", 1), ("south", 2)]
    label, old = rows[0]
    rows[0] = (label, n)
    print(rows[0][0])
    return rows[0][1]

if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1])))
'''


def case(name, argv, stdout, status):
    return {'id': name, 'argv': argv, 'expected': {'stdout': stdout, 'stderr': '', 'exit_code': status}}


class StateOrchestrationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / 'entry.py'
        self.source.write_text(SOURCE)
        self.cases = self.root / 'cases.json'
        self.out = self.root / 'out'
        self.write_cases(case('one', ['1'], 'north\n', 1))

    def write_cases(self, *rows):
        self.cases.write_text(json.dumps({'schema_version': 1, 'cases': list(rows)}))

    def migrate(self, **overrides):
        args = dict(profile=PROFILE, arg_count=1, max_arg_value=99, cases_path=self.cases)
        args.update(overrides)
        return cli.migrate(self.source, self.out, str(self.root / 'missing-blood'), **args)

    def receipt(self):
        return json.loads((self.out / 'receipt.json').read_text())

    def rejected(self, **overrides):
        with patch.object(cli, '_run', side_effect=AssertionError('unexpected process')):
            self.assertEqual(self.migrate(**overrides), 2)
        receipt = self.receipt()
        self.assertFalse(receipt['source_executed'])
        self.assertFalse((self.out / 'main.blood').exists())
        return receipt['reason']

    def test_domain_must_be_explicit(self):
        self.assertIn('domain', self.rejected(arg_count=None))

    def test_case_outside_proven_domain_never_executes(self):
        self.write_cases(case('outside', ['100'], 'north\n', 100))
        self.assertIn('domain', self.rejected())

    def test_source_can_intentionally_exit_nonzero_and_preserves_receipt(self):
        self.write_cases(case('zero', ['0'], 'north\n', 0), case('nonzero', ['0099'], 'north\n', 99))
        self.assertEqual(self.migrate(), 3)
        receipt = self.receipt()
        self.assertEqual(receipt['profile'], PROFILE)
        self.assertEqual(receipt['schema_version'], 2)
        self.assertEqual(receipt['case_count'], 2)
        self.assertTrue(all(c['source_executed'] for c in receipt['cases']))
        self.assertFalse(receipt['target_compiled'])
        self.assertFalse(receipt['native_executed'])
        self.assertFalse(receipt['runtime_isolation_verified'])
        self.assertGreaterEqual(receipt['static_bounds']['max_output_bytes'], len('north\n'))
        self.assertLessEqual(receipt['static_bounds']['max_output_bytes'], 4096)
        self.assertTrue((self.out / 'main.blood').exists())

    def test_false_gold_nonzero_status_is_failure_not_missing_compiler(self):
        self.write_cases(case('wrong', ['1'], 'north\n', 0))
        self.assertEqual(self.migrate(), 1)
        receipt = self.receipt()
        self.assertEqual(receipt['mismatches'], ['wrong.source.exit_code'])
        self.assertFalse((self.out / cli.BINARY).exists())

    def test_status_bound_covers_unsampled_input(self):
        self.assertIn('status', self.rejected(max_arg_value=126))

    def test_owner_alias_cannot_observe_mutation_through_another_binding(self):
        self.source.write_text(SOURCE.replace('    label, old', '    alias = rows\n    label, old')
                               .replace('print(rows[0][0])', 'print(alias[0][0])'))
        self.rejected()

    def test_function_selector_cannot_be_ignored(self):
        self.assertIn('function', self.rejected(function='main'))
