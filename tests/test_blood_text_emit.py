"""Generic table emitter: exact native behavior for unrelated and mutated tables."""

import os
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from blood_anything.blood_text_emit import emit_blood_text
from blood_anything.python_text import (
    CaseNormalization, EntryPlan, GreedyEncode, MAX_INPUT_INTEGER,
    MAX_JOINED_LENGTH, OrderedPrefixDecode, TableEntry, TextProgram,
)
from blood_anything.python_source import UnsupportedSource


def program(entries, normalization, separator, usage):
    table = tuple(TableEntry(token, weight) for token, weight in entries)
    remainder = MAX_INPUT_INTEGER
    output_bound = 0
    for token, weight in entries:
        output_bound += len(token) * (remainder // weight)
        remainder = min(remainder, weight - 1)
    return TextProgram(
        table,
        GreedyEncode(output_bound),
        OrderedPrefixDecode(normalization, MAX_JOINED_LENGTH * max(weight for _, weight in entries)),
        EntryPlan(separator, usage),
    )


# Duplicate AB appears again after C and _, with a different value. This must
# not be deduplicated, sorted, or interpreted as a canonical numeral system.
FIRST = program((('AB', 1000), ('C', 100), ('_', 1), ('AB', 7)),
                CaseNormalization.ASCII_UPPER, ' ', 'usage: $VALUE "\\ ${not_code()}')
# A distinct alphabet, case policy and separator exercise data-driven lowering.
SECOND = program((('a$', 1000), ('"\\', 10), ('${q}', 1)),
                 CaseNormalization.EXACT, '${q}', 'different $usage')
REJECT = (126, b'', b'input outside supported profile\n')


class BloodTextEmitterTests(unittest.TestCase):
    def test_table_order_duplicates_normalization_and_literal_escaping(self):
        first = emit_blood_text(FIRST)
        second = emit_blood_text(SECOND)
        self.assertIn('namespace migrant\n', first)
        self.assertIn('[(str, u64); 4]', first)
        self.assertLess(first.index('("AB", 1000u64)'), first.index('("C", 100u64)'))
        self.assertLess(first.index('("_", 1u64)'), first.index('("AB", 7u64)'))
        self.assertIn('std.text.ascii_upper_str(raw)', first)
        self.assertNotIn('std.text.ascii_upper_str(raw)', second)
        self.assertIn('("a$$", 1000u64)', second)
        self.assertIn('("\\"\\\\", 10u64)', second)
        self.assertIn('std.text.join(argv, separator)', first)
        self.assertIn('let separator = "$${q}"', second)
        self.assertIn('("$${q}", 1u64)', second)
        self.assertIn('usage: $$VALUE \\"\\\\ $${not_code()}\\n', first)
        self.assertNotEqual(first, second)
        self.assertEqual(first, emit_blood_text(FIRST))

    def test_emitter_rejects_bad_certificates_and_invalid_table(self):
        forged = (
            replace(FIRST, encode=GreedyEncode(FIRST.encode.max_output_length - 1)),
            replace(FIRST, decode=OrderedPrefixDecode(CaseNormalization.ASCII_UPPER, FIRST.decode.max_score - 1)),
            replace(FIRST, table=(TableEntry('', 7), *FIRST.table[1:])),
            replace(FIRST, table=(TableEntry('AB', 0), *FIRST.table[1:])),
            replace(FIRST, entry=EntryPlan('\\', 'bad\nmessage')),
        )
        for candidate in forged:
            with self.subTest(candidate=candidate), self.assertRaises(UnsupportedSource):
                emit_blood_text(candidate)

    @unittest.skipUnless(os.environ.get('BLOOD_ANYTHING_REAL_COMPILER'), 'real Blood compiler unavailable')
    def test_native_unrelated_tables_mutation_and_domain_bounds(self):
        compiler = os.environ['BLOOD_ANYTHING_REAL_COMPILER']
        first_cases = [
            ((), (0, (FIRST.entry.usage_message + '\n').encode(), b'')),
            (('',), (0, (FIRST.entry.usage_message + '\n').encode(), b'')),
            (('', ''), (0, b'0\n', b'')),
            (('1203',), (0, b'ABCC___\n', b'')),
            (('0001203',), (0, b'ABCC___\n', b'')),
            (('abc__junk',), (0, b'1102\n', b'')),
            (('cAB',), (0, b'107\n', b'')),
            (('C_AB',), (0, b'108\n', b'')),
            (('AB', 'C'), (0, b'1000\n', b'')),
            (('9' * 6,), (0, b'AB' * 999 + b'C' * 9 + b'_' * 99 + b'\n', b'')),
            (('0' * 64,), (0, b'\n', b'')),
            (('1.0',), (0, b'0\n', b'')),
            (('AB' * 32,), (0, b'32000\n', b'')),
        ]
        first_cases += [(args, REJECT) for args in (
            ('1000000',), ('9' * 64,), ('A' * 65,), ('A' * 32, 'B' * 32),
            ('a', 'b', 'c', 'd', 'e'), ('line\n',), ('é',),
        )]
        if os.name == 'posix':
            first_cases.append(((b'\xff',), REJECT))
        second_cases = [
            ((), (0, b'different $usage\n', b'')),
            (('1011',), (0, b'a$"\\${q}\n', b'')),
            (('a$"\\${q}${q}',), (0, b'1012\n', b'')),
            (('A$"\\${q}${q}',), (0, b'0\n', b'')),
            (('a$', ''), (0, b'1001\n', b'')),
            (('', ''), (0, b'1\n', b'')),
            (('10', '11'), (0, b'0\n', b'')),
            (('0',), (0, b'\n', b'')),
        ]
        for candidate, cases in ((FIRST, first_cases), (SECOND, second_cases)):
            with tempfile.TemporaryDirectory() as work:
                root = Path(work)
                (root / 'package.blood').write_text(
                    'Package { name: "migrant", version: "0.1.0", entry: "migrant.main" }\n', encoding='utf-8'
                )
                (root / 'main.blood').write_text(emit_blood_text(candidate), encoding='utf-8')
                target = root / ('migrant.exe' if os.name == 'nt' else 'migrant')
                built = subprocess.run(
                    [compiler, 'build', 'migrant.main', '-o', str(target), '--offline'],
                    cwd=root, capture_output=True, check=False, timeout=90,
                )
                self.assertEqual(built.returncode, 0, (built.stdout, built.stderr))
                for args, expected in cases:
                    with self.subTest(table=candidate.table, args=args):
                        result = subprocess.run(
                            [str(target), *args], cwd=root, input=b'', env={'PATH': '', 'LC_ALL': 'C'},
                            capture_output=True, check=False, timeout=5,
                        )
                        self.assertEqual((result.returncode, result.stdout, result.stderr), expected)
