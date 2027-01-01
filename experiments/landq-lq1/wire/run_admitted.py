"""Static constructor admission receipt for the pinned real-project fixture; no execution."""
import hashlib
import json
from pathlib import PurePosixPath
from codec import fail
from domain import admission_for, landq_guards
from run_static import HERE, SIGNATURES, tag_fixture, load, sha, run as run_wire

def verify_span(raw,span,digest):
    lo,hi=span.get("start"),span.get("end")
    if type(lo) is not int or type(hi) is not int or not 0<=lo<hi<=len(raw): fail("invalid source guard span")
    if span.get("sha256")!=digest or hashlib.sha256(raw[lo:hi]).hexdigest()!=digest:
        fail("source guard span bytes changed")
    return {"start":lo,"end":hi,"sha256":digest}

def verify_reviewed_spans(layout,sources):
    verified={}
    for name,g in landq_guards().items():
        d=layout["definitions"][name]; p=d["path"]
        matching=[x for x in layout["diagnostics"] if x.get("scope")==name+".__post_init__"
            and x.get("code")=="constructor-body-deferred"]
        if len(matching)!=1 or matching[0].get("path")!=p or p not in sources: fail("source guard method span not found")
        source=sources[p]; cls=d["span"]; method=matching[0]["span"]
        c=verify_span(source,cls,g.class_sha256); m=verify_span(source,method,g.method_sha256)
        if not c["start"]<=m["start"]<m["end"]<=c["end"]: fail("constructor not within guarded class")
        verified[name]={"path":p,"class":c,"method":m,"source_type":g.source_type}
    return verified

def load_evidence():
    layout,lhash=load(HERE/"schema/layout.json")
    provenance,phash=load(HERE/"fixtures/provenance.json")
    docs={x["path"]:x for x in provenance["files"]}; sources={}
    for name in landq_guards():
        p=layout["definitions"][name]["path"]; rel=PurePosixPath(p)
        if p not in docs or rel.is_absolute() or ".." in rel.parts: fail("guard source path absent from fixture manifest")
        if p not in sources:
            raw=(HERE/"fixtures/upstream"/p).read_bytes()
            if len(raw)!=docs[p]["size"] or sha(raw)!=docs[p]["sha256"]: fail("guard source manifest mismatch")
            sources[p]=raw
    return layout,sources,{"layout_sha256":lhash,"provenance_sha256":phash,"commit":provenance["commit"]}

def run():
    layout,sources,origin=load_evidence()
    reviewed=verify_reviewed_spans(layout,sources)
    fixture,fhash=load(HERE/"fixtures/expectations.json")
    if fixture["commit"]!=origin["commit"]: fail("input fixture commit mismatch")
    old=run_wire()
    exact_old=json.dumps(old,sort_keys=True,indent=2).encode()+b'\n'
    old_digest=sha(exact_old)
    frozen=(HERE/"wire/static-receipt.json").read_bytes()
    if old_digest!=sha(frozen): fail("previous typed receipt changed")
    defs=layout["definitions"]; gates={root:admission_for(defs,i,r) for root,(i,r,_,_) in SIGNATURES.items()}
    checked=0; evidence=[]
    for test in fixture["tests"]:
        for o in test.get("observations",[]):
            expected=old["observations"][checked]
            root=o["root"]; i,r,_,_=SIGNATURES[root]; gate=gates[root]
            val=gate.admit(tag_fixture(i,o["arguments"],defs))
            digest=sha(gate.codec.encode(val))
            if digest!=expected["input_sha256"] or root!=expected["root"] or test["name"]!=expected["test"]:
                fail("admitted packet differs from canonical typed observation")
            evidence.append(dict(test=test["name"],line=o["line"],occurrence=o["occurrence"],root=root,
                input_sha256=digest,static_admission_id=gate.admission_id))
            checked+=1
    if checked!=len(old["observations"]): fail("fixture admission incomplete")
    return dict(schema="lq1-static-source-admission-v1",**origin,fixture_sha256=fhash,
        typed_frames_sha256=old_digest,admitted_inputs=checked,reviewed_spans=reviewed,
        root_admission_ids={root:g.admission_id for root,g in gates.items()},observations=evidence,
        source_executed=False,target_executed=False,observed_source_errors=0)

if __name__=="__main__": print(json.dumps(run(),sort_keys=True,indent=2))
