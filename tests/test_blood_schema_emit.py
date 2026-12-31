"""Schema-driven native argv and state CLI transport conformance."""

from itertools import product
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from blood_anything.blood_schema_emit import emit_blood_schema
from blood_anything.blood_state_emit import emit_blood_state
from blood_anything.cli_schema import CliSchema, Flag, Position
from blood_anything.data_ir import (
    ASCII, I32, Cond, Decimal, Function, I32Binary, Lit, Nonzero, Program, Ref, Rows,
    TupleOf, TupleT, VectorT, Unsupported,
)
from blood_anything.process_environment import blood_compiler_environment, runtime_environment


FLAGS = (
    Flag("quiet_mode", ("-q", "--quiet-mode")),
    Flag("first_choice", ("--first-choice", "-first")),
    Flag("reverse_mode", ("-r", "--reverse-mode")),
    Flag("strict", ("-strict",)),
)
SCHEMA = CliSchema((Position("left"), Position("right")), FLAGS)
DOMAINS = ((0, 3), (0, 7))
RESULT = TupleT((VectorT(ASCII), I32))

# An unrelated direct value plan tests native schema transport independently
# of the Python source adapter and actual state/main function lowering.
PLAN = Program((Function((I32,) * 6, RESULT, TupleOf((
    Rows(ASCII, tuple(Decimal(Ref(i)) for i in range(6))),
    Cond(Nonzero(Ref(5)), Lit(7), Lit(0)),
))),), 0)

REFERENCE = b'''import argparse
import sys
p=argparse.ArgumentParser(allow_abbrev=False)
p.add_argument("left", type=int)
p.add_argument("right", type=int)
p.add_argument("-q", "--quiet-mode", action="store_true")
p.add_argument("--first-choice", "-first", action="store_true")
p.add_argument("-r", "--reverse-mode", action="store_true")
p.add_argument("-strict", action="store_true")
args=p.parse_args()
for value in (args.left,args.right,int(args.quiet_mode),int(args.first_choice),int(args.reverse_mode),int(args.strict)):
    print(value)
sys.exit(7 if args.strict else 0)
'''


class BloodSchemaEmitterTests(unittest.TestCase):
    def assert_native(self, plan, schema, domains, expected, malformed=(), reference=None):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / "package.blood").write_text(
                'Package { name: "migrant", version: "0.1.0", entry: "migrant.main" }\n',
                encoding="utf-8")
            (root / "main.blood").write_text(emit_blood_schema(plan, schema, domains), encoding="utf-8")
            target = root / ("migrant.exe" if os.name == "nt" else "migrant")
            built = subprocess.run(
                [os.environ["BLOOD_ANYTHING_REAL_COMPILER"], "build", "migrant.main",
                 "-o", str(target), "--offline"], cwd=root, env=blood_compiler_environment(),
                capture_output=True, check=False, timeout=90)
            self.assertEqual(built.returncode, 0, (built.stdout, built.stderr))
            for args, gold in expected:
                with self.subTest(args=args):
                    if reference is not None:
                        source = subprocess.run(
                            [sys.executable, "-I", "-S", "-B", "-", *args], input=reference,
                            cwd=root, env=runtime_environment(), capture_output=True, check=False, timeout=5)
                        self.assertEqual((source.stdout, source.stderr, source.returncode), gold)
                    result = subprocess.run([str(target), *args], cwd=root,
                                            env=runtime_environment(), input=b"", capture_output=True,
                                            check=False, timeout=5)
                    self.assertEqual((result.stdout, result.stderr, result.returncode), gold)
            for args in malformed:
                with self.subTest(args=args):
                    result = subprocess.run([str(target), *args], cwd=root,
                                            env=runtime_environment(), input=b"", capture_output=True,
                                            check=False, timeout=5)
                    self.assertEqual((result.stdout, result.stderr, result.returncode),
                                     (b"", b"outside declared argparse transport\n", 126))

    def test_refuses_ambiguous_schema_and_incompatible_root(self):
        invalid = (
            CliSchema(SCHEMA.positionals, (Flag("quiet_mode", ("-q", "--quiet-mode")),) * 2),
            CliSchema(SCHEMA.positionals, (Flag("help", ("--help",)),)),
            CliSchema(SCHEMA.positionals, (Flag("wrong", ("--right",)),)),
        )
        for schema in invalid:
            with self.subTest(schema=schema), self.assertRaises(Unsupported):
                emit_blood_schema(PLAN, schema, DOMAINS)
        with self.assertRaises(Unsupported):
            emit_blood_schema(PLAN, SCHEMA, ((0, 3),))
        with self.assertRaises(Unsupported):
            emit_blood_schema(PLAN, CliSchema((), ()), ())
        unsafe = Program((Function((), RESULT, TupleOf((Rows(ASCII, ()), Lit(126)))),), 0)
        with self.assertRaises(Unsupported):
            emit_blood_schema(unsafe, CliSchema((), ()), ())

    def test_generic_ordinals_and_deterministic_schema_lowering(self):
        emitted = emit_blood_schema(PLAN, SCHEMA, DOMAINS)
        self.assertIn('POSITIONAL_BOUNDS', emitted)
        self.assertIn('FLAG_ALIASES', emitted)
        self.assertIn('"--quiet-mode"', emitted)
        self.assertIn('parse_declared', emitted)
        self.assertIn('std.sys.Stdio.write_out(output)?', emitted)
        self.assertEqual(emitted, emit_blood_schema(PLAN, SCHEMA, DOMAINS))

    @unittest.skipUnless(os.environ.get("BLOOD_ANYTHING_REAL_COMPILER"), "real Blood compiler unavailable")
    def test_native_interleaved_positional_and_flag_contract(self):
        cases = []
        aliases = (("-q", "--quiet-mode"), ("--first-choice", "-first"),
                   ("-r", "--reverse-mode"), ("-strict",))
        for left, mask in product(range(4), range(16)):
            right = (left + mask * 3) % 8
            flags = tuple((mask >> i) & 1 for i in range(4))
            tokens = [options[(left + i) % len(options)] for i, options in enumerate(aliases)
                      if flags[i]]
            if left % 2:
                tokens.reverse()
            if tokens and left % 3 == 0:
                tokens.append(tokens[0])  # store_true repeat is idempotent.
            left_token = f"{left:04d}" if mask % 2 else str(left)
            at = mask % (len(tokens) + 1)
            tokens.insert(at, left_token)
            tokens.append(f"{right:04d}" if mask % 3 == 0 else str(right))
            stdout = "".join(f"{n}\n" for n in (left, right, *flags)).encode("ascii")
            cases.append((tokens, (stdout, b"", 7 if flags[3] else 0)))
        malformed = [[], ["1"], ["1", "2", "3"], ["4", "1"], ["1", "8"],
                     ["-1", "1"], ["+1", "1"], ["1", "00000"], ["--quiet", "1", "2"],
                     ["-q=true", "1", "2"], ["--", "1", "2"], ["--help"], ["-h"],
                     ["1_0", "2"], ["1", "é"], ["1", "2", *(["-r"] * 15)]]
        if os.name == "posix":
            malformed.append([b"\xff", "2"])
        self.assert_native(PLAN, SCHEMA, DOMAINS, cases, malformed, REFERENCE)

    @unittest.skipUnless(os.environ.get("BLOOD_ANYTHING_REAL_COMPILER"), "real Blood compiler unavailable")
    def test_native_empty_and_maximum_schema(self):
        empty = Program((Function((), RESULT, TupleOf((Rows(ASCII, ()), Lit(5)))),), 0)
        self.assert_native(empty, CliSchema((), ()), (), [((), (b"", b"", 5))], [["1"]])
        full = Program((Function((I32,) * 8, RESULT, TupleOf((
            Rows(ASCII, tuple(Decimal(Ref(i)) for i in range(8))), Lit(0),
        ))),), 0)
        schema = CliSchema(tuple(Position(n) for n in ("a", "b", "c", "d")), FLAGS)
        self.assert_native(full, schema, ((0, 9),) * 4,
                           [(["-strict", "1", "2", "-q", "3", "4"],
                             (b"1\n2\n3\n4\n1\n0\n0\n1\n", b"", 0))])

    def test_arithmetic_proof_and_preexisting_profile_refusal(self):
        for expression in (I32Binary("+", Lit(2147483647), Ref(0)),
                           I32Binary("/", Ref(0), Lit(1))):
            plan = Program((Function((I32,), RESULT,
                TupleOf((Rows(ASCII,(Decimal(expression),)),Lit(0)))),),0)
            with self.subTest(expression=expression),self.assertRaises(Unsupported):
                emit_blood_schema(plan,CliSchema((Position("n"),),()),((0,1),))
        plan = Program((Function((), RESULT, TupleOf((Rows(ASCII,(
            Decimal(I32Binary("+",Lit(1),Lit(2))),)),Lit(0)))),),0)
        with self.assertRaises(Unsupported):
            emit_blood_state(plan,())
        self.assertIn(" + ",emit_blood_schema(plan,CliSchema((),()),()))

    @unittest.skipUnless(os.environ.get("BLOOD_ANYTHING_REAL_COMPILER"), "real Blood compiler unavailable")
    def test_native_checked_arithmetic_with_flag(self):
        expr = I32Binary("-", I32Binary("*", I32Binary("+", Ref(0), Lit(5)), Lit(2)), Ref(1))
        plan = Program((Function((I32,I32),RESULT,
            TupleOf((Rows(ASCII,(Decimal(expr),Decimal(I32Binary("-",Ref(0),Lit(5))))),Lit(0)))),),0)
        schema = CliSchema((Position("n"),),(Flag("short",("-s","--short")),))
        cases=[]
        for n in range(10):
            for flag in (0,1):
                args=["--short",str(n)] if flag else [str(n)]
                cases.append((args,(f"{(n+5)*2-flag}\n{n-5}\n".encode(),b"",0)))
        self.assert_native(plan,schema,((0,9),),cases)
