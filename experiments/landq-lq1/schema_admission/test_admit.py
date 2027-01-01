"""Static schema scope and source identity gate; no captured code execution."""
from copy import deepcopy
from pathlib import Path
import unittest

from admission import admit, validate_eager, CaptureError, expected_inputs

ROOT=Path(__file__).resolve().parents[1]
def fixture():
    return expected_inputs(ROOT)

class GateTests(unittest.TestCase):
    def test_exact_join_and_unproved_scope(self):
        manifest,artifacts,sources,pins,exceptions=fixture()
        r=admit(manifest,artifacts,sources,pins,exceptions)
        self.assertEqual(len(r['types']),20)
        self.assertEqual(len(r['header_exceptions']),2)
        self.assertEqual(len(r['constructor_guards']),2)
        self.assertFalse(r['runtime_verified'])
        self.assertFalse(r['source_initializer_executed'])
        self.assertTrue(r['static_candidate'])
        self.assertEqual(len(r['selected_functions']),8)
    def test_mutation_refusal(self):
        m,a,s,p,x=fixture()
        with self.assertRaises(CaptureError): admit(m,a,s,p,{})
        altered=deepcopy(s); path='src/landq/core/model.py'; altered[path]+=b'\n'
        with self.assertRaises(CaptureError): admit(m,a,altered,p,x)
        changed=deepcopy(a); changed['wire']=changed['wire']+b'\n'
        with self.assertRaises(CaptureError): admit(m,changed,s,p,x)
    def test_unapproved_or_unsafe_eager_diagnostics(self):
        m,a,s,p,x=fixture()
        for code in ('unsafe-initializer','unknown-future-blocker'):
            bad=deepcopy(m)
            z=deepcopy(bad["diagnostics"][-1]);z['code']=code;bad['diagnostics'].append(z)
            with self.assertRaises(CaptureError): validate_eager(bad,s,x)
        bad=deepcopy(m);bad['modules'][-1]['eager_initialization_quarantined']=True
        with self.assertRaises(CaptureError): validate_eager(bad,s,x)
        bad=deepcopy(m);bad['diagnostics'][-1]['code']='unsupported'
        with self.assertRaises(CaptureError): validate_eager(bad,s,x)

if __name__=='__main__': unittest.main()
