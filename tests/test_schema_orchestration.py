"""Finite declarative argparse + threaded state at the public migration boundary."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from blood_anything import cli

PROFILE = 'python/argparse-state-cli/v1'
SOURCE = '''import argparse
import sys

ROWS = [("north", 0), ("south", 1)]

def options():
    parser = argparse.ArgumentParser()
    parser.add_argument("mask", type=int, help="selection")
    parser.add_argument("-rev", "--review", action="store_true", help="review north")
    return parser.parse_args()

def review():
    label, previous = ROWS[0]
    ROWS[0] = label, 3

def render(mask):
    selected = [row for bit, row in zip(format(mask, "b")[::-1], ROWS) if int(bit)]
    codes = [row[1] for row in selected]
    status = max(codes) if codes else 0
    for selected_row in selected:
        print(selected_row[0])
    print(status)
    return status

def main():
    args = options()
    if args.review:
        review()
    status = render(args.mask)
    sys.exit(status)

if __name__ == "__main__":
    main()
'''


def case(name, argv, stdout, status):
    return {'id': name, 'argv': argv, 'expected': {'stdout': stdout, 'stderr': '', 'exit_code': status}}


class SchemaOrchestrationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / 'entry.py'
        self.source.write_text(SOURCE)
        self.cases = self.root / 'cases.json'
        self.out = self.root / 'out'
        self.write_cases(case('one', ['1', '--review'], 'north\n3\n', 3))

    def write_cases(self, *rows):
        self.cases.write_text(json.dumps({'schema_version': 1, 'cases': list(rows)}))

    def migrate(self, **overrides):
        args = dict(profile=PROFILE, arg_count=1, max_arg_value=3, cases_path=self.cases)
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

    def test_schema_aliases_not_inferred_from_manifest_and_duplicate_idempotence(self):
        self.write_cases(case('off', ['1'], 'north\n0\n', 0),
                         case('on', ['-rev', '0001', '--review'], 'north\n3\n', 3))
        self.assertEqual(self.migrate(), 3)
        receipt = self.receipt()
        self.assertEqual(receipt['profile'], PROFILE)
        self.assertEqual(receipt['schema_version'], 2)
        self.assertEqual(receipt['observation'], 'argparse-state-cli-process/v1')
        schema = receipt['cli_schema']
        self.assertEqual(schema['positionals'], [{'name': 'mask', 'metavar': None, 'help': 'selection'}])
        self.assertEqual(schema['flags'], [{'dest': 'review', 'aliases': ['-rev', '--review'], 'help': 'review north'}])
        self.assertEqual(schema['duplicate_flags'], 'idempotent')
        self.assertEqual(schema['option_matching'], 'exact')
        self.assertEqual(receipt['case_count'], 2)
        self.assertTrue(all(c['source_executed'] for c in receipt['cases']))
        self.assertFalse(receipt['target_compiled'])
        self.assertFalse(receipt['native_executed'])
        self.assertTrue((self.out / 'main.blood').exists())

    def test_abbreviated_flag_rejected_before_source(self):
        self.write_cases(case('abbrev', ['--rev', '1'], 'north\n3\n', 3))
        self.assertIn('alias', self.rejected())

    def test_positional_outside_domain_rejected_before_source(self):
        self.write_cases(case('outside', ['4', '--review'], '0\n', 0))
        self.assertIn('domain', self.rejected())

    def test_wrong_nonzero_gold_cannot_be_masked_by_missing_compiler(self):
        self.write_cases(case('wrong', ['1', '--review'], 'north\n3\n', 0))
        self.assertEqual(self.migrate(), 1)
        self.assertEqual(self.receipt()['mismatches'], ['wrong.source.exit_code'])
        self.assertFalse((self.out / cli.BINARY).exists())

    def test_dynamic_argparse_declaration_rejects_before_source(self):
        self.source.write_text(SOURCE.replace('type=int, help=', 'type=str, help='))
        self.rejected()

    def test_cannot_silently_ignore_function_selector(self):
        self.assertIn('function', self.rejected(function='main'))
