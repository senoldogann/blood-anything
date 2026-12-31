"""Independent whole-module initialization and provenance tests."""
from hashlib import sha256
from itertools import product
import subprocess
import sys
import unittest
import warnings

from blood_anything.python_whole_schema import inspect_whole_schema, parse_whole_schema
from blood_anything.cli_schema import schema_domains
from blood_anything.data_ir import predict_schema_cli
from blood_anything.process_environment import runtime_environment
from blood_anything.python_source import UnsupportedSource

SOURCE=b'''#!/usr/bin/env python3
from __future__ import print_function
import argparse
import sys
version = __version__ = "test"
__title__ = "authored fixture"
STATE = [(1,"red",0),(2,"blue",1)]

def parse():
    parser = argparse.ArgumentParser()
    parser.add_argument("mask", type=int)
    parser.add_argument("-a", "--activate", action="store_true")
    return parser.parse_args()

def report(n):
    rows = [r for bit,r in zip(format(n,"b")[::-1],STATE) if int(bit)]
    for row in rows:
        print(row[1])
    return 0

def unused():
    import unavailable_fixture_dependency
    unavailable_fixture_dependency.run()

def main():
    args = parse()
    status = report(args.mask)
    sys.exit(status)

if __name__ == "__main__":
    main()
'''


class GateTests(unittest.TestCase):
    def test_exact_original_partition_and_reachable_projection(self):
        plan=inspect_whole_schema(SOURCE)
        self.assertEqual(plan.source_sha256,sha256(SOURCE).hexdigest())
        self.assertEqual(plan.analysis_projection_sha256,sha256(plan.analysis_projection).hexdigest())
        self.assertEqual(b''.join(SOURCE[r.byte_start:r.byte_end] for r in plan.inventory),SOURCE)
        selected=[span for span in plan.inventory if span.selected]
        self.assertEqual(plan.analysis_projection,b'\n'.join(SOURCE[s.byte_start:s.byte_end] for s in selected))
        self.assertEqual(plan.root,'main')
        self.assertEqual(plan.owner,'STATE')
        self.assertEqual(plan.blueprint,'parse')
        self.assertEqual(set(plan.declarations),{'parse','report','main'})
        self.assertEqual(plan.schema.flags[0].aliases,('-a','--activate'))
        manifest=plan.manifest()
        self.assertEqual(manifest['execution_snapshot'],'original')
        self.assertFalse(manifest['source_executed'])
        self.assertNotIn(b'unavailable_fixture_dependency',plan.analysis_projection)
        self.assertNotIn(b'__version__',plan.analysis_projection)
        self.assertEqual([x.kind for x in plan.inventory if 'unused' in x.names],['function'])
        self.assertEqual([x.kind for x in plan.inventory if '__version__' in x.names],['literal_metadata'])
        for span in plan.inventory:
            self.assertEqual(sha256(SOURCE[span.byte_start:span.byte_end]).hexdigest(),span.sha256)

    def test_integrated_proof_and_actual_authored_original(self):
        plan = parse_whole_schema(SOURCE, ((0,3),))
        internal = schema_domains(plan.schema, ((0,3),))
        # Execute only this explicitly authored synthetic original module,
        # not its selected analysis projection and not third-party source.
        for n, flag in product(range(4), (0,1)):
            lines = [text for i,text in enumerate(("red","blue")) if n & (1<<i)]
            expected = ("".join(line+"\n" for line in lines).encode(),b"",0)
            args = ["-a",str(n)] if flag else [str(n)]
            with self.subTest(n=n, flag=flag):
                got = subprocess.run([sys.executable,"-I","-S","-B","-",*args],
                                     input=SOURCE,env=runtime_environment(),capture_output=True,check=False,timeout=5)
                self.assertEqual((got.stdout,got.stderr,got.returncode),expected)
                self.assertEqual(predict_schema_cli(plan.program,internal,(n,flag)),expected)
        large = SOURCE+b"\n"+b"# harmless trivia\n"*300
        self.assertEqual(parse_whole_schema(large,((0,3),)).program,plan.program)

    def test_reachable_previously_unused_body_must_be_proved(self):
        changed = SOURCE.replace(b"    status = report(args.mask)",b"    unused()\n    status = report(args.mask)")
        with self.assertRaises(UnsupportedSource):
            parse_whole_schema(changed,((0,3),))

    def test_decisions_independent_of_application_names(self):
        alternate=SOURCE.replace(b'STATE',b'ROWS').replace(b'report',b'collect').replace(b'main():',b'entry():').replace(b'    main()\n',b'    entry()\n')
        p=inspect_whole_schema(alternate)
        self.assertEqual(p.owner,'ROWS')
        self.assertEqual(p.root,'entry')
        self.assertEqual(set(p.declarations),{'parse','collect','entry'})

    def test_unsafe_original_initialization_rejected_even_when_unused(self):
        replacements=(
            (b'import sys\n',b'import sys\nimport unreviewed_external\n'),
            (b'import sys\n',b'import sys as other\n'),
            (b'from __future__ import print_function',b'from __future__ import annotations'),
            (b'__title__ = "authored fixture"',b'__title__ = invoke_unknown()'),
            (b'__title__ = "authored fixture"',b'__name__ = "not-main"'),
            (b'__title__ = "authored fixture"',b'__builtins__ = None'),
            (b'__title__ = "authored fixture"',b'format = 0'),
            (b'__title__ = "authored fixture"',b'OTHER = [1]'),
            (b'__title__ = "authored fixture"',b'alias = STATE'),
            (b'def unused():',b'def unused(value=unknown()):'),
            (b'def unused():',b'def unused(value: unknown()):'),
            (b'def unused():',b'@unknown\ndef unused():'),
            (b'def unused():',b'def unused():\n    pass\ndef unused():'),
            (b'    main()\n',b'    main()\n    unused()\n'),
        )
        for before,after in replacements:
            with self.subTest(after=after),self.assertRaises(UnsupportedSource):
                inspect_whole_schema(SOURCE.replace(before,after))

    def test_reachable_unknown_and_metadata_dependencies_rejected(self):
        for changed in (
            SOURCE.replace(b'    return 0\n',b'    return unknown()\n'),
            SOURCE.replace(b'    return 0\n',b'    return version\n'),
            SOURCE.replace(b'    return 0\n',b'    return report(n)\n'),
        ):
            with self.subTest(changed=changed),self.assertRaises(UnsupportedSource):
                inspect_whole_schema(changed)

    def test_unreachable_body_with_compile_error_is_rejected(self):
        for statement in (b"break", b"continue", b"await unknown()"):
            changed = SOURCE.replace(b"    unavailable_fixture_dependency.run()", b"    " + statement)
            with self.subTest(statement=statement):
                # AST and symtable alone accept these dead-body statements.
                with self.assertRaises(SyntaxError):
                    compile(changed, "<fixture>", "exec", dont_inherit=True, optimize=0)
                with self.assertRaises(UnsupportedSource):
                    inspect_whole_schema(changed)

    def test_unreachable_compile_diagnostic_rejected_without_leaking_warning(self):
        for statement in (b"return 1 is 1", b"assert (1, 2)", b'return "\\q"'):
            changed = SOURCE.replace(b"    unavailable_fixture_dependency.run()", b"    " + statement)
            with self.subTest(statement=statement):
                with warnings.catch_warnings(record=True) as actual:
                    warnings.simplefilter("always")
                    compile(changed, "<fixture>", "exec", dont_inherit=True, optimize=0)
                self.assertTrue(actual, "fixture must have a real compile diagnostic")
                with warnings.catch_warnings(record=True) as leaked:
                    warnings.simplefilter("always")
                    with self.assertRaises(UnsupportedSource):
                        inspect_whole_schema(changed)
                self.assertEqual(leaked, [])
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    with self.assertRaises(UnsupportedSource):
                        inspect_whole_schema(changed)

    def test_compilable_unreachable_body_is_not_executed(self):
        changed = SOURCE.replace(b"    unavailable_fixture_dependency.run()",
                                 b'    raise AssertionError("must not execute")')
        plan = inspect_whole_schema(changed)
        self.assertNotIn("unused", plan.declarations)
        self.assertFalse(plan.manifest()["source_executed"])

    def test_byte_contract_and_larger_bounded_source(self):
        large=SOURCE+b'\n'+b'# harmless trivia\n'*300
        self.assertGreater(len(large),4096)
        self.assertLessEqual(len(large),16384)
        self.assertEqual(inspect_whole_schema(large).source_sha256,sha256(large).hexdigest())
        for changed in (SOURCE.replace(b'\n',b'\r\n'),SOURCE+b'\x00',SOURCE+b'#x\n'*7000,SOURCE[:-1]):
            with self.subTest(size=len(changed)),self.assertRaises(UnsupportedSource):
                inspect_whole_schema(changed)


if __name__=='__main__': unittest.main()
