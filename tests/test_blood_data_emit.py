"""Proof-directed native value lowering; independent authored integer oracles."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from blood_anything.data_ir import (
    ASCII, BOOL, I32, Bits, Call, Chars, Cond, Digit, Function, IsEmpty, Let,
    Lit, Map, MaxInt, Nonzero, Program, Project, Ref, Reverse, Rows, Select,
    TupleOf, TupleT, VectorT, Zip, Unsupported, check,
)
from blood_anything.blood_data_emit import emit_blood_data
from blood_anything.process_environment import blood_compiler_environment, runtime_environment


# This synthetic table has repeated labels, irregular signed values and
# independently calculated bit-mask semantics. No upstream source is executed.
ROW = TupleT((ASCII, I32))
TABLE = Rows(ROW, tuple(TupleOf((Lit(label), Lit(score))) for label, score in
                       [('alpha', -7), ('same', 20), ('same', 9), ('omega', 30)]))
PAIRED = Zip(Chars(Reverse(Bits(Ref(0)))), TABLE)
DECODE = Function((I32,), VectorT(ROW), Map(
    Select(PAIRED, Nonzero(Digit(Project(Ref(1), 0)))), Project(Ref(1), 1)))
MESSAGES = Function((I32,), VectorT(ASCII), Map(Call(0, (Ref(0),)), Project(Ref(1), 0)))
MAXIMUM = Function((I32,), I32, Let(
    Map(Call(0, (Ref(0),)), Project(Ref(1), 1)),
    Cond(IsEmpty(Ref(1)), Lit(0), MaxInt(Ref(1)))))
MAIN = Function((I32,), TupleT((VectorT(ROW), VectorT(ASCII), I32)),
                TupleOf((Call(0, (Ref(0),)), Call(1, (Ref(0),)), Call(2, (Ref(0),)))))
PLAN = Program((DECODE, MESSAGES, MAXIMUM, MAIN), 3)


def _expected_rows(value):
    rows = [('alpha', -7), ('same', 20), ('same', 9), ('omega', 30)]
    chosen = [list(row) for i, row in enumerate(rows) if value & (1 << i)]
    return [chosen, [text for text, _ in chosen], max((score for _, score in chosen), default=0)]


def _wire(schema, value):
    return (json.dumps({'schema': schema, 'value': value}, ensure_ascii=True,
                       separators=(',', ':')) + '\n').encode('ascii')


def _deep_plan():
    typ, expr, schema, value = I32, Lit(9), 'i32', 9
    for _ in range(12):
        typ, expr = TupleT((typ,)), TupleOf((expr,))
        schema, value = {'tuple': [schema]}, [value]
    return Program((Function((), typ, expr),), 0), schema, value


class BloodDataEmitterTests(unittest.TestCase):
    def test_generic_checked_shape_and_deterministic_source(self):
        emitted = emit_blood_data(PLAN, ((0, 127),))
        self.assertIn('namespace migrant\n', emitted)
        self.assertIn('for ', emitted)
        self.assertIn('Vec<(str, i32)>', emitted)
        self.assertIn('zip(', emitted)
        self.assertIn('std.sys.Stdio.write_out(out)?', emitted)
        self.assertIn('verified IR invariant violated\\n', emitted)
        self.assertEqual(emit_blood_data(PLAN, ((0, 127),)), emitted)
        p, schema, value = _deep_plan()
        self.assertGreater(len(json.dumps(schema)), 128)
        self.assertGreaterEqual(check(p, ()).max_output_bytes, len(_wire(schema, value)))
        self.assertIn('namespace migrant', emit_blood_data(p, ()))

    def test_refuses_unchecked_shapes_effects_and_unsafe_domains(self):
        invalid = (
            Program((Function((), I32, Ref(0)),), 0),
            Program((Function((), I32, MaxInt(Rows(I32, ()))),), 0),
            Program((Function((), ASCII, Lit('non-ASCII é')),), 0),
            Program((Function((), ASCII, Lit('\x00')),), 0),
            Program((Function((), ASCII, Lit('\n')),), 0),
            Program((Function((), ASCII, Lit('\x7f')),), 0),
            Program((Function((), I32, Call(0, ())),), 0),
            Program((Function((), VectorT(I32), Map(Rows(BOOL, ()), Digit(Ref(0)))),), 0),
        )
        for program in invalid:
            with self.subTest(program=program), self.assertRaises(Unsupported):
                emit_blood_data(program, ())
        with self.assertRaises(Unsupported):
            emit_blood_data(PLAN, ((0, 10000),))

    def _assert_native(self, plan, domains, expected_schema, cases, malformed=()):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / 'package.blood').write_text(
                'Package { name: "migrant", version: "0.1.0", entry: "migrant.main" }\n',
                encoding='utf-8')
            (root / 'main.blood').write_text(emit_blood_data(plan, domains), encoding='utf-8')
            target = root / ('migrant.exe' if os.name == 'nt' else 'migrant')
            built = subprocess.run(
                [os.environ['BLOOD_ANYTHING_REAL_COMPILER'], 'build', 'migrant.main',
                 '-o', str(target), '--offline'], cwd=root, env=blood_compiler_environment(),
                capture_output=True, check=False, timeout=90)
            self.assertEqual(built.returncode, 0, (built.stdout, built.stderr, plan))
            for args, gold in cases:
                with self.subTest(args=args, schema=expected_schema):
                    result = subprocess.run([str(target), *map(str, args)], cwd=root,
                                            env=runtime_environment(), input=b'',
                                            capture_output=True, check=False, timeout=5)
                    self.assertEqual((result.returncode, result.stdout, result.stderr),
                                     (0, _wire(expected_schema, gold), b''))
            for args in malformed:
                with self.subTest(args=args):
                    result = subprocess.run([str(target), *args], cwd=root,
                                            env=runtime_environment(), input=b'',
                                            capture_output=True, check=False, timeout=5)
                    self.assertEqual((result.returncode, result.stdout, result.stderr),
                                     (126, b'', b'outside declared integer transport\n'))

    @unittest.skipUnless(os.environ.get('BLOOD_ANYTHING_REAL_COMPILER'), 'real Blood compiler unavailable')
    def test_native_generic_sequences_and_typed_wire(self):
        malformed = [[], ['128'], ['-1'], ['00001'], ['1', '2'], ['+1'], ['x'], ['é'], ['1_0']]
        if os.name == 'posix':
            malformed.append([b'\xff'])
        self._assert_native(PLAN, ((0, 127),),
                            {'tuple': [{'vector': {'tuple': ['ascii', 'i32']}},
                                       {'vector': 'ascii'}, 'i32']},
                            [((str(n),), _expected_rows(n)) for n in range(128)]
                            + [(('0001',), _expected_rows(1))], malformed)

        text = "single 'quote' \"double\" slash \\ money $name"
        row = TupleT((I32,))
        f = Function((I32,), TupleT((VectorT(row), BOOL, ASCII, I32)), TupleOf((
            Map(Rows(I32, (Ref(0), Lit(7))), TupleOf((Ref(1),))),
            Nonzero(Ref(0)), Lit(text), Lit(-(2**31)))))
        self._assert_native(Program((f,), 0), ((0, 9999),),
                            {'tuple': [{'vector': {'tuple': ['i32']}}, 'bool', 'ascii', 'i32']},
                            [((n,), [[[n], [7]], n != 0, text, -(2**31)]) for n in (0, 1, 9999)],
                            [['10000'], ['-1'], ['-0'], ['-01']])

        f = Function((), TupleT((VectorT(I32), I32)), TupleOf((
            Map(Zip(Rows(I32, ()), Rows(I32, (Lit(8),))), Project(Ref(0), 0)),
            Cond(Lit(True), Lit(11), MaxInt(Rows(I32, ()))))))
        self._assert_native(Program((f,), 0), (), {'tuple': [{'vector': 'i32'}, 'i32']},
                            [((), [[], 11])])

        program, schema, value = _deep_plan()
        self._assert_native(program, (), schema, [((), value)])

        # Equal array values must retain distinct, explicit return schemas.
        self._assert_native(Program((Function((), TupleT((I32,)), TupleOf((Lit(1),))),), 0),
                            (), {'tuple': ['i32']}, [((), [1])])
        self._assert_native(Program((Function((), VectorT(I32), Rows(I32, (Lit(1),))),), 0),
                            (), {'vector': 'i32'}, [((), [1])])
