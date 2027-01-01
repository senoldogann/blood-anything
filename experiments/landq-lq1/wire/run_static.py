"""Adapter for the fixed, local fixture bundle only; not a dynamic source caller."""
from collections import Counter
import hashlib
import json
from pathlib import Path
from codec import Codec, Rule, UNIT, fail
from lq_profile import M,S,R,WINDOW,MEMBERS,NAMES,bounds,actions_proof
HERE=Path(__file__).resolve().parents[1]
def sha(raw): return hashlib.sha256(raw).hexdigest()
def pairs(xs):
    d=dict(xs)
    if len(d)!=len(xs): fail("duplicate fixture key")
    return d
def load(path):
    raw=path.read_bytes()
    return json.loads(raw,object_pairs_hook=pairs),sha(raw)
def ref(name): return {"kind":"ref","name":name}
def col(kind,t): return {"kind":kind,"item":t}
def tup(*ts): return {"kind":"tuple-fixed","items":list(ts)}
I,B,T=({"kind":k} for k in ("int","bool","str"))
A=ref(S+"Action"); C=ref(M+"Change"); H=ref(R+"HalvesOutcome")
SMALL=Rule(integer=(0,12))
def pos(*rs): return Rule(positions=rs)
# Context at the call boundary; no decision or function implementation is supplied.
SIGNATURES={
   "decide":(tup(ref(S+"BatchResult"),ref(S+"QueueFacts"),ref(M+"SettlePolicy")),UNIT,A,UNIT),
   "window_after":(tup(I,I,A,ref(M+"WindowPolicy")),pos(WINDOW,WINDOW,UNIT,UNIT),I,WINDOW),
   "blame_split":(tup(col("sequence",C),col("frozenset",T)),pos(MEMBERS,NAMES),tup(col("tuple",C),I),pos(MEMBERS,SMALL)),
   "halves_outcome":(tup(B,B),UNIT,H,UNIT),
   "keep_other_verdict":(tup(B,I,I),pos(UNIT,SMALL,SMALL),B,UNIT),
}

def tag_fixture(t,v,defs):
    k=t["kind"]
    if k=="ref": return tag_fixture(defs[t["name"]],v,defs)
    if k=="alias": return tag_fixture(t["target"],v,defs)
    if k=="union":
        if type(v) is not dict or type(v.get("tag")) is not str: fail("fixture must explicitly select a record variant")
        choices=[a for a in t["items"] if a.get("kind")=="ref" and a["name"].rsplit(".",1)[-1]==v["tag"]]
        if len(choices)!=1: fail("unknown/ambiguous fixture variant")
        return tag_fixture(choices[0],v,defs)
    if k=="record":
        names=[f["name"] for f in t["fields"]]
        if type(v) is not dict or set(v)!={"tag",*names} or v["tag"]!=t["name"].rsplit(".",1)[-1]: fail("fixture field/tag mismatch")
        return ["r",t["name"],*(tag_fixture(f["type"],v[f["name"]],defs) for f in t["fields"])]
    if k=="enum":
        good=[e for e in t["members"] if type(e["value"]["value"]) is type(v) and e["value"]["value"]==v]
        if len(good)!=1: fail("fixture enum mismatch")
        return ["e",t["name"],good[0]["name"]]
    if k in ("sequence","tuple","frozenset","list"):
        if type(v) is not list: fail("fixture collection mismatch")
        return [{"sequence":"t","tuple":"t","frozenset":"s","list":"l"}[k],*(tag_fixture(t["item"],x,defs) for x in v)]
    if k=="tuple-fixed":
        if type(v) is not list or len(v)!=len(t["items"]): fail("fixture tuple arity")
        return ["t",*(tag_fixture(a,b,defs) for a,b in zip(t["items"],v))]
    if k=="mapping":
        if type(v) is not dict: fail("fixture mapping mismatch")
        return ["m",*([tag_fixture(t["key"],a,defs),tag_fixture(t["value"],b,defs)] for a,b in v.items())]
    if k not in ("int","bool","str","none"): fail("unknown fixture field type")
    return v

def run():
    layout,lhash=load(HERE/"schema/layout.json")
    fixtures,fhash=load(HERE/"fixtures/expectations.json")
    defs=layout['definitions']; counters=Counter(); observations=[]; ids={}
    codecs={}
    for root,(i,ir,o,orr) in SIGNATURES.items():
        ci,co=Codec(defs,i,root_rule=ir,bounds=bounds()),Codec(defs,o,root_rule=orr,bounds=bounds())
        codecs[root]=(ci,co); ids[root]=[ci.domain_id,co.domain_id]
    tests=[t for t in fixtures['tests'] if t['selected']]
    proof=actions_proof()
    for test in tests:
        for x in test["observations"]:
            root=x["root"]; counters[root]+=1
            it,_,ot,_=SIGNATURES[root]; ci,co=codecs[root]
            pair=[]
            for c,t,v in ((ci,it,x['arguments']),(co,ot,x['expected'])):
                raw=c.encode(tag_fixture(t,v,defs))
                assert c.encode(c.decode(raw))==raw
                pair.append(raw)
            label=x['expected'].get('tag') if type(x['expected']) is dict else root
            assert len(pair[1])<=proof[label]['bytes']
            observations.append(dict(test=test['name'],root=root,line=x['line'],occurrence=x['occurrence'],
                input_bytes=len(pair[0]),output_bytes=len(pair[1]),input_sha256=sha(pair[0]),output_sha256=sha(pair[1])))
    return dict(schema="lq1-static-wire-v1",commit=fixtures['commit'],schema_sha256=lhash,
        fixture_sha256=fhash,domain_ids=ids,selected_tests=len(tests),roots=dict(counters),
        roundtrips=len(observations)*2,exec_source=False,exec_target=False,assumed_output_size_bounds=proof,observations=observations)

if __name__=="__main__": print(json.dumps(run(),sort_keys=True,indent=2))
