"""Source-independent admission and actual authored Python value semantics."""

import json
import subprocess
import sys
import unittest

from blood_anything.data_ir import Unsupported, check, predict, validate_argv
from blood_anything.python_data import parse_python_data

SOURCE = '''
"""Independent weighted label fold."""
items = [(-3, "apples"), (7, "lemons"), (22, "lemons"), (4, "plums")]

def pick(n):
    return [pair[1] for pair in zip(format(n, "b")[::-1], items) if int(pair[0])]

def names(n):
    return [item[1] for item in pick(n)]

def top(n):
    values = [item[0] for item in pick(n)]
    if not values:
        return -9
    return max(values)

def report(n):
    return pick(n), names(n), top(n)
'''


def actual(source,name,args):
    # Authored fixtures only. No repository imports or external code execution.
    text = source + "\nprint(" + name + "(" + ",".join(map(str,args)) + "))\n"
    p = subprocess.run([sys.executable,"-I","-S","-B","-"],input=text.encode("ascii"),
                       capture_output=True,env={'PATH':'','LC_ALL':'C'},check=True,timeout=4)
    if p.stderr: raise AssertionError(p.stderr)
    import ast
    return ast.literal_eval(p.stdout.decode("ascii"))


class PythonDataTests(unittest.TestCase):
    def test_literal_table_closure_and_argument_semantics(self):
        domain=((0,127),)
        plan=parse_python_data(SOURCE,"report",domain)
        for n in range(128):
            selected=[r for i,r in enumerate([(-3,'apples'),(7,'lemons'),(22,'lemons'),(4,'plums')])
                      if (n//(2**i))%2]
            expected=(selected,[x[1] for x in selected],max((x[0] for x in selected),default=-9))
            with self.subTest(n=n):
                self.assertEqual(predict(plan,domain,(n,)),expected)
                self.assertEqual(actual(SOURCE,"report",(n,)),expected)
        self.assertEqual(validate_argv(plan,domain,("0007",)),(7,))
        for args in ((),("","7"),("+7",),("00128",),("128",),("١",),("1_0",)):
            with self.subTest(args=args),self.assertRaises(Unsupported):
                validate_argv(plan,domain,args)
        self.assertEqual(len(plan.functions),4)
        self.assertLess(check(plan,domain).max_output_bytes,1024)

    def test_lexical_assignment_and_branch_fallthrough(self):
        source="""
def report(x):
    labels = [1, 2]
    old = labels
    if x:
        labels = [3]
    else:
        labels = [4, 5]
    return old, labels
"""
        plan=parse_python_data(source,"report",((0,2),))
        for x in range(3):
            self.assertEqual(predict(plan,((0,2),),(x,)),actual(source,"report",(x,)))
        source="""
def report(x):
    if x:
        local = [1]
    return local
"""
        with self.assertRaises(Unsupported):
            parse_python_data(source,"report",((0,1),))

    def test_source_refuses_hidden_effects_unstable_returns_and_aliases(self):
        for mutation in (
            "import os\n"+SOURCE,
            SOURCE+"\nprint(0)\n",
            SOURCE+"\ndef unrelated(): return 1\n",
            SOURCE.replace("def names(n):","@print\ndef names(n):"),
            SOURCE.replace("def names(n):","def names(n=print(1)):"),
            SOURCE.replace("def names(n):","def names(n: print(1)):"),
            SOURCE.replace("return [item[1] for item in pick(n)]","return [item[1] for item in pick(n) for x in [1]]"),
            SOURCE.replace("return [item[1] for item in pick(n)]","return [item[1] for item in pick(n) if 1 if 2]"),
            SOURCE.replace("return [item[1] for item in pick(n)]","return [item[1] for item in pick(n) if open('ignored')]"),
            SOURCE.replace("return [item[1] for item in pick(n)]","return zip(pick(n),pick(n))"),
            SOURCE.replace("return [item[1] for item in pick(n)]","return [item[True] for item in pick(n)]"),
            SOURCE.replace("return [item[1] for item in pick(n)]","return [item[n] for item in pick(n)]"),
            SOURCE.replace("return max(values)","return values"),
            SOURCE.replace("return max(values)","return report(n)"),
            SOURCE.replace("values = [item[0] for item in pick(n)]","items.append((-1,'x'))\n    values = [item[0] for item in pick(n)]"),
            SOURCE.replace("values = [item[0] for item in pick(n)]","global items\n    values = [item[0] for item in pick(n)]"),
            SOURCE.replace('if not values:', 'if not values:').replace('return -9','return -9\n        unknown(1)'),
            SOURCE.replace('"apples"','"\\x00"'),
            SOURCE.replace('"apples"','"\\u2603"'),
            "# coding: utf-16\r"+SOURCE,
            " \r# coding: utf-16\r"+SOURCE,
        ):
            with self.subTest(mutation=mutation[:100]), self.assertRaises(Unsupported):
                parse_python_data(mutation,"report",((0,127),))

    def test_local_before_assignment_cannot_read_global(self):
        source="""items = [7]
def report(n):
    before = items
    items = [1]
    return before
"""
        with self.assertRaises(Unsupported):
            parse_python_data(source,"report",((0,1),))

    def test_truthy_and_falsey_vector_guards_preserve_nonempty_proof(self):
        source="""
def report(n):
    rows = [value for value in [7, 9] if n]
    if rows:
        return max(rows)
    return 0
"""
        for variant in (source, source.replace("if rows:\n        return max(rows)\n    return 0","return max(rows) if rows else 0")):
            plan=parse_python_data(variant,"report",((0,1),))
            for n in range(2):
                self.assertEqual(predict(plan,((0,1),),(n,)),actual(variant,"report",(n,)))

    def test_flat_tuple_binder_and_wire_bound(self):
        source=r"""
def report(n):
    rows = [(bit, word) for bit, word in zip(format(n, 'b')[::-1], ["\\", "\""]) if int(bit)]
    return rows, ("space", True, -2147483648)
"""
        plan=parse_python_data(source,"report",((0,7),))
        from blood_anything.data_ir import result_schema
        for n in range(8):
            result=predict(plan,((0,7),),(n,))
            self.assertEqual(result,actual(source,"report",(n,)))
            wire=json.dumps({"schema":result_schema(plan),"value":result},
                            ensure_ascii=True,separators=(",",":"))+"\n"
            self.assertLessEqual(len(wire.encode("ascii")),check(plan,((0,7),)).max_output_bytes)

    def test_domain_and_return_sort_contract(self):
        source="""def report(n):
    if n: return (1, "x")
    return (2, "y")
"""
        plan=parse_python_data(source,"report",((0,1),))
        self.assertEqual(predict(plan,((0,1),),(1,)),(1,"x"))
        for domain in ((),((0,10000),),((True,1),),((-1,1),),((0,1),(0,1))):
            with self.subTest(domain=domain),self.assertRaises(Unsupported):
                parse_python_data(source,"report",domain)

if __name__=="__main__": unittest.main()
