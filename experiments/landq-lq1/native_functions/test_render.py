"""Static typed-IR renderer controls; neither captured source nor Blood is run."""
import json
from copy import deepcopy
from pathlib import Path
import unittest

from render import Renderer, RenderError, render_reviewed, function_name, native_type, canonical

ROOT = Path(__file__).resolve().parents[1]
def read(path): return json.loads((ROOT/path).read_bytes())
IR=read('lower/ir.json')
ABI=read('native_schema/abi.json')
LAYOUT=read('schema/layout.json')
SOURCE={m['name']:(ROOT/'fixtures/upstream'/m['path']).read_bytes() for m in LAYOUT['modules']}
N='landq.core.bisect.halves_outcome'
W='landq.core.settle.window_after'
K='landq.core.bisect.keep_other_verdict'

def renderer(q, data=None):
    f=IR['functions'][q] if data is None else data
    return Renderer(ABI, IR['definitions'], IR['functions'], q, f, SOURCE[q.rpartition('.')[0]])

class TestRenderer(unittest.TestCase):
    def test_exact_join_and_nominal_values(self):
        target=renderer(N).render()
        self.assertIn('pub fn '+function_name(N),target)
        self.assertIn('p_first_green: bool',target)
        info=ABI['symbols']['landq.core.bisect.HalvesOutcome']
        record=ABI['symbols']['landq.core.bisect.LandHalf']
        self.assertIn('migrant.layout.'+info['target']+'.'+info['variants'][0]['target'],target)
        self.assertIn('migrant.layout.'+info['target']+'.'+info['variants'][1]['target']+'(migrant.layout.'+record['target'],target)
        self.assertIn('f_first: true',target)
        self.assertIn('f_first: false',target)
        target=renderer(K).render()
        self.assertIn('!(p_other_green)',target)
        self.assertIn('p_chained == p_asked',target)
        target=renderer(W).render()
        self.assertIn('p_window / 2',target)
        self.assertIn('p_window + (p_policy).f_grow',target)
        self.assertIn('is .V_PyLand_',target)
        self.assertIn('is .V_PyPause_',target)
        self.assertNotIn('.clone()',target)

    def test_reject_unsupported_unknown_span_bad_range_wrong_field(self):
        f=deepcopy(IR['functions'][W])
        add=f['body'][0]['cases'][0]['body'][0]['value']['values'][1]
        for op, key, value in [(add,'op','danger'),(add,'interval',[-2,2]),(add,'span',[1,0,1,1]),(add['left'],'type',{'kind':'str'}),(add['right'],'index',99)]:
            old=deepcopy(op[key]); op[key]=value
            with self.subTest(key=key):
                with self.assertRaises(RenderError): renderer(W,f).render()
            op[key]=old
        f=deepcopy(IR['functions'][N]); f['body'][0]['then'][0]['value']['assignments'][0]['index']=1
        with self.assertRaises(RenderError): renderer(N,f).render()

    def test_coerce_rejects_nonmember_and_pattern_coverage(self):
        f=deepcopy(IR['functions'][W])
        f['body'][0]['cases'][0]['tags']=['landq.core.bisect.LandHalf']
        with self.assertRaises(RenderError): renderer(W,f).render()
        f=deepcopy(IR['functions'][W]); f['body'][0]['cases'].pop()
        with self.assertRaises(RenderError): renderer(W,f).render()
        f=deepcopy(IR['functions'][N]); f['return']={'kind':'ref','name':'landq.core.settle.Action'}
        with self.assertRaises(RenderError): renderer(N,f).render()

    def test_scope_and_review_binding(self):
        from hashlib import sha256
        from render import sha
        pin=sha((ROOT/'lower/ir.json').read_bytes())
        abi_pin=sha((ROOT/'native_schema/abi.json').read_bytes())
        result=render_reviewed(IR,ABI,LAYOUT,SOURCE, expected_ir_sha256=pin,expected_abi_sha256=abi_pin)
        self.assertEqual(len(result[1]['functions']),3)
        self.assertFalse(result[1]['runtime_verified']); self.assertFalse(result[1]['compiled'])
        self.assertEqual(result[0],render_reviewed(IR,ABI,LAYOUT,dict(reversed(list(SOURCE.items()))),expected_ir_sha256=pin,expected_abi_sha256=abi_pin)[0])
        modified=deepcopy(IR); modified['functions'][N]['body'][0]['then'][0]['value']['assignments'][0]['value']['value']=False
        with self.assertRaises(RenderError): render_reviewed(modified,ABI,LAYOUT,SOURCE,expected_ir_sha256=pin,expected_abi_sha256=abi_pin)

if __name__=='__main__': unittest.main()
