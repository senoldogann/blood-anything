"""Static project planner tests. Only the pinned inventory helper parses source."""
from hashlib import sha256
import json
import unittest

from blood_anything.project_inventory import inventory_snapshot
from blood_anything.python_project.plan import build_plan, canonical_bytes, PlanError, ScopeRequest

REV='1'*40
PROOF=b'authored static origin evidence; no runtime claim'
H=sha256(PROOF).hexdigest()
def sha(data): return sha256(data).hexdigest()

def inventory(files,roots):
    capture=tuple(sorted(files.items()))
    pins=tuple((p,sha(b),len(b)) for p,b in capture)
    report=inventory_snapshot(capture,pins,roots,revision=REV)
    return canonical_bytes(report), files

def graph_for(raw, files, roots, *, unresolved=False, calls=None):
    data=json.loads(raw)
    nodes=[]
    for f in data['files']:
        if f['module']:
            nodes.append({'id':'module:'+f['module'],'role':'initializer','path':f['path'],
                          'span':[0,f['bytes'],f['sha256']],'proof':H})
    for d in data['declarations']:
        if calls is not None and d['module']+'.'+d['name'] not in calls: continue
        s=d['span']
        nodes.append({'id':'decl:'+d['module']+':'+d['name'],'role':'declaration','path':d['path'],
                      'span':[s['byte_start'],s['byte_end'],s['sha256']],'proof':H})
    edges=[]
    for node in nodes:
        if node['role']=='declaration':
            d=node['id'].split(':')[1]
            edges.append({'from':node['id'],'to':'module:'+d,'kind':'initialize'})
    qids={d['module']+'.'+d['name']:'decl:'+d['module']+':'+d['name'] for d in data['declarations']
          if calls is None or d['module']+'.'+d['name'] in calls}
    callmap={q:[] for q in qids} if calls is None else calls
    flow={'schema':'python-static-body-plan/v1','executable':False,
          'roots':[r.replace(':','.',1) for r in roots],
          'reachable':sorted(qids),'edges':callmap,'blockers':[],
          'files':[{'module':f['module'],'sha256':f['sha256'],'bytes':f['bytes']}
                   for f in data['files'] if f['module']],
          'body_modules':[f['module'] for f in data['files'] if f['module']]}
    for q,targets in callmap.items():
        edges.extend({'from':qids[q],'to':qids[t],'kind':'call'} for t in targets)
    flow_raw=canonical_bytes(flow); flow_sha=sha(flow_raw)
    for n in nodes:
        if n['role']=='declaration':n['proof']=flow_sha
    if unresolved:
        edges.append({'from':'decl:demo:run','to':None,'kind':'call','reason':'dynamic call'})
    graph={'format':'reviewed-project-graph-v1','inventory_sha256':sha(raw),
           'roots':list(roots),'nodes':nodes,'edges':edges,'proof_artifacts':[H,flow_sha],
           'body_flow_proof':flow_sha,'declared_entrypoints':None,
           'dispositions':{p:'runtime' for p in files},'reviewed_inventory_rows':[]}
    return canonical_bytes(graph),{H:PROOF,flow_sha:flow_raw}

class PlanTests(unittest.TestCase):
    def make(self, files=None, roots=('demo:run',), unresolved=False, calls=None):
        if files is None: files={'demo.py':b'def run():\n    return 3\n'}
        raw,sources=inventory(files,roots)
        graph,proofs=graph_for(raw,sources,roots,unresolved=unresolved,calls=calls)
        return raw,sources,graph,proofs

    def plan(self, raw, sources, graph, proofs, request=None):
        request=request or ScopeRequest('selected',('demo:run',),'source-root')
        return build_plan(raw, sources, request, graph,
                          expected_inventory_sha256=sha(raw), expected_graph_sha256=sha(graph),
                          reviewed_proof_artifacts=proofs,expected_proof_sha256=tuple(sorted(proofs)))

    def test_selected_never_means_complete_project(self):
        raw,src,g,proofs=self.make()
        p=self.plan(raw,src,g,proofs)
        self.assertEqual(p.status,'static_candidate')
        self.assertFalse(p.runtime_verified)
        self.assertFalse(p.whole_project_complete)
        self.assertIsNone(p.coverage.project_entrypoints_total)
        self.assertIsNone(p.coverage.selected_closure_total)
        self.assertFalse(p.body_graph_completeness_independently_proved)
        self.assertEqual(p.coverage.selected_entrypoints_total,1)
        self.assertEqual(p.coverage.selected_entrypoints_structurally_found,1)
        self.assertEqual(p.coverage.snapshot_files_total,1)
        self.assertTrue(p.required_nodes)
        self.assertEqual(p.to_bytes(), self.plan(raw,dict(reversed(tuple(src.items()))),g,proofs).to_bytes())

    def test_whole_unknown_and_unresolved_remain_blocked(self):
        raw,src,g,proofs=self.make(unresolved=True)
        p=self.plan(raw,src,g,proofs)
        self.assertEqual(p.status,'blocked')
        self.assertIn('unresolved-edge',{b.code for b in p.blockers})
        q=self.plan(raw,src,g,proofs,ScopeRequest('whole',('demo:run',),'complete-project'))
        self.assertEqual(q.status,'blocked')
        self.assertIn('unknown-project-entrypoints',{b.code for b in q.blockers})
        self.assertIn('inventory-reachability-incomplete',{b.code for b in q.blockers})

    def test_missing_initializer_and_unknown_source_asset_block(self):
        raw,src,g,proofs=self.make({'demo.py':b'def run(): return 1\n','data.bin':b'raw'})
        v=json.loads(g); v['nodes']=[x for x in v['nodes'] if x['role']!='initializer']
        v['edges']=[]
        v['dispositions'].pop('data.bin')
        p=self.plan(raw,src,canonical_bytes(v),proofs)
        self.assertEqual(p.status,'blocked')
        self.assertTrue({'missing-initializer','unknown-resource'}<={b.code for b in p.blockers})

    def test_bad_digest_origin_and_forged_edge_are_refused(self):
        raw,src,g,proofs=self.make()
        with self.assertRaises(PlanError): build_plan(raw,src,ScopeRequest('selected',('demo:run',),'source-root'),g,expected_inventory_sha256='0'*64,expected_graph_sha256=sha(g),reviewed_proof_artifacts=proofs,expected_proof_sha256=tuple(sorted(proofs)))
        altered=dict(src);altered['demo.py']+=b'\n'
        with self.assertRaises(PlanError): self.plan(raw,altered,g,proofs)
        v=json.loads(g);v['nodes'][0]['span'][2]='0'*64
        with self.assertRaises(PlanError): self.plan(raw,src,canonical_bytes(v),proofs)
        v=json.loads(g);v['edges'].append({'from':'not-real','to':None,'kind':'call','reason':'unknown'})
        with self.assertRaises(PlanError): self.plan(raw,src,canonical_bytes(v),proofs)

    def test_external_import_needs_exact_interface_edge_not_waiver(self):
        raw,src,g,proofs=self.make({'demo.py':b'import math\ndef run(): return 1\n'})
        v=json.loads(g)
        from blood_anything.python_project.plan import row_digest
        inv=json.loads(raw)
        b=next(i for i in inv['blockers'] if i['code']=='external_dependency')
        v['reviewed_inventory_rows']=[{'row_sha256':row_digest(b),'proof':H}]
        with self.assertRaises(PlanError): self.plan(raw,src,canonical_bytes(v),proofs)

    def test_deferred_import_cannot_be_omitted_from_selected_graph(self):
        raw,src,g,proofs=self.make({'pkg/__init__.py':b'', 'pkg/entry.py':b'def run():\n    import pkg.other\n    return 0\n','pkg/other.py':b''},roots=('pkg.entry:run',))
        v=json.loads(g); v['nodes']=[x for x in v['nodes'] if x['id']!='module:pkg.other']
        p=self.plan(raw,src,canonical_bytes(v),proofs,ScopeRequest('selected',('pkg.entry:run',),'source-root'))
        self.assertIn('unresolved-deferred-import',{x.code for x in p.blockers})
        self.assertIsNone(p.coverage.selected_closure_total)

    def test_local_class_initializer_import_cannot_be_omitted(self):
        raw,src,g,proofs=self.make({'demo.py':b'def run():\n    class C:\n        import other\n    return 1\n',
                                   'other.py':b'__import__("unknown")\n'},calls={'demo.run':[]})
        inv=json.loads(raw);v=json.loads(g)
        from blood_anything.python_project.plan import row_digest
        entry=next(x for x in inv['imports'] if x['requested']=='other')
        self.assertEqual((entry['owner'],entry['phase'],entry['targets']),('run.C','deferred',['other']))
        notice=next(x for x in inv['blockers'] if x['code']=='class_initializer')
        v['reviewed_inventory_rows']=[{'row_sha256':row_digest(notice),'proof':H}]
        v['nodes']=[x for x in v['nodes'] if x['id']!='module:other']
        p=self.plan(raw,src,canonical_bytes(v),proofs)
        self.assertEqual(p.status,'blocked')
        self.assertIn(('unresolved-deferred-import','decl:demo:run:other'),{(b.code,b.subject) for b in p.blockers})

    def test_local_class_initializer_import_carries_target_blockers(self):
        raw,src,g,proofs=self.make({'demo.py':b'def run():\n    class C:\n        import other\n    return 1\n',
                                   'other.py':b'__import__("unknown")\n'},calls={'demo.run':[]})
        inv=json.loads(raw);v=json.loads(g)
        from blood_anything.python_project.plan import row_digest
        notice=next(x for x in inv['blockers'] if x['code']=='class_initializer')
        v['reviewed_inventory_rows']=[{'row_sha256':row_digest(notice),'proof':H}]
        p=self.plan(raw,src,canonical_bytes(v),proofs)
        self.assertEqual(p.status,'blocked')
        self.assertIn('module:other',p.required_nodes)
        self.assertIn(('inventory:dynamic_import','other.py'),{(b.code,b.subject) for b in p.blockers})
        self.assertEqual(p.coverage.outside_scope_inventory_unique_blockers,0)

    def test_nested_class_initializer_import_stops_at_function_boundary(self):
        raw,src,g,proofs=self.make({'demo.py':b'def helper():\n    class C:\n        class D:\n            import other\n        def method(self):\n            import unused_method\n    def inner():\n        class Hidden:\n            import unused_inner\n    return 1\ndef run(): return helper()\n',
                                   'other.py':b'', 'unused_method.py':b'', 'unused_inner.py':b''},
                                  calls={'demo.run':['demo.helper'],'demo.helper':[]})
        inv=json.loads(raw);v=json.loads(g)
        from blood_anything.python_project.plan import row_digest
        v['reviewed_inventory_rows']=[{'row_sha256':row_digest(x),'proof':H}
                                     for x in inv['blockers'] if x['code']=='class_initializer']
        p=self.plan(raw,src,canonical_bytes(v),proofs)
        self.assertEqual(p.status,'static_candidate')
        self.assertIn('module:other',p.required_nodes)
        self.assertNotIn('module:unused_method',p.required_nodes)
        self.assertNotIn('module:unused_inner',p.required_nodes)

    def test_local_class_external_import_requires_enclosing_interface_edge(self):
        raw,src,g,proofs=self.make({'demo.py':b'def run():\n    class C:\n        import math\n    return 1\n'},calls={'demo.run':[]})
        inv=json.loads(raw);v=json.loads(g)
        from blood_anything.python_project.plan import row_digest
        v['reviewed_inventory_rows']=[{'row_sha256':row_digest(x),'proof':H}
                                     for x in inv['blockers'] if x['code'] in ('class_initializer','external_dependency')]
        entry=next(x for x in inv['imports'] if x['requested']=='math');s=entry['span']
        did='interface:demo:math:'+s['sha256']
        v['nodes'].append({'id':did,'role':'interface','path':entry['path'],
                           'span':[s['byte_start'],s['byte_end'],s['sha256']],'proof':H})
        v['edges'].append({'from':'decl:demo:run','to':did,'kind':'interface'})
        p=self.plan(raw,src,canonical_bytes(v),proofs)
        self.assertEqual(p.status,'static_candidate')
        self.assertIn(did,p.required_nodes)
        v['edges'].pop()
        with self.assertRaisesRegex(PlanError,'external dependency review lacks bound interface edge'):
            self.plan(raw,src,canonical_bytes(v),proofs)

    def test_ambiguous_deferred_import_owner_is_refused(self):
        raw,src,g,proofs=self.make({'demo.py':b'def run():\n    class C:\n        import other\n    def C(): pass\n    return 1\n',
                                   'other.py':b''},calls={'demo.run':[]})
        inv=json.loads(raw);v=json.loads(g)
        from blood_anything.python_project.plan import row_digest
        v['reviewed_inventory_rows']=[{'row_sha256':row_digest(x),'proof':H}
                                     for x in inv['blockers'] if x['code']=='class_initializer']
        with self.assertRaisesRegex(PlanError,'deferred import owner missing or ambiguous'):
            self.plan(raw,src,canonical_bytes(v),proofs)

    def test_expanded_deferred_import_owner_index_is_bounded(self):
        files={'dep'+str(i)+'.py':b'' for i in range(6)}
        files['demo.py']=(b'def run():\n    class C:\n'+
                          b''.join(('        import dep'+str(i)+'\n').encode() for i in range(6))+
                          b'    return 1\n')
        raw,src,g,proofs=self.make(files,calls={'demo.run':['demo.run.C'],'demo.run.C':[]})
        from blood_anything.python_project.plan import row_digest
        v=json.loads(g)
        v['reviewed_inventory_rows']=[{'row_sha256':row_digest(x),'proof':H}
                                     for x in json.loads(raw)['blockers'] if x['code']=='class_initializer']
        from unittest.mock import patch
        # Six imports, two reviewed owners each; all original graph/report
        # sections are smaller than the ten-row limit.
        with patch('blood_anything.python_project.plan.MAX_ROWS',10):
            with self.assertRaisesRegex(PlanError,'deferred import owner index cap exceeded'):
                self.plan(raw,src,canonical_bytes(v),proofs)

    def test_omitted_reviewed_helper_edge_and_recursive_closure(self):
        raw,src,g,proofs=self.make({'demo.py':b'def helper(): return 1\ndef run(): return helper()\n'},
                                   calls={'demo.helper':[],'demo.run':['demo.helper']})
        v=json.loads(g);v['edges']=[e for e in v['edges'] if e['kind']!='call']
        with self.assertRaises(PlanError): self.plan(raw,src,canonical_bytes(v),proofs)
        raw,src,g,proofs=self.make({'demo.py':b'def run(): return run()\n'},calls={'demo.run':['demo.run']})
        p=self.plan(raw,src,g,proofs)
        self.assertIn('recursive-call-closure',{b.code for b in p.blockers})
        self.assertIsNone(p.coverage.selected_closure_total)

    def test_disconnected_declared_flow_reachability_does_not_count_as_closed(self):
        raw,src,g,proofs=self.make({'demo.py':b'def helper(): return 2\ndef run(): return 1\n'},
                                   calls={'demo.helper':[],'demo.run':[]})
        with self.assertRaisesRegex(PlanError,'flow reachable set differs from root closure'):
            self.plan(raw,src,g,proofs)

    def test_reached_function_owner_must_have_pinned_flow_file(self):
        raw,src,g,proofs=self.make({'demo.py':b'from other import helper\ndef run(): return helper()\n',
                                   'other.py':b'def helper(): return 2\n'},
                                   calls={'demo.run':['other.helper'],'other.helper':[]})
        reviewed=json.loads(g)
        old=reviewed['body_flow_proof']
        flow=json.loads(proofs[old])
        flow['body_modules'].remove('other')
        flow['files']=[f for f in flow['files'] if f['module']!='other']
        changed=canonical_bytes(flow);new=sha(changed)
        reviewed['body_flow_proof']=new
        reviewed['proof_artifacts']=[new if x==old else x for x in reviewed['proof_artifacts']]
        for node in reviewed['nodes']:
            if node['proof']==old:node['proof']=new
        pins={x:b for x,b in proofs.items() if x!=old};pins[new]=changed
        with self.assertRaisesRegex(PlanError,'flow function owner missing pinned file'):
            self.plan(raw,src,canonical_bytes(reviewed),pins)

    def test_empty_nominal_span_and_missing_proof_bytes(self):
        raw,src,g,proofs=self.make()
        v=json.loads(g)
        v['nodes'].append({'id':'type:demo:Ghost','role':'type','path':'demo.py','span':[0,0,sha(b'')],'proof':H})
        v['scope_nodes']=['type:demo:Ghost']
        with self.assertRaises(PlanError): self.plan(raw,src,canonical_bytes(v),proofs)
        v['nodes'][-1]['span']=[0,len(src['demo.py']),sha(src['demo.py'])]
        with self.assertRaises(PlanError): self.plan(raw,src,canonical_bytes(v),proofs)
        with self.assertRaises(PlanError): self.plan(raw,src,g,{**proofs,H:b'fake proof bytes'})

    def test_missing_import_member_cannot_be_waived(self):
        raw,src,g,proofs=self.make({'demo.py':b'from other import missing\ndef run(): return 1\n',
                                   'other.py':b'def present(): return 2\n'},calls={'demo.run':[]})
        v=json.loads(g)
        from blood_anything.python_project.plan import row_digest
        b=next(i for i in json.loads(raw)['blockers'] if i['code']=='unverified_import_member')
        v['reviewed_inventory_rows']=[{'row_sha256':row_digest(b),'proof':H}]
        with self.assertRaisesRegex(PlanError,'unknown or ambiguous imported member'): self.plan(raw,src,canonical_bytes(v),proofs)

    def test_graph_without_independent_body_evidence_is_blocked(self):
        raw,src,g,proofs=self.make()
        v=json.loads(g);del v['body_flow_proof']
        p=self.plan(raw,src,canonical_bytes(v),proofs)
        self.assertIn('body-closure-unproved',{b.code for b in p.blockers})
        self.assertIsNone(p.coverage.selected_closure_total)

    def test_distinct_span_hash_budget(self):
        raw,src,g,proofs=self.make()
        from unittest.mock import patch
        with patch('blood_anything.python_project.plan.MAX_SPAN_BYTES',1):
            with self.assertRaises(PlanError): self.plan(raw,src,g,proofs)

    def test_inventory_blockers_cannot_disappear(self):
        raw,src,g,proofs=self.make({'demo.py':b'import importlib\ndef run():\n    return importlib.import_module("evil")\n'})
        p=self.plan(raw,src,g,proofs)
        self.assertEqual(p.status,'blocked')
        self.assertIn('inventory:dynamic_import',{b.code for b in p.blockers})
        self.assertEqual(p.coverage.snapshot_files_total,1)

if __name__=='__main__': unittest.main()
