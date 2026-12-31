"""Independent contract tests for the scratch structured-IR prototype."""

from dataclasses import replace
import math
import random
import subprocess
import sys
import unittest

from blood_anything.block_ir import (
    Arg, Assign, Binary, Call, Compare, Domain, Exit, Function, If, IntLiteral,
    Print, Program, Ref, Return, UnsupportedSource, While,
    check_program, predict, validate_argv,
)
from blood_anything.python_block import parse_python_block

GCD = '''import sys
def common(a, b):
    while b > 0:
        a, b = b, a % b
    return a
if __name__ == "__main__":
    print(common(int(sys.argv[1]), int(sys.argv[2])))
'''

CLASSIFIER = '''import sys
def classify(mask):
    total = 0
    if mask % 2 == 1:
        total += 8
    if (mask // 4) % 2 == 1:
        total += 3
    if mask >= 32:
        total += 1
    return total
if __name__ == "__main__":
    score = classify(int(sys.argv[1]))
    print(score)
    if score > 0:
        sys.exit(1)
'''


def run_python(source, args):
    run = subprocess.run([sys.executable, '-I', '-S', '-B', '-', *args],
                         input=source.encode('ascii'), capture_output=True, timeout=5,
                         env={'PATH': '', 'LC_ALL': 'C'}, check=False)
    return run.stdout, run.stderr, run.returncode


class StructuredIRTests(unittest.TestCase):
    def test_generic_gcd_ir_and_reference_match_independent_real_python(self):
        plan = parse_python_block(GCD, Domain(2, 9999))
        self.assertEqual(len(plan.functions), 1)
        self.assertEqual(plan.functions[0], Function(2, 2, (
            While(Compare('>', Ref(1), IntLiteral(0)), (
                Assign((0, 1), (Ref(1), Binary('%', Ref(0), Ref(1)))),
            )), Return(Ref(0)),
        )))
        cert = check_program(plan)
        self.assertGreater(cert.max_steps, 0)
        self.assertLessEqual(cert.max_output_bytes, 12)
        rng = random.Random(5017)
        pairs = [(0, 0), (9999, 0), (0, 9999), (48, 18), (18, 48), (610, 987), (9999, 9998)]
        pairs += [(rng.randrange(10000), rng.randrange(10000)) for _ in range(25)]
        for a, b in pairs:
            argv = (str(a), str(b))
            gold = (f'{math.gcd(a,b)}\n'.encode(), b'', 0)
            with self.subTest(a=a, b=b):
                self.assertEqual(predict(plan, argv), gold)
                self.assertEqual(run_python(GCD, argv), gold)
        renamed = GCD.replace('common', 'measure').replace('a, b', 'x, y').replace('while b >', 'while y >').replace('= b, a % b', '= y, x % y').replace('return a', 'return x')
        self.assertEqual(parse_python_block(renamed, Domain(2, 9999)), plan)

    def test_unrelated_bitmask_classification_and_exit(self):
        plan = parse_python_block(CLASSIFIER, Domain(1, 63))
        for mask in range(64):
            score = (8 if mask & 1 else 0) + (3 if mask & 4 else 0) + (1 if mask & 32 else 0)
            expected = (f'{score}\n'.encode(), b'', int(score > 0))
            args = (str(mask),)
            with self.subTest(mask=mask):
                self.assertEqual(predict(plan, args), expected)
                self.assertEqual(run_python(CLASSIFIER, args), expected)
        changed = parse_python_block(CLASSIFIER.replace('total += 8', 'total += 9'), Domain(1, 63))
        self.assertNotEqual(changed, plan)
        self.assertEqual(predict(changed, ('1',)), (b'9\n', b'', 1))

    def test_loop_progress_transfers_and_simultaneous_assignment(self):
        for evolution in ('n -= 1', 'n = n // 2', 'old = n\n        n = n % old'):
            source = f'''import sys
def drain(n):
    while n > 0:
        {evolution}
    return n
if __name__ == '__main__':
    print(drain(int(sys.argv[1])))
'''
            program = parse_python_block(source, Domain(1, 64))
            for n in ('0','1','63','64'):
                self.assertEqual(predict(program, (n,)), (b'0\n',b'',0))
        source = '''import sys
def swap(a,b):
    a,b=b,a
    return a * 100 + b
if __name__ == '__main__':
    print(swap(int(sys.argv[1]),int(sys.argv[2])))
'''
        self.assertEqual(predict(parse_python_block(source, Domain(2, 99)), ('12','34')), (b'3412\n',b'',0))

    def test_while_rejects_nonprogress_on_any_reachable_backedge(self):
        for update in (
            'n = n', 'n += 1', 'n = n // 1', 'n = n % (n + 1)',
            'if n % 2 == 0:\n            n -= 1\n        else:\n            n = n',
            'n = n - 2',  # strict decrease but can become negative at n == 1
        ):
            source=f'''import sys
def drain(n):
    while n > 0:
        {update}
    return n
if __name__ == '__main__':
    print(drain(int(sys.argv[1])))
'''
            with self.subTest(update=update), self.assertRaises(UnsupportedSource):
                parse_python_block(source, Domain(1, 64))

    def test_guard_refinement_and_return_paths(self):
        source = '''import sys
def checked(n):
    if n == 0:
        return 2147483647 + n
    else:
        return n
if __name__ == '__main__':
    print(checked(int(sys.argv[1])))
'''
        program=parse_python_block(source,Domain(1,64))
        self.assertEqual(predict(program,('0',)),(b'2147483647\n',b'',0))
        self.assertEqual(predict(program,('1',)),(b'1\n',b'',0))
        early='''import sys
def drain(n):
    while n > 0:
        if n == 1:
            return 5
        n -= 1
    return 0
if __name__ == '__main__':
    print(drain(int(sys.argv[1])))
'''
        program=parse_python_block(early,Domain(1,64))
        self.assertEqual(predict(program,('0',)),(b'0\n',b'',0))
        self.assertEqual(predict(program,('64',)),(b'5\n',b'',0))

    def test_unproven_ranges_assignment_calls_and_hidden_effects_reject(self):
        for body in (
            'return (2147483647 + n) - n',
            'return n % 0',
            'return (-n) % 1',
            'return n // n',
            'return True',
            'if n > 0:\n        local = n\n    return local',
            'if n > 0:\n        return n',
            'return f(n)',
            'if n < 0:\n        open("never", "w")\n    return n',
            'print(n)\n    return n',
            'return int(sys.argv[1])',
            'return n + unknown',
            'return n or 0',
            'while n > 0:\n        n -= 1\n        continue\n    return n',
        ):
            source=f'''import sys
def f(n):
    {body}
if __name__ == '__main__':
    print(f(int(sys.argv[1])))
'''
            with self.subTest(body=body), self.assertRaises(UnsupportedSource):
                parse_python_block(source,Domain(1,64))
        for mutation in (
            GCD.replace('import sys','import sys, os'),
            GCD.replace('def common(a, b):','def common(a=print(1), b=1):'),
            GCD.replace('def common(a, b):','@print\ndef common(a, b):'),
            GCD.replace('def common(a, b):','def common(sys, b):'),
            GCD.replace('int(sys.argv[1])','int(sys.argv[True])'),
            GCD.replace('int(sys.argv[1])','int(sys.argv[0])'),
            GCD.replace('int(sys.argv[1])','int(sys.argv[3])'),
            GCD.replace('a, b = b, a % b','a, a = b, a % b'),
            GCD + ' ' * 4096,
            GCD + '\nprint(0)',
        ):
            with self.subTest(mutation=mutation[:100]), self.assertRaises(UnsupportedSource):
                parse_python_block(mutation,Domain(2,9999))

    def test_effect_cost_output_bounds_and_domain(self):
        program=parse_python_block(GCD,Domain(2,99))
        validate_argv(program,('0001','0099'))
        for args in ((),('1',),('1','2','3'),('100','1'),('12345','1'),('','1'),('é','1'),('１２','1'),('-1','1'),(' 1','1'),('1_2','1')):
            with self.subTest(args=args), self.assertRaises(UnsupportedSource):
                validate_argv(program,args)
        output_loop='''import sys
if __name__ == '__main__':
    n = int(sys.argv[1])
    while n > 0:
        print(n)
        n -= 1
'''
        with self.assertRaises(UnsupportedSource):
            parse_python_block(output_loop,Domain(1,9999))
        with self.assertRaises(UnsupportedSource):
            parse_python_block("import sys\nif __name__ == '__main__':\n    sys.exit(126)\n",Domain(0,0))
        cert=check_program(parse_python_block(output_loop,Domain(1,4)))
        self.assertGreaterEqual(cert.max_output_bytes,8)

    def test_unreachable_type_mismatch_and_deep_entry_guard_reject(self):
        deep='import sys\nif 1'+'+1'*1500+':\n    print(1)\n'
        self.assertLess(len(deep),4096)
        with self.assertRaises(UnsupportedSource):
            parse_python_block(deep,Domain(0,0))
        source="""import sys
if __name__ == '__main__':
    if 1 == 1:
        print(1)
    else:
        print(1 == 1)
"""
        with self.assertRaises(UnsupportedSource):
            parse_python_block(source,Domain(0,0))
        for statement in (
            Print(Compare('==',IntLiteral(1),IntLiteral(1))),
            Assign((0,),(Compare('==',IntLiteral(1),IntLiteral(1)),)),
            If(IntLiteral(1),(),()),
        ):
            bad=Program(Domain(0,0),(),1,(
                If(Compare('==',IntLiteral(1),IntLiteral(1)),(Print(IntLiteral(1)),),(statement,)),
            ))
            with self.subTest(statement=statement), self.assertRaises(UnsupportedSource):
                check_program(bad)

    def test_loop_zero_iteration_assignment_and_composed_cost_reject(self):
        zero_path="""import sys
if __name__ == '__main__':
    n = int(sys.argv[1])
    while n > 0:
        x = n
        n -= 1
    print(x)
"""
        with self.assertRaises(UnsupportedSource):
            parse_python_block(zero_path,Domain(1,63))
        nested_call="""import sys
def drain(n):
    while n > 0:
        n -= 1
    return n
if __name__ == '__main__':
    n = int(sys.argv[1])
    while n > 0:
        local = drain(n)
        n -= 1
    print(n)
"""
        with self.assertRaisesRegex(UnsupportedSource,'work bound'):
            parse_python_block(nested_call,Domain(1,9999))

    def test_literal_range_digit_sum_and_target_semantics(self):
        source="""import sys
def digit_sum(n):
    total = 0
    for step in range(4):
        total += n % 10
        n //= 10
    return total
if __name__ == '__main__':
    print(digit_sum(int(sys.argv[1])))
"""
        plan=parse_python_block(source,Domain(1,9999))
        for number in (0,1,7,9,10,99,100,999,1000,1234,9080,9999):
            args=(str(number),); gold=(f'{sum(map(int,str(number)))}\n'.encode(),b'',0)
            with self.subTest(number=number):
                self.assertEqual(predict(plan,args),gold)
                self.assertEqual(run_python(source,args),gold)
        target="""import sys
if __name__ == '__main__':
    index = 7
    for index in range(0):
        index += 9
    print(index)
    for index in range(4):
        index += 9
    print(index)
"""
        self.assertEqual(predict(parse_python_block(target,Domain(0,0)),()),(b'7\n12\n',b'',0))
        self.assertEqual(run_python(target,()),(b'7\n12\n',b'',0))
        early="""import sys
def choose(n):
    for i in range(4):
        if i == n:
            return i + 10
    return 99
if __name__ == '__main__':
    print(choose(int(sys.argv[1])))
"""
        plan=parse_python_block(early,Domain(1,4))
        for n in range(5):
            expected=(f'{10+n if n<4 else 99}\n'.encode(),b'',0)
            self.assertEqual(predict(plan,(str(n),)),expected)
            self.assertEqual(run_python(early,(str(n),)),expected)

    def test_ranked_loops_with_accumulating_state_and_early_returns(self):
        source = """import sys
def fold(n):
    total = 0
    while n > 0:
        if n == 7:
            return total + 100
        total, n = total + n % 10, n // 10
    return total
if __name__ == '__main__':
    print(fold(int(sys.argv[1])))
"""
        plan = parse_python_block(source, Domain(1, 9999))
        # Returning inside the loop must not replace the ordinary zero-rank
        # exits, and a later zero may be reached after any number of rounds.
        for n, value in ((0, 0), (7, 100), (79, 109), (707, 107), (99, 18),
                         (1000, 1), (1234, 10), (9999, 36)):
            expected = (f"{value}\n".encode(), b"", 0)
            with self.subTest(n=n):
                self.assertEqual(predict(plan, (str(n),)), expected)
                self.assertEqual(run_python(source, (str(n),)), expected)

    def test_small_round_loop_preserves_output_and_rejects_unproven_paths(self):
        source = """import sys
if __name__ == '__main__':
    n = int(sys.argv[1])
    rounds = 0
    while n > 0:
        rounds += 1
        print(rounds)
        n //= 2
    print(rounds)
"""
        program = parse_python_block(source, Domain(1, 9999))
        for n in (0, 1, 2, 15, 16, 8192, 9999):
            count = n.bit_length()
            expected = ("".join(f"{i}\n" for i in (*range(1, count+1), count)).encode(), b"", 0)
            with self.subTest(n=n):
                self.assertEqual(predict(program, (str(n),)), expected)
                self.assertEqual(run_python(source, (str(n),)), expected)
                self.assertGreaterEqual(check_program(program).max_output_bytes, len(expected[0]))
        for mutation in (
            source.replace("n //= 2", "n //= 1"),   # No decreasing backedge
            source.replace("n //= 2", "n -= 2"),    # Reachable negative backedge
            source.replace("n //= 2", "n -= 1"),    # Output exceeds this profile
            source + "    print(1 // (14 - rounds))\n",
        ):
            with self.subTest(mutation=mutation), self.assertRaises(UnsupportedSource):
                parse_python_block(mutation, Domain(1, 9999))

    def test_range_rejects_dynamic_count_shadow_and_zero_iteration_unbound(self):
        template="""import sys
if __name__ == '__main__':
    for index in range(0):
        index += 1
    print(index)
"""
        for source in (
            template,
            template.replace('range(0)','range(65)'),
            template.replace('range(0)','range(-1)'),
            template.replace('range(0)','range(True)'),
            template.replace('range(0)','range(1,2)'),
            template.replace('range(0)','range(int(sys.argv[1]))'),
            template.replace('    for index','    range = 1\n    for index'),
            template.replace('range(0)','range(1)').replace('        index += 1','        while index > 0:\n            index -= 1'),
            template.replace('range(0)','range(1)').replace('    print(index)','    else: print(0)\n    print(index)'),
        ):
            with self.subTest(source=source[:90]),self.assertRaises(UnsupportedSource):
                parse_python_block(source,Domain(1,63))

    def test_non_ascii_source_and_syntactically_dead_statements_reject(self):
        for source in (
            GCD.replace('common','cómmon'),
            GCD+'# é\n',
            "import sys\nif __name__ == '__main__':\n    if 1 == 1: print(1)\n    else: sys.exit(0); print(2)\n",
            "import sys\nif __name__ == '__main__':\n    print(-2147483648)\n",
        ):
            with self.subTest(source=source[:80]),self.assertRaises(UnsupportedSource):
                parse_python_block(source,Domain(2,9999))

    def test_direct_frontend_honors_the_python_source_encoding_contract(self):
        # Parsing a Unicode string silently ignores PEP 263. CPython executes
        # original bytes, so an ignored declaration can change even ASCII code.
        plain = "import sys\nif __name__ == '__main__':\n    print(1)\n"
        for prefix in ("# coding: utf-16\n",
                       "#!/usr/bin/env python\n# coding: missing-encoding\n",
                       "\r# coding: utf-16\r",
                       " \r# coding: utf-16\r\n"):
            source = prefix + plain
            with self.subTest(prefix=prefix):
                self.assertNotEqual(run_python(source, ())[2], 0)
                with self.assertRaises(UnsupportedSource):
                    parse_python_block(source, Domain(0, 0))
        for source in ("# coding: utf-8\n" + plain,
                       "# first line\n# ordinary comment\n# coding: utf-16\n" + plain):
            self.assertEqual(predict(parse_python_block(source, Domain(0, 0)), ()),
                             run_python(source, ()))

    def test_ir_checker_not_dependent_on_ast_parser(self):
        # Construct a distinct legal program with no Python AST or source names.
        independent=Program(Domain(1,63),(),1,(
            Assign((0,),(Binary('*',Arg(0),IntLiteral(2)),)),
            Print(Ref(0)),
        ))
        check_program(independent)
        self.assertEqual(predict(independent,('21',)),(b'42\n',b'',0))
        for forged in (
            replace(independent,entry=(Print(Ref(0)),)),
            replace(independent,entry=(Print(Arg(1)),)),
            replace(independent,entry=(Print(IntLiteral(True)),)),
            replace(independent,entry=(Print(Binary('eval',IntLiteral(1),IntLiteral(2))),)),
            replace(independent,entry=(Print(Call(0,())),)),
            replace(independent,entry=(Assign((0,0),(IntLiteral(1),IntLiteral(2))),)),
            replace(independent,entry=(Return(IntLiteral(0)),)),
            replace(independent,entry=(Exit(IntLiteral(126)),)),
            replace(independent,entry=list(independent.entry)),
            replace(independent,domain=Domain(True,63)),
        ):
            with self.subTest(forged=forged), self.assertRaises(UnsupportedSource):
                check_program(forged)


if __name__ == '__main__':
    unittest.main()
