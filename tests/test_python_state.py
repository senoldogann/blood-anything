"""Actual authored CPython observations for unique local state and CLI effects."""

from itertools import product
import subprocess
import sys
import unittest

from blood_anything.data_ir import check_state_cli, predict_state_cli, validate_state_argv, Unsupported
from blood_anything.python_state import parse_python_state

SOURCE='''import sys
def report(n, flag):
    rows = [("red", 0), ("green", 1), ("blue", 0)]
    positions = {"first":0, "last":2}
    position = positions["last"] if flag else positions["first"]
    label, old = rows[position]
    rows[position] = (label, 1)
    selected = [row for bit,row in zip(format(n,"b")[::-1],rows) if int(bit)]
    codes = [row[1] for row in selected]
    status = max(codes) if codes else 0
    if selected:
        print("Selected:")
        print("")
    for item in selected:
        print("> %s" % item[0])
    print(status)
    return status
if __name__ == "__main__":
    sys.exit(report(int(sys.argv[1]), int(sys.argv[2])))
'''
DOMAIN=((0,15),(0,1))


def actual(source,args):
    p=subprocess.run([sys.executable,"-I","-S","-B","-",*args],input=source.encode("ascii"),
                     capture_output=True,env={'PATH':'','LC_ALL':'C'},check=False,timeout=4)
    return p.stdout,p.stderr,p.returncode


class PythonStateTests(unittest.TestCase):
    def test_exact_owned_rows_and_trace_against_actual_python(self):
        plan=parse_python_state(SOURCE,DOMAIN)
        for mask,flag in product(range(16),range(2)):
            picked=[name for i,name in enumerate(("red","green","blue")) if (mask//2**i)%2]
            status=int(any((mask//2**i)%2 and active for i,active in enumerate((flag==0,True,flag==1))))
            expected=((("Selected:\n\n"+''.join("> "+name+"\n" for name in picked)) if picked else "")
                      +str(status)+"\n").encode(),b"",status
            with self.subTest(mask=mask,flag=flag):
                self.assertEqual(predict_state_cli(plan,DOMAIN,(mask,flag)),expected)
                self.assertEqual(actual(SOURCE,(str(mask),str(flag))),expected)
                self.assertGreaterEqual(check_state_cli(plan,DOMAIN).max_output_bytes,len(expected[0]))
        self.assertEqual(validate_state_argv(plan,DOMAIN,("0001","0000")),(1,0))

    def test_separate_pure_helper_and_branch_replacement(self):
        source='''import sys
def message(n):
    return "on" if n else "off"
def main(n):
    rows = [("left", 0),("right", 1)]
    label, old = rows[0]
    if n:
        rows[0] = (message(n),1)
    else:
        rows[0] = (label,0)
    print(rows[0][0])
    return rows[0][1]
if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1])))
'''
        plan=parse_python_state(source,((0,1),))
        for n in range(2):
            self.assertEqual(predict_state_cli(plan,((0,1),),(n,)),actual(source,(str(n),)))

    def test_reject_aliases_hidden_effects_unsafe_index_and_loop_exit(self):
        mutations=(
            SOURCE.replace('positions =', 'alias = rows\n    positions ='),
            SOURCE.replace('positions =', 'alias = (rows,)\n    positions ='),
            SOURCE.replace('positions =', 'alias = [rows for unused in [0]]\n    positions ='),
            SOURCE.replace('positions =', 'other = [0]\n    other[0] = 1\n    positions ='),
            SOURCE.replace('for item in selected:', 'for rows in selected:').replace('print("> %s" % item[0])','print("> %s" % rows[0])'),
            SOURCE.replace('for item in selected:', 'for selected in selected:').replace('print("> %s" % item[0])','print("> %s" % selected[0])'),
            SOURCE.replace('positions =', 'print(rows)\n    positions ='),
            SOURCE.replace('positions =', 'rows = [("next", 0)]\n    positions ='),
            SOURCE.replace('rows = [("red", 0), ("green", 1), ("blue", 0)]','rows = [("red", [0]), ("green", [1]), ("blue", [0])]'),
            SOURCE.replace('position = positions["last"] if flag else positions["first"]','position = n'),
            SOURCE.replace('positions["last"]','positions["missing"]'),
            SOURCE.replace('label, old =','label, label ='),
            SOURCE.replace('print("> %s" % item[0])','rows[0] = ("mutated",1)'),
            SOURCE.replace('print(status)','print(item[0])'),
            SOURCE.replace('print(status)','print(status, status)'),
            SOURCE.replace('print(status)','print(status, end="!")'),
            SOURCE.replace('print(status)','print("bad %r" % "x")'),
            SOURCE.replace('return status','return 126'),
            SOURCE.replace('int(sys.argv[2])','int(sys.argv[1])'),
            SOURCE.replace('def report(n, flag):','def report(n, print):'),
            SOURCE.replace('positions =','sys = 1\n    positions ='),
            SOURCE.replace('import sys','import sys, os'),
            SOURCE.replace('import sys','import sys\nrows = [1]'),
            SOURCE.replace('    positions =','    alias = leak(rows)\n    positions =').replace('def report','def leak(x): return x\ndef report'),
            SOURCE.replace('    positions =','    leak = 1\n    positions =').replace('return status','return leak(status)').replace('def report','def leak(x): return x\ndef report'),
        )
        for source in mutations:
            with self.subTest(source=source[:120]),self.assertRaises(Unsupported):
                parse_python_state(source,DOMAIN)

if __name__=="__main__": unittest.main()
