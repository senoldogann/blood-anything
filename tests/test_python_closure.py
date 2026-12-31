"""Exact selected-closure provenance, dependencies and re-admission tests."""
import hashlib
import unittest

from blood_anything.python_closure import ExtractionError, extract_python_closure
from blood_anything.python_source import UnsupportedSource
from blood_anything.data_ir import predict, result_schema

SOURCE = b'''#!/usr/bin/env python3
from __future__ import print_function
# Import is inventoried, never executed by the extractor.
import nonexistent_external_service

# Selected immutable initial value.
TABLE = [(8, "eight"), (3, "three")]
IGNORED = "metadata"

def helper(n):
    return [row for bit, row in zip(format(n, "b")[::-1], TABLE) if int(bit)]

def choice(n):
    return [item[1] for item in helper(n)]

def change_table():
    TABLE[0] = (9, "changed")

if __name__ == "__main__":
    raise Exception("must not execute")
'''


class ExtractionTests(unittest.TestCase):
    def test_exact_slice_and_complete_inventory(self):
        plan = extract_python_closure(SOURCE, 'choice', ((0, 7),))
        self.assertEqual(plan.source_sha256, hashlib.sha256(SOURCE).hexdigest())
        self.assertFalse(plan.manifest()['module_initialized'])
        self.assertFalse(plan.manifest()['source_executed'])
        self.assertEqual(plan.extracted_sha256, hashlib.sha256(plan.source).hexdigest())
        included = [row for row in plan.inventory if row.selected]
        self.assertEqual([row.names for row in included], [('TABLE',), ('helper',), ('choice',)])
        self.assertEqual(plan.source, b'\n'.join(SOURCE[r.byte_start:r.byte_end] for r in included))
        self.assertNotIn(b'nonexistent_external_service', plan.source)
        self.assertNotIn(b'change_table', plan.source)
        self.assertNotIn(b'__main__', plan.source)
        self.assertEqual(predict(plan.program, ((0, 7),), (2,)), ["three"])
        self.assertEqual(result_schema(plan.program), {"vector": "ascii"})
        self.assertEqual(b''.join(SOURCE[r.byte_start:r.byte_end] for r in plan.inventory), SOURCE)
        self.assertEqual({name for row in plan.inventory for name in row.names},
                         {'print_function', 'nonexistent_external_service', 'TABLE', 'IGNORED',
                          'helper', 'choice', 'change_table'})
        for row in plan.inventory:
            self.assertEqual(hashlib.sha256(SOURCE[row.byte_start:row.byte_end]).hexdigest(),row.sha256)

    def test_comprehension_binding_and_lexical_shadow(self):
        src=b'''DATA = [1, 2]
OTHER = [3]
def selected():
    return [DATA for DATA in DATA]
def excluded():
    return OTHER
'''
        plan=extract_python_closure(src,'selected', ())
        self.assertEqual([row.names for row in plan.inventory if row.selected],[('DATA',),('selected',)])

    def test_config_id_is_not_part_of_the_algorithm(self):
        src=SOURCE.replace(b'TABLE',b'ROWS').replace(b'choice',b'report')
        plan=extract_python_closure(src,'report', ((0, 7),))
        self.assertEqual([row.names for row in plan.inventory if row.selected],
                         [('ROWS',),('helper',),('report',)])

    def test_unsupported_boundary_rejects_before_any_source_result(self):
        invalid=(
            b'x=[1]\nx[0]=9\ndef f():return x\n',
            b'x=[]\ndef f():return x\nprint(0)\n',
            b'import unknown\ndef f():return unknown\n',
            b'def f():return missing\n',
            b'from external import *\ndef f():return 1\n',
            b'def f():return 1\ndef f():return 2\n',
            b'@unknown\ndef excluded():return 1\ndef f():return 2\n',
            b'def excluded(n=unknown()):return n\ndef f():return 1\n',
            b'__builtins__=None\ndef f():return 1\n',
            b'__name__="__main__"\ndef f():return 1\n',
            b'import external as __file__\ndef f():return 1\n',
            b'enabled=1; disabled=2\ndef f():return enabled\n',
            b'format=1\ndef f():return format(1,"b")\n',
            b'from __future__ import annotations\ndef f():return 1\n',
            b'if __name__ == "__main__":\n    pass\ndef f():return 1\n',
            b'# coding: cp1252\ndef f():return 1\n',
            b'def f():return 1\r\n',
        )
        for raw in invalid:
            with self.subTest(raw=raw),self.assertRaises(ExtractionError):
                extract_python_closure(raw,'f', ())

    def test_selected_artifact_requires_actual_v6_proof(self):
        # The global dependency is statically known, but unsafe max is not admitted.
        src=b'TABLE=[1]\ndef f(n):return max([x for x in TABLE if n])\n'
        with self.assertRaises(UnsupportedSource):
            extract_python_closure(src,'f',((0,1),))
        # Even with an omitted effectful function, never execute a selected one.
        src=b'def f():\n    print(1)\n    return 2\n'
        with self.assertRaises(UnsupportedSource):
            extract_python_closure(src,'f',())

    def test_recursive_closure_rejected(self):
        with self.assertRaises(ExtractionError):
            extract_python_closure(b'def f():return g()\ndef g():return f()\n','f', ())

    def test_ambiguous_root_and_noncanonical_source(self):
        for raw,name in ((b'data=1\n','data'),(b'def f():return 1\n','other'),
                         (b'def f():return 1','f'),(b'def f():return 1\n\x00','f')):
            with self.subTest(raw=raw),self.assertRaises(ExtractionError):
                extract_python_closure(raw,name,())


if __name__=='__main__': unittest.main()
