"""Independent CPython function transport tests; no IR predictor participates."""

import json
import subprocess
import unittest

from blood_anything.function_observation import observer_command


class FunctionObservationTests(unittest.TestCase):
    def observe(self, source, schema, *args):
        return subprocess.run(observer_command('entry', schema) + list(args),
                              input=source.encode('ascii'), capture_output=True,
                              env={'LC_ALL': 'C', 'PATH': ''}, timeout=5, check=False)

    def test_exact_scalar_tuple_and_vector_wire_uses_actual_return(self):
        source = 'def entry(n):\n    return (n, "\\\"\\\\$", [n, 3], n == 7)\n'
        schema = {'tuple': ['i32', 'ascii', {'vector': 'i32'}, 'bool']}
        run = self.observe(source, schema, '0007')
        self.assertEqual((run.returncode, run.stderr), (0, b''))
        expected = b'{"schema":{"tuple":["i32","ascii",{"vector":"i32"},"bool"]},"value":[7,"\\\"\\\\$",[7,3],true]}\n'
        self.assertEqual(run.stdout, expected)

    def test_type_check_distinguishes_bool_int_tuple_and_list(self):
        for result, schema in [('True', 'i32'), ('1', 'bool'), (repr('\0'), 'ascii'),
                               ('[1]', {'tuple': ['i32']}),
                               ('(1,)', {'vector': 'i32'}),
                               ('[[1], ["wrong"]]', {'vector': {'vector': 'i32'}}), ('[1] * 65', {'vector': 'i32'})]:
            with self.subTest(result=result, schema=schema):
                run = self.observe('def entry():\n    return ' + result + '\n', schema)
                self.assertNotEqual(run.returncode, 0)
                self.assertEqual(run.stdout, b'')

    def test_empty_vector_has_declared_type_not_guessed_from_samples(self):
        schema = {'vector': {'tuple': ['i32', 'ascii']}}
        run = self.observe('def entry():\n    return []\n', schema)
        self.assertEqual((run.returncode, run.stderr), (0, b''))
        self.assertEqual(json.loads(run.stdout), {'schema': schema, 'value': []})

    def test_invalid_integer_transport_does_not_invoke_function(self):
        for arg in ('', '10000', '+1', '1_0', '１', 'a', ' 1'):
            with self.subTest(arg=arg):
                run = self.observe('def entry(n):\n    return n\n', 'i32', arg)
                self.assertNotEqual(run.returncode, 0)
                self.assertEqual(run.stdout, b'')
