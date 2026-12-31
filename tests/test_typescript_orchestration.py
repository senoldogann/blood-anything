"""Frontend protocol errors and unavailable tools cannot become native passes."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from blood_anything import cli
from blood_anything.evidence import Observation


PROFILE = 'typescript/closed-i32-log/v1'


class TypeScriptOrchestrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'fixture.ts'
        self.source.write_text('console.log(8 * 2);\n')
        self.output = self.root / 'out'

    def migrate(self):
        return cli.migrate(self.source, self.output, str(self.root / 'missing-blood'), profile=PROFILE)

    def receipt(self):
        return json.loads((self.output / 'receipt.json').read_text())

    def test_missing_node_is_visible_and_source_never_runs(self):
        with patch.object(cli.shutil, 'which', return_value=None), patch.object(cli, '_run',
                side_effect=AssertionError('unexpected execution')):
            self.assertEqual(self.migrate(), 3)
        self.assertEqual(self.receipt()['status'], 'not_run')
        self.assertFalse(self.receipt()['source_executed'])
        self.assertFalse((self.output / 'main.blood').exists())

    def test_unsupported_node_version_never_invokes_parser(self):
        with patch.object(cli.shutil, 'which', return_value=str(self.root / 'node')), patch.object(cli, '_run',
                return_value=Observation(b'v18.1.0\n', b'', 0)) as runner:
            self.assertEqual(self.migrate(), 3)
        self.assertEqual(runner.call_count, 1)
        self.assertIn('Node', self.receipt()['reason'])
        self.assertFalse((self.output / 'main.blood').exists())

    def test_missing_parser_cannot_emit_or_run_source(self):
        response = Observation(b'{"status":"not_run","reason":"parser dependency unavailable"}\n', b'', 0)
        with patch.object(cli.shutil, 'which', return_value=str(self.root / 'node')), patch.object(cli, '_run',
                side_effect=[Observation(b'v24.24.0\n', b'', 0), response]) as runner:
            self.assertEqual(self.migrate(), 3)
        self.assertEqual(runner.call_count, 2)
        self.assertEqual(self.receipt()['status'], 'not_run')
        self.assertFalse(self.receipt()['source_executed'])
        self.assertFalse((self.output / 'main.blood').exists())

    def test_known_source_mismatch_fails_before_compiler_even_if_unavailable(self):
        admitted = Observation(b'{"status":"admitted","parser_version":"6.0.3","value":16,"expression":"8 * 2"}\n', b'', 0)
        with patch.object(cli.shutil, 'which', return_value=str(self.root / 'node')), patch.object(cli, '_run',
                side_effect=[Observation(b'v24.24.0\n', b'', 0), admitted,
                             Observation(b'17\n', b'', 0), Observation(b'', b'', None, 'missing compiler')]) as runner:
            self.assertEqual(self.migrate(), 1)
        self.assertEqual(runner.call_count, 3)
        receipt = self.receipt()
        self.assertIn('source.stdout', receipt['mismatches'])
        self.assertFalse(receipt['native_executed'])
        self.assertFalse((self.output / cli.BINARY).exists())

    def test_protocol_rejects_bad_pin_inconsistent_math_and_injection(self):
        from blood_anything.typescript_source import FrontendUnavailable, decode_parser_response
        for result in (
            {'status': 'admitted', 'parser_version': '6.0.2', 'value': 16, 'expression': '8 * 2'},
            {'status': 'admitted', 'parser_version': '6.0.3', 'value': 15, 'expression': '8 * 2'},
            {'status': 'admitted', 'parser_version': '6.0.3', 'value': 16, 'expression': '16); require("fs")'},
            {'status': 'admitted', 'parser_version': '6.0.3', 'value': True, 'expression': '1'},
            {'status': 'admitted', 'parser_version': '6.0.3', 'value': 1, 'expression': '2147483648 - 2147483647'},
        ):
            with self.subTest(result=result), self.assertRaises(FrontendUnavailable):
                decode_parser_response(Observation(json.dumps(result).encode(), b'', 0))

    def test_node_execution_environment_does_not_inherit_preloads(self):
        from blood_anything.typescript_source import node_environment
        with patch.dict('os.environ', {'NODE_OPTIONS': '--require /untrusted.js', 'NODE_PATH': '/untrusted',
                                       'NODE_V8_COVERAGE': '/private', 'SECRET': 'hidden'}):
            env = node_environment()
        self.assertFalse({'NODE_OPTIONS', 'NODE_PATH', 'NODE_V8_COVERAGE', 'SECRET'} & set(env))
