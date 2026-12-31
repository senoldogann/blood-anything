"""Actual authored TypeScript function observations and composed CLI boundaries."""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from blood_anything import cli

PROFILE = 'typescript/bounded-data-function/v1'
ROOT = Path(__file__).resolve().parents[1]
VECTOR = b"""export function weighted(xs: readonly number[]): number {
  let total = 0;
  for (let i = 0; i < xs.length; i++) {
    total = total * 2 + xs[i];
  }
  return total;
}
"""
SCALAR = b"""function step(x: number): number { return x + 1; }
export function product(a: number, b: number): number {
  const x = step(a);
  return x * b;
}
"""


def row(case_id, argv, value):
    return {'id': case_id, 'argv': argv, 'expected': {
        'stdout': json.dumps({'schema': 'i32', 'value': value}, separators=(',', ':')) + '\n',
        'stderr': '', 'exit_code': 0,
    }}


def node_available():
    node = shutil.which('node')
    if not node:
        return False
    version = subprocess.run([node, '--version'], capture_output=True, check=False)
    return (version.returncode == 0 and version.stdout.startswith(b'v24.')
            and (ROOT / 'node_modules/typescript/package.json').is_file())


class TsDataOrchestrationTests(unittest.TestCase):
    def setUp(self):
        if not node_available():
            self.skipTest('trusted local Node 24 and TypeScript dependency unavailable')
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'fixture.ts'
        self.source.write_bytes(VECTOR)
        self.manifest = self.root / 'cases.json'
        self.out = self.root / 'out'
        self.write_rows(row('empty', [], 0), row('leading', ['0001', '2'], 4), row('order', ['2','1'], 5))

    def write_rows(self, *rows):
        self.manifest.write_text(json.dumps({'schema_version': 1, 'cases': list(rows)}))

    def run_cli(self, *, scalar=False, domain_limit=4, max_value=7, extra=()):
        selector = 'product' if scalar else 'weighted'
        flag = '--arg-count' if scalar else '--max-vector-length'
        command = [sys.executable, '-m', 'blood_anything', 'migrate', str(self.source),
                   '--out', str(self.out), '--blood', str(self.root / 'no-blood'),
                   '--profile', PROFILE, '--function', selector, flag, str(domain_limit),
                   '--max-arg-value', str(max_value), '--cases', str(self.manifest), *extra]
        return subprocess.run(command, cwd=ROOT, capture_output=True, timeout=30, check=False)

    def receipt(self):
        return json.loads((self.out / 'receipt.json').read_text())

    def test_exact_esm_vector_observations_before_missing_compiler(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 3, (result.stdout, result.stderr))
        rec = self.receipt()
        self.assertEqual(rec['status'], 'not_run')
        self.assertEqual(rec['observation'], 'typescript-typed-function-result/v1')
        self.assertEqual(rec['source_sha256'], hashlib.sha256(VECTOR).hexdigest())
        self.assertEqual(rec['source_adapter_version'], '6.0.3')
        self.assertEqual(rec['static_bounds']['max_vector_length'], 4)
        self.assertEqual(rec['result_schema'], 'i32')
        self.assertEqual(rec['case_count'], 3)
        self.assertTrue(rec['source_executed'])
        self.assertTrue(all(c['source_executed'] and not c['mismatches'] for c in rec['cases']))
        self.assertFalse(rec['target_compiled'])
        self.assertFalse(rec['native_executed'])
        self.assertFalse((self.out / cli.BINARY).exists())
        self.assertTrue((self.out / 'main.blood').is_file())

    def test_exact_esm_scalar_helper_and_mutated_gold(self):
        self.source.write_bytes(SCALAR)
        self.write_rows(row('right', ['2', '3'], 9), row('wrong', ['4', '2'], 9))
        result = self.run_cli(scalar=True, domain_limit=2)
        self.assertEqual(result.returncode, 1, (result.stdout, result.stderr))
        rec = self.receipt()
        self.assertTrue(rec['source_executed'])
        self.assertEqual(rec['mismatches'], ['wrong.source.stdout'])
        self.assertFalse(rec['target_compiled'])

    def test_late_invalid_vector_transport_precedes_observation_and_emission(self):
        self.write_rows(row('empty', [], 0), row('late', ['8'], 8))
        result = self.run_cli()
        self.assertEqual(result.returncode, 2, (result.stdout, result.stderr))
        rec = self.receipt()
        self.assertFalse(rec['source_executed'])
        self.assertEqual(rec['cases'], [])
        self.assertFalse((self.out / 'main.blood').exists())

    def test_conflicting_domain_flags_and_other_profile_cannot_ignore_vector_option(self):
        result = self.run_cli(extra=('--arg-count','1'))
        self.assertEqual(result.returncode, 2, (result.stdout, result.stderr))
        self.assertFalse(self.receipt()['source_executed'])
        legacy = self.root / 'scalar.py'
        legacy.write_text('print(1)\n')
        out = self.root / 'legacy'
        code = cli.migrate(legacy, out, None, max_vector_length=1)
        self.assertEqual(code, 2)
        self.assertFalse(json.loads((out / 'receipt.json').read_text())['source_executed'])

    def test_unadmitted_module_and_negative_zero_never_execute(self):
        for i, data in enumerate((b"console.log('unexpected');\n" + VECTOR,
                                  b'export function weighted(xs: readonly number[]): number { return -0; }\n')):
            with self.subTest(i=i):
                self.source.write_bytes(data)
                self.out = self.root / ('out' + str(i))
                result = self.run_cli()
                self.assertEqual(result.returncode, 2, (result.stdout, result.stderr))
                self.assertFalse(self.receipt()['source_executed'])
                self.assertFalse((self.out / 'main.blood').exists())

    def test_exact_private_snapshot_and_harness_postcheck(self):
        from blood_anything.ts_function_observation import TsFunctionSource, observe_ts_function
        from blood_anything.process_environment import runtime_environment
        node = str(Path(shutil.which('node')).resolve())
        plan = TsFunctionSource(node, 'weighted', None, 7, 4, 80, runtime_environment())
        directory = self.root / 'private'
        directory.mkdir()
        def run_and_tamper(argv, cwd, **kwargs):
            self.assertEqual((cwd / 'fixture.ts').read_bytes(), VECTOR)
            self.assertEqual(kwargs['environment'], runtime_environment())
            observed = cli._run(argv, cwd, **kwargs)
            self.assertEqual(observed.exit_code, 0)
            self.assertEqual(observed.stdout, b'{"schema":"i32","value":4}\n')
            (cwd / 'fixture.ts').write_bytes(VECTOR + b'\n')
            return observed
        self.assertIsNone(observe_ts_function(VECTOR, directory, plan, ('0001','2'), run_and_tamper))

    def test_trusted_encoder_rejects_negative_zero_and_noninteger_runtime_shapes(self):
        from blood_anything.ts_function_observation import _RESULT_ENCODER
        node = str(Path(shutil.which('node')).resolve())
        # Exercise only our trusted encoder, never execute inadmissible source.
        checks = b'''
const refused = [-0, -1, 2147483648, NaN, Infinity, 1.5, true, "1"];
for (const value of refused) {
  let rejected = false;
  try { encodeResult(value, 4096); } catch { rejected = true; }
  if (!rejected) throw new Error("incorrectly accepted invalid result");
}
let overflow = false;
try { encodeResult(7, 1); } catch { overflow = true; }
if (!overflow) throw new Error("wire cap not enforced");
process.stdout.write(encodeResult(0, 4096));
'''
        observed = cli._run([node, '--input-type=module', '-'], self.root,
                            _RESULT_ENCODER + checks, environment=cli.node_environment())
        self.assertEqual((observed.stdout, observed.stderr, observed.exit_code),
                         (b'{"schema":"i32","value":0}\n', b'', 0))

    def test_thenable_export_is_rejected_before_observation(self):
        self.source.write_bytes(b'export function then(x: number): number { return x + 1; }\n')
        self.write_rows(row('zero', ['0'], 1))
        with patch.object(cli, '_run', side_effect=AssertionError('unexpected process')):
            code = cli.migrate(self.source, self.out, None, profile=PROFILE, arg_count=1,
                               max_arg_value=7, function='then', cases_path=self.manifest)
        self.assertEqual(code, 2)
        self.assertFalse(self.receipt()['source_executed'])
