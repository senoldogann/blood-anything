"""Independent real-argparse tests of literal schema and valid transport."""
import argparse
import ast
from itertools import permutations, product
import unittest

from blood_anything.cli_schema import (CliSchema, Flag, Position, SchemaError, parse_argparse_schema,
                    parse_schema_args, schema_domains, schema_record)

BLUEPRINT='''
def make_options():
    parser = argparse.ArgumentParser()
    parser.add_argument("count", type=int, metavar="COUNT", help="first count")
    parser.add_argument("-rev", "--review", action="store_true", help="review")
    parser.add_argument("limit", type=int)
    parser.add_argument("--release-now", "-r", action="store_true")
    parser.add_argument("-tag", action="store_true")
    return parser.parse_args()
'''
DOMAINS=((0,9),(0,7))


def actual_parser():
    p=argparse.ArgumentParser()
    p.add_argument("count",type=int,metavar="COUNT",help="first count")
    p.add_argument("-rev","--review",action="store_true",help="review")
    p.add_argument("limit",type=int)
    p.add_argument("--release-now","-r",action="store_true")
    p.add_argument("-tag",action="store_true")
    return p


class SchemaTests(unittest.TestCase):
    def test_exact_declarative_extraction_and_actual_stdlib(self):
        plan=parse_argparse_schema(ast.parse(BLUEPRINT).body[0])
        self.assertEqual(plan.positionals,(Position("count","COUNT","first count"),Position("limit",None,None)))
        self.assertEqual(plan.flags,(Flag("review",("-rev","--review"),"review"),
                                     Flag("release_now",("--release-now","-r"),None),
                                     Flag("tag",("-tag",),None)))
        self.assertEqual(schema_domains(plan,DOMAINS),DOMAINS+((0,1),)*3)
        p=actual_parser()
        count=0
        # Freeze independent valid tokens: interleaving positions/options,
        # exact long and multi-char short spellings, duplicates, leading zeros.
        for first,second,choices in product(("0","0009"),("1","0007"),((),("-rev",),
                ("--review","-rev"),("--release-now","-r"),("-tag","--review","-r"))):
            args=(first,second)+choices
            for tokens in sorted(set(permutations(args))):
                # Positional order is independently parsed by actual argparse,
                # but skip orders in which numeric domain max would differ.
                numeric=tuple(int(x) for x in tokens if x.isascii() and x.isdigit())
                if not (numeric[0]<=9 and numeric[1]<=7): continue
                actual=p.parse_args(tokens)
                expected=(actual.count,actual.limit,int(actual.review),int(actual.release_now),int(actual.tag))
                self.assertEqual(parse_schema_args(plan,DOMAINS,tokens),expected)
                count+=1
        self.assertGreater(count,100)

    def test_schema_receipt_retains_declared_aliases_metadata_and_order(self):
        plan = parse_argparse_schema(ast.parse(BLUEPRINT).body[0])
        receipt = schema_record(plan)
        self.assertEqual(receipt["schema_version"], 1)
        self.assertEqual(receipt["max_tokens"], 16)
        self.assertEqual(receipt["option_matching"], "exact")
        self.assertEqual(receipt["duplicate_flags"], "idempotent")
        self.assertEqual(receipt["positionals"][0], {
            "name": "count", "metavar": "COUNT", "help": "first count",
        })
        self.assertEqual(receipt["flags"][0], {
            "dest": "review", "aliases": ["-rev", "--review"], "help": "review",
        })
        with self.assertRaises(SchemaError):
            schema_record(CliSchema((), (Flag("wrong", ("--real",)),)))

    def test_zero_args_and_empty_schema(self):
        plan=parse_argparse_schema(ast.parse('def f():\n p=argparse.ArgumentParser()\n return p.parse_args()\n').body[0])
        self.assertEqual(parse_schema_args(plan,(),()),())
        flag=parse_argparse_schema(ast.parse('def f():\n p=argparse.ArgumentParser()\n p.add_argument("-x",action="store_true")\n return p.parse_args()\n').body[0])
        self.assertEqual(parse_schema_args(flag,(),("-x","-x")),(1,))
        self.assertEqual(parse_schema_args(flag,(),()),(0,))

    def test_transport_refusals(self):
        plan=parse_argparse_schema(ast.parse(BLUEPRINT).body[0])
        for argv in ((),("1",),("1","2","3"),("1","2","--rev"),("1","2","-revtag"),
                     ("1","2","--"),("1","2","--help"),("1","2","-h"),("-1","1"),
                     ("+1","1"),(" 1","1"),("1_0","1"),("１","1"),("00000","1"),
                     ("10","1"),("1","8"),("1","2","--review=true"),("1","2","-r",)*6):
            with self.subTest(argv=argv),self.assertRaises(SchemaError):
                parse_schema_args(plan,DOMAINS,argv)

    def test_blueprint_refusals_no_arbitrary_code_or_ambiguous_dest(self):
        for source in (
            BLUEPRINT.replace("argparse.ArgumentParser()","argparse.ArgumentParser(add_help=False)"),
            BLUEPRINT.replace("type=int","type=custom"),
            BLUEPRINT.replace("type=int","type=int,nargs='?'"),
            BLUEPRINT.replace('"-rev", "--review"','"-h","--review"'),
            BLUEPRINT.replace('"-rev", "--review"','"-rev","--release-now"'),
            BLUEPRINT.replace('"--release-now", "-r"','"--review", "-r"'),
            BLUEPRINT.replace('"--release-now", "-r"','"--review-now", "-r", dest="review"'),
            BLUEPRINT.replace('action="store_true"','action="store_false"'),
            BLUEPRINT.replace('action="store_true"','action="store_true",default=True'),
            BLUEPRINT.replace('return parser.parse_args()','return parser.parse_known_args()'),
            BLUEPRINT.replace('return parser.parse_args()','print("outside"); return parser.parse_args()'),
            BLUEPRINT.replace('def make_options():','@unknown\ndef make_options():'),
            BLUEPRINT.replace('def make_options():','def int():'),
            BLUEPRINT.replace('def make_options():','def argparse():'),
            BLUEPRINT.replace('def make_options():','def make_options(x=unknown()):'),
            BLUEPRINT.replace('metavar="COUNT"','metavar=dynamic()'),
            BLUEPRINT.replace('"count"', '"_unrecognized_args"'),
            BLUEPRINT.replace('"count"', '"_other_private_field"'),
        ):
            with self.subTest(source=source[:90]),self.assertRaises(SchemaError):
                parse_argparse_schema(ast.parse(source).body[0])
        for invalid in (
            CliSchema((Position("x",None,None),),(Flag("wrong",("--other",),None),)),
            CliSchema((Position("x",None,None),),(Flag("x",("--x",),None),)),
            CliSchema((),(Flag("help",("--help",),None),)),
            CliSchema((),(),True),
        ):
            with self.subTest(schema=invalid),self.assertRaises(SchemaError):
                schema_domains(invalid,((0,1),) if invalid.positionals else ())

if __name__=="__main__": unittest.main()
