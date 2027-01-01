"""Reproduce the two rich roots from captured source bytes as typed IR only."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parents[1]
for folder in ("flow","schema","wire","lower","lower_decide"):
    sys.path.insert(0,str(HERE/folder))
from capture import inputs,REV
from flow_plan import plan
from rich_lower import rich_program,prepare
from run_static import SIGNATURES,tag_fixture,bounds
from codec import Codec
from domain import admission_for
from collections import Counter

ROOTS=["landq.core.settle.blame_split","landq.core.settle.decide"]
def emit(d): return (json.dumps(d,sort_keys=True,separators=(",",":"))+"\n").encode()
def digest(b): return hashlib.sha256(b).hexdigest()

def built():
    mods=inputs(); layout=json.loads((HERE/"schema/layout.json").read_bytes()); f=plan(mods,ROOTS)
    return rich_program(mods,layout,f,collection_bounds=bounds()),layout

def cases(program,layout):
    tests=json.loads((HERE/"fixtures/expectations.json").read_bytes())
    defs=layout["definitions"]; roots={q.rsplit(".",1)[-1]:q for q in ROOTS}
    prepared={}
    for name,q in roots.items():
        it,ir,ot,orr=SIGNATURES[name]
        prepared[name]=(q,it,admission_for(defs,it,ir),ot,Codec(defs,ot,root_rule=orr,bounds=bounds()))
    for t in tests["tests"]:
        if t["selected"]:
            for o in t["observations"]:
                if o["root"] in roots:
                    q,it,adm,ot,co=prepared[o["root"]]
                    v=adm.admit(tag_fixture(it,o["arguments"],defs))
                    yield q,t["name"],o["line"],o["occurrence"],adm.codec.encode(v),v,co,co.encode(tag_fixture(ot,o["expected"],defs))

def run():
    p,layout=built(); by={q:prepare(p,q) for q in ROOTS}; rows=[]; counts=Counter()
    defs=layout["definitions"]; identities={}
    for q in ROOTS:
        it,ir,ot,orr=SIGNATURES[q.rsplit(".",1)[-1]]
        a=admission_for(defs,it,ir); co=Codec(defs,ot,root_rule=orr,bounds=bounds())
        identities[q]={"admission_id":a.admission_id,"input_domain_id":a.codec.domain_id,"output_domain_id":co.domain_id}
    for q,test,line,occ,inbytes,v,codec,want in cases(p,layout):
        got=codec.encode(by[q](v))
        if got!=want: raise ValueError(f"complete observation mismatch: {q}@{line}/{occ}")
        rows.append({"root":q,"test":test,"line":line,"occurrence":occ,"input_sha256":digest(inbytes),"expected_sha256":digest(want),"ir_output_sha256":digest(got),**identities[q]})
        counts[q]+=1
    if tuple(counts[k] for k in ROOTS)!=(3,18): raise ValueError("coverage mismatch")
    ir=emit(p)
    return ir,emit({"kind":"LQ1-static-IR-observations/v1","commit":REV,"source_executed":False,"blood_executed":False,
                    "ir_sha256":digest(ir),"functions":sorted(p["functions"]),"counts":counts,"rows":rows,
                    "fixture_sha256":digest((HERE/"fixtures/expectations.json").read_bytes()),
                    "layout_sha256":digest((HERE/"schema/layout.json").read_bytes()),
                    "fixture_provenance_sha256":digest((HERE/"fixtures/provenance.json").read_bytes())})
if __name__=="__main__":
    a=argparse.ArgumentParser(description=__doc__);a.add_argument("mode",choices=("ir","receipt","check")); cmd=a.parse_args().mode
    ir,r=run()
    if cmd=="check":
        for name,val in (("typed.json",ir),("receipt.json",r)):
            if (HERE/"lower_decide"/name).read_bytes()!=val: raise SystemExit("output mismatch: "+name)
            print(f"{name}: {len(val)} bytes, SHA-256 {digest(val)}")
    else: sys.stdout.buffer.write(ir if cmd=="ir" else r)
