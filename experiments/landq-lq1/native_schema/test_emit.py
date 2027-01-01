"""Static rendering contracts; these tests do not invoke a Blood compiler."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import unittest

from emit import render, LayoutError

ROOT = Path(__file__).resolve().parents[1]
LAYOUT = json.loads((ROOT/'schema'/'layout.json').read_bytes())
MODELS = ['landq.core.settle.Action','landq.core.bisect.HalvesOutcome','landq.core.model.WindowPolicy',
          'landq.core.model.SettlePolicy','landq.core.settle.BatchResult','landq.core.settle.QueueFacts']


class NativeSchemaTests(unittest.TestCase):
    def test_real_graph_fields_and_variants(self):
        code, abi = render(LAYOUT, MODELS)
        self.assertEqual((code,abi), render(LAYOUT, list(reversed(MODELS))))
        self.assertFalse(abi['compiled']); self.assertFalse(abi['runtime_verified'])
        self.assertEqual(abi['blood_commit'],'c3b7430d145ebedb7248e0b92a86780d14c8c211')
        self.assertEqual(abi['layout_sha256'],sha256((ROOT/'schema/layout.json').read_bytes()).hexdigest())
        self.assertEqual(abi['blood_sha256'],sha256(code.encode()).hexdigest())
        names=abi['symbols']
        change=names['landq.core.model.Change']
        self.assertEqual([x['source'] for x in change['fields']], ['number','head','branch','base','fork','first','files'])
        self.assertEqual([x['type'] for x in change['fields']], ['i64','str','str','str','bool','bool','std.Set<str>'])
        facts=names['landq.core.settle.QueueFacts']
        self.assertEqual(facts['fields'][2]['type'],'std.Map<str, std.Set<i64>>')
        action=names['landq.core.settle.Action']
        self.assertEqual([x['source'].split('.')[-1] for x in action['variants']],
                         ['Land','Retry','HaltForInfra','WaitForMain','DropPreRed','SuspectMain','CheckMain','Pause','Reject','Split'])
        self.assertEqual(action['variants'][0]['payload_field'],'data')
        self.assertIsNone(action['variants'][1]['payload_field'])
        self.assertEqual(len(names['landq.core.bisect.HalvesOutcome']['variants']),2)
        self.assertEqual([v['wire_literal']['value'] for v in names['landq.core.model.MainHealth']['variants']],
                         ['green','red','unknown'])
        for info in names.values():
            self.assertIn(info['target'],code)
        self.assertNotIn('pub fn',code); self.assertNotIn('@derive(Copy)',code)
        self.assertTrue(any(x['kind']=='constructor-precondition' for x in abi['obligations']))
        self.assertNotIn('landq.core.model.Lane',names)
        self.assertNotIn('landq.core.model.BlamePattern',names)

    def test_flag_noninjective_variant_source_and_name_injection(self):
        bads=[]
        layout=deepcopy(LAYOUT)
        n='landq.core.settle.Action'
        layout['definitions'][n]['target']['items'].append(layout['definitions'][n]['target']['items'][0])
        bads.append((layout,[n]))
        layout=deepcopy(LAYOUT)
        layout['definitions']['landq.core.model.Change']['fields'][0]['name']='value }\n pub fn bad() {'
        bads.append((layout,MODELS))
        layout=deepcopy(LAYOUT)
        layout['definitions']['landq.core.model.Change']['fields'][0]['name']='head'
        bads.append((layout,MODELS))
        layout=deepcopy(LAYOUT)
        layout['definitions']['landq.core.model.Change']['fields'][0]['type']={'kind':'ref','name':'landq.core.model.Change'}
        bads.append((layout,MODELS))
        layout=deepcopy(LAYOUT)
        layout['definitions']['landq.core.model.Change']['fields'][0]['default']={'kind':'int','value':2}
        bads.append((layout,MODELS))
        for layout,roots in bads:
            with self.subTest():
                with self.assertRaises(LayoutError): render(layout,roots)
        for names in [[],['unknown.Ref'],MODELS+MODELS]:
            with self.assertRaises(LayoutError): render(LAYOUT,names)

    def test_bind_source_module_declaration_and_reviewed_digest(self):
        from emit import render_reviewed
        q='landq.core.model.Change'
        gold=sha256((ROOT/'schema/layout.json').read_bytes()).hexdigest()
        self.assertEqual(render_reviewed(LAYOUT, MODELS, expected_layout_sha256=gold), render(LAYOUT,MODELS))
        wrong=deepcopy(LAYOUT)
        wrong['definitions'][q]['path']='src/landq/core/settle.py'
        with self.assertRaises(LayoutError): render(wrong,MODELS)
        wrong=deepcopy(LAYOUT)
        wrong['definitions'][q]['span']=wrong['definitions']['landq.core.model.WindowPolicy']['span']
        with self.assertRaises(LayoutError): render(wrong,MODELS)
        wrong=deepcopy(LAYOUT)
        wrong['definitions'][q]['fields'][0]['type']={'kind':'str'}
        with self.assertRaises(LayoutError): render_reviewed(wrong,MODELS,expected_layout_sha256=gold)

    def test_limited_type_mapping_and_generic_names(self):
        layout=deepcopy(LAYOUT)
        sample='app.Widget'
        d = deepcopy(layout['definitions']['landq.core.model.Change'])
        d['name']=sample
        d['path']='src/app.py'
        layout['modules'].append({'path':'src/app.py','name':'app','statements':[{'status':'layout','names':['Widget'],'span':d['span']}]})
        d['fields']=d['fields'][:1]
        f=d['fields'][0]
        f['type']={'kind':'union','items':[{'kind':'str'},{'kind':'none'}]}
        layout['definitions'][sample]=d
        _,abi=render(layout,[sample])
        self.assertEqual(abi['symbols'][sample]['fields'][0]['type'],'std.Option<str>')
        f['type']={'kind':'tuple-fixed','items':[{'kind':'str'},{'kind':'int'}]}
        _,abi=render(layout,[sample])
        self.assertEqual(abi['symbols'][sample]['fields'][0]['type'],'(str, i64)')
        for t in [{'kind':'float'}, {'kind':'none'}, {'kind':'frozenset','item':{'kind':'tuple','item':{'kind':'int'}}},
                  {'kind':'mapping','key':{'kind':'ref','name':sample},'value':{'kind':'str'}},
                  {'kind':'unknown'}, {'kind':'union','items':[{'kind':'bool'},{'kind':'int'}]}]:
            f['type']=t
            with self.subTest(t=t):
                with self.assertRaises(LayoutError): render(layout,[sample])

if __name__=='__main__':
    unittest.main()
