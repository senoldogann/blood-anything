"""Actual authored Python argparse, state and ordered output comparisons."""
from itertools import product
import subprocess
import sys
import unittest

from blood_anything.cli_schema import parse_schema_args, schema_domains
from blood_anything.data_ir import check_schema_cli, predict_schema_cli, Unsupported
from blood_anything.python_schema_state import parse_python_schema_state

SOURCE='''import sys
import argparse
rows = [("north", 0), ("south", 1)]

def parse_options():
    parser = argparse.ArgumentParser()
    parser.add_argument("index", type=int)
    parser.add_argument("-a", "--add", action="store_true")
    parser.add_argument("-c", "--clear", action="store_true")
    return parser.parse_args()

def increase(index):
    label, old = rows[index]
    rows[index] = (label, old + 1)
    print(old)
    return old

def clear(index):
    label, old = rows[index]
    rows[index] = (label, 0)
    print("clear")

def configure(options):
    if options.add:
        previous = increase(options.index)
        print(previous)
        previous = increase(options.index)
        print(previous)
    if options.clear:
        clear(options.index)

def names():
    return [row[0] for row in rows]

def report(index):
    labels = names()
    for title in labels:
        print("label: %s" % title)
    print(rows[index][1])
    return rows[index][1]

def main():
    options = parse_options()
    configure(options)
    status = report(options.index)
    sys.exit(status)

if __name__ == "__main__":
    main()
'''
DOMAINS=((0,1),)

def actual(source,args):
    p=subprocess.run([sys.executable,"-I","-S","-B","-",*args],input=source.encode("ascii"),
                     capture_output=True,env={'PATH':'','LC_ALL':'C'},check=False,timeout=4)
    return p.stdout,p.stderr,p.returncode

class SchemaStateTests(unittest.TestCase):
    def test_explicit_state_trace_threading_and_valid_argparse_domain(self):
        program,schema=parse_python_schema_state(SOURCE,DOMAINS)
        internal=schema_domains(schema,DOMAINS)
        cert=check_schema_cli(program,internal)
        for index,add,clear in product(range(2),(False,True),(False,True)):
            tokens=(str(index),)+ (("--add",) if add else ())+(("-c",) if clear else ())
            initial=index
            lines=[]
            if add:
                lines += [str(initial),str(initial),str(initial+1),str(initial+1)]
            if clear: lines.append("clear")
            status=0 if clear else initial+2*add
            lines+=["label: north","label: south",str(status)]
            gold=("".join(line+"\n" for line in lines).encode(),b"",status)
            with self.subTest(tokens=tokens):
                args=parse_schema_args(schema,DOMAINS,tokens)
                self.assertEqual(predict_schema_cli(program,internal,args),gold)
                self.assertEqual(actual(SOURCE,tokens),gold)
                self.assertGreaterEqual(cert.max_output_bytes,len(gold[0]))
        tokens=("--add","0001","-a","--clear")
        self.assertEqual(predict_schema_cli(program,internal,parse_schema_args(schema,DOMAINS,tokens)),
                         actual(SOURCE,tokens))

    def test_refuse_mutable_alias_wrong_state_call_schema_and_namespace_escape(self):
        for source in (
            SOURCE.replace("label, old = rows[index]", "alias = rows\n    label, old = rows[index]",1),
            SOURCE.replace("label, old = rows[index]", "alias = [rows for i in [0]]\n    label, old = rows[index]",1),
            SOURCE.replace("label, old = rows[index]", "rows = [('new',0)]\n    label, old = rows[index]",1),
            SOURCE.replace("print(old)", "print(increase(index))",1),
            SOURCE.replace("previous = increase(options.index)", "previous = clear(options.index)",1),
            SOURCE.replace("print(previous)", "print(options)",1),
            SOURCE.replace("if options.clear:", "if options.unknown:"),
            SOURCE.replace("clear(options.index)", "clear(options)"),
            SOURCE.replace("return parser.parse_args()", "return parser.parse_known_args()"),
            SOURCE.replace('action="store_true"', 'action="store_false"'),
            SOURCE.replace("status = report(options.index)", "status = report(2)"),
            SOURCE.replace("return rows[index][1]", "return 126"),
            SOURCE.replace("sys.exit(status)", "sys.exit(report(options.index))"),
            SOURCE.replace("rows[index] = (label, old + 1)", "rows[index] = (label, old + 2147483647)"),
        ):
            with self.subTest(source=source[:120]),self.assertRaises(Unsupported):
                parse_python_schema_state(source,DOMAINS)

    def test_namespace_fields_remain_exact_booleans(self):
        source=SOURCE.replace("def main():", """def flags(options):
    return options.add, options.clear

def main():""").replace("configure(options)\n    status =", """first, second = flags(options)
    if first:
        print("first flag")
    if not second:
        print("no second flag")
    configure(options)
    status =""")
        program,schema=parse_python_schema_state(source,DOMAINS)
        internal=schema_domains(schema,DOMAINS)
        for args in (("0",),("-a","1"),("1","--clear"),("-c","0","--add")):
            expected=actual(source,args)
            self.assertEqual(predict_schema_cli(program,internal,parse_schema_args(schema,DOMAINS,args)),expected)
        for bad in (
            SOURCE.replace("configure(options)\n    status =", "print(options.add)\n    configure(options)\n    status ="),
            SOURCE.replace("sys.exit(status)","sys.exit(options.add)"),
            SOURCE.replace("previous = increase(options.index)", "previous = increase(options.index + options.add)",1),
            SOURCE.replace("configure(options)\n    status =", "alias = options\n    configure(options)\n    status ="),
            SOURCE.replace("configure(options)\n    status =", "alias = (options,)\n    configure(options)\n    status ="),
        ):
            with self.subTest(source=bad[:100]),self.assertRaises(Unsupported):
                parse_python_schema_state(bad,DOMAINS)

    def test_old_profile_arg_count_stays_four(self):
        from blood_anything.data_ir import Function,Program,I32,TupleT,VectorT,ASCII,Rows,Lit,TupleOf,check_state_cli
        plan=Program((Function((I32,)*5,TupleT((VectorT(ASCII),I32)),TupleOf((Rows(ASCII,()),Lit(0)))),),0)
        with self.assertRaises(Unsupported): check_state_cli(plan,((0,1),)*5)
        self.assertEqual(check_schema_cli(plan,((0,1),)*5).max_output_bytes,0)

if __name__=="__main__": unittest.main()
