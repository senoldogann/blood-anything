"""Static prerequisite gate for a reviewed, exact source slice; never executes it."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
from typing import Any

Obj=dict[str,Any]
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'schema'))
from extract import extract_schema, canonical_bytes

PINS={
    'layout':'bfa03666245d1f3b0524caf44f8958bf145de8eda572d7f179ee3bd99ecb13c2',
    'flow':'1469943ec0e84907a1b6f4086d694028f0f1c620f9ec4fc4068a6b9fa64c2b8f',
    'abi':'0c2de3ec8171027c0eb29eac7dcbb18cc2eb45db3161553f911e1789fbfbaa8b',
    'wire':'e90e04ded97a8c2f6291c6c893c08eb8ea0bc6ad21fbf0b45ffa89e2f0f490dd',
}
FILES={'layout':'schema/layout.json','flow':'flow/plan.json','abi':'native_schema/abi.json',
       'wire':'wire/admitted-receipt.json'}
# Deliberate source-reviewed header exclusions. No unknown header or alias can
# be accepted merely because its subtree emitted a diagnostic.
EXCEPTIONS={
    'landq.core.model.PolicyError':('src/landq/core/model.py',
      'be3e14ae3c2bd6b91f36133ec0d8233dd5965a665dcc348f5aca7cafd44d1c6f',
      'unsupported or unresolved name: ValueError'),
    'landq.core.model.BlamePattern':('src/landq/core/model.py',
      '5ba67b61f4e461ebefb3c004fcfaa765cf97ec9dac3c68b2d35c6577b0600f24',
      'unsupported or unresolved name: Attribute'),
}
COMMIT='50a1921b5702da0e5eadf7767ff9c0642e196942'


class CaptureError(ValueError):
    """No reviewed static admission for the proposed capture."""


def need(ok:bool,why:str)->None:
    if not ok: raise CaptureError(why)


def sha(raw:bytes)->str:
    return hashlib.sha256(raw).hexdigest()


def verify_span(raw:bytes,s:Obj)->None:
    a,b=s['start'],s['end']
    need(type(a) is int and type(b) is int and 0<=a<b<=len(raw)
         and sha(raw[a:b])==s['sha256'],'source span not bound to capture')


def validate_eager(layout:Obj,sources:dict[str,bytes],reviewed_exceptions:dict)->list[Obj]:
    """Fail closed on unknown diagnostics; approved exclusions are not data types."""
    need(layout['runtime_verified'] is False,'unexpected runtime claim')
    for m in layout['modules']:
        need(not m.get('eager_initialization_quarantined',False) and not m.get('quarantined_dependencies'),
             'initializer quarantined')
    seen={}
    for d in layout['diagnostics']:
        scope=d['scope']; code=d['code']; path=d['path']
        need(path in sources,'diagnostic source missing')
        verify_span(sources[path],d['span'])
        if code=='unsupported':
            key=(path,d['span']['sha256'],d['reason'])
            need(scope in reviewed_exceptions and reviewed_exceptions[scope]==key and scope not in seen,
                 'unreviewed unsupported source header '+scope)
            need(scope not in layout['definitions'],'source exclusion became a data definition')
            seen[scope]={'scope':scope,'path':path,'span':d['span'],'reason':d['reason']}
        else:
            need(code in {'function-deferred','constructor-body-deferred'},'unsupported eager source behavior: '+code)
    need(set(seen)==set(reviewed_exceptions),'reviewed header exception no longer matches')
    return [seen[q] for q in sorted(seen)]


def admit(layout:Obj,artifacts:dict[str,bytes],sources:dict[str,bytes],pins:dict[str,str],reviewed_exceptions:dict)->Obj:
    need(set(artifacts)==set(pins)==set(PINS),'incomplete artifact bindings')
    for name in artifacts:
        need(sha(artifacts[name])==pins[name], 'frozen '+name+' changed')
    need(canonical_bytes(layout)==artifacts['layout'],'caller schema differs from sealed artifact')
    try:
        actual=extract_schema(sources)
    except ValueError as exc:
        raise CaptureError('source extraction refused') from exc
    need(actual==layout,'re-extracted schema differs from independently reviewed source')
    exceptions=validate_eager(layout,sources,reviewed_exceptions)
    flow=json.loads(artifacts['flow'])
    abi=json.loads(artifacts['abi'])
    wire=json.loads(artifacts['wire'])
    report=flow['report']
    need(flow['source_commit']==wire['commit']==COMMIT and report['executable'] is False
         and not report['blockers'],'unexpected flow/source scope')
    need(abi['compiled'] is False and abi['runtime_verified'] is False and wire['source_executed'] is False
         and wire['target_executed'] is False and abi['layout_sha256']==wire['layout_sha256']==pins['layout'],
         'cross-stage layout or evidence flags mismatch')
    module_by_name={m['name']:m for m in layout['modules']}
    need(set(module_by_name)==set(report['body_modules']),'flow/schema module scope mismatch')
    need({f['module'] for f in report['files']}==set(module_by_name),'flow capture incomplete')
    for file in report['files']:
        m=module_by_name[file['module']]
        need(file['sha256']==m['sha256']==sha(sources[m['path']]) and file['bytes']==m['size']==len(sources[m['path']]),
             'source identity mismatch across stages')
    defs=layout['definitions']; chosen=set(abi['symbols']); deps=set(report['schema_dependencies'])
    need(chosen=={q for q in deps if q in defs} and not (deps-chosen-{'collections.abc.Sequence'}),
         'ABI does not cover exact flow data closure')
    need(not chosen.intersection(reviewed_exceptions),'unsupported type entered ABI')
    deferred={d['scope'] for d in layout['diagnostics'] if d['code']=='function-deferred'}
    need(set(report['reachable'])<=deferred and set(report['roots'])<=set(report['reachable']),'flow reachability lacks deferred source body')
    need(not set(report['excluded_functions']) & set(report['reachable']),'excluded body reachable')
    guarded={}
    guard_spans=wire['reviewed_spans']
    for q in sorted(chosen):
        d=defs[q]
        verify_span(sources[d['path']],d['span'])
        span=abi['symbols'][q].get('source_span_sha256')
        need(span==d['span']['sha256'],'ABI type declaration lacks source identity')
        if not d.get('deferred_methods'): continue
        need(d['deferred_methods']==['__post_init__'] and q in guard_spans,'missing selected constructor guard')
        guard=guard_spans[q]
        ctor=[x for x in layout['diagnostics'] if x['code']=='constructor-body-deferred' and x['scope']==q+'.__post_init__']
        need(len(ctor)==1 and guard['path']==d['path']==ctor[0]['path']
             and guard['class']==d['span'] and guard['method']==ctor[0]['span'],'wire guard span mismatch')
        verify_span(sources[d['path']],guard['method'])
        guarded[q]=guard
    need(set(guarded)==set(guard_spans),'unmatched constructor guards')
    need(wire['admitted_inputs']==len(wire['observations']) and wire['admitted_inputs']>0,'missing fixture admission')
    return {'format':'reviewed-static-schema-admission-v1','static_candidate':True,
            'source_commit':COMMIT,'artifact_sha256':dict(sorted(pins.items())),
            'types':sorted(chosen),'selected_functions':sorted(report['reachable']),
            'header_exceptions':exceptions,'constructor_guards':guarded,
            'admitted_fixture_inputs':wire['admitted_inputs'],
            'source_initializer_executed':False,'runtime_verified':False,
            'not_proven':['runtime equivalence of source initializers',
                          'header behavior outside reviewed immutable bytes',
                          'general Python compatibility','Blood compilation and behavior']}


def expected_inputs(root:Path):
    artifacts={k:(root/p).read_bytes() for k,p in FILES.items()}
    manifest=json.loads(artifacts['layout'])
    sources={m['path']:(root/'fixtures/upstream'/m['path']).read_bytes() for m in manifest['modules']}
    return manifest,artifacts,sources,PINS,EXCEPTIONS


if __name__=='__main__':
    r=admit(*expected_inputs(HERE.parent))
    sys.stdout.buffer.write(canonical_bytes(r))
