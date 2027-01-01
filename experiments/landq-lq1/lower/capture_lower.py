"""Reproduce the narrow authored IR experiment on the frozen LQ1 fixture.

No original source import or native code execution. The only evaluated program
is the generic IR created by lowering newly parsed source ASTs as inert bytes.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
HOME=HERE.parent
for folder in ("flow","schema","wire","lower"):
    sys.path.insert(0,str(HOME/folder))
from capture import inputs
from flow_plan import plan
from lowering import lower_program, interpret
from run_static import SIGNATURES, tag_fixture, bounds
from domain import admission_for
from codec import Codec

ROOTS=[
    "landq.core.settle.window_after",
    "landq.core.bisect.halves_outcome",
    "landq.core.bisect.keep_other_verdict",
]
EXPECTATIONS_SHA="86f4a23509a9dabc16cdc051ea4807300465a52f5507805d922637f100e45b4d"

def sha(blob):
    return hashlib.sha256(blob).hexdigest()

def canonical(data):
    return (json.dumps(data,ensure_ascii=True,sort_keys=True,separators=(",",":"))+"\n").encode("ascii")

def compile_profile(layout):
    parameter_bounds={}
    result_bounds={}
    for q in ROOTS:
        _,ir,_,orr=SIGNATURES[q.rsplit(".",1)[-1]]
        if ir.positions:
            parameter_bounds[q]={i:r.integer for i,r in enumerate(ir.positions) if r.integer is not None}
        if orr.integer:
            result_bounds[q]=orr.integer
    field_bounds={path:r.integer for path,r in bounds().items() if r.integer is not None}
    modules=inputs()
    return lower_program(modules,layout,plan(modules,ROOTS),
                         parameter_bounds=parameter_bounds,field_bounds=field_bounds,
                         result_bounds=result_bounds)

def capture():
    layout_blob=(HOME/"schema/layout.json").read_bytes()
    fixture_blob=(HOME/"fixtures/expectations.json").read_bytes()
    if sha(fixture_blob)!=EXPECTATIONS_SHA:
        raise ValueError("Frozen static expectations digest mismatch")
    layout=json.loads(layout_blob)
    fixture=json.loads(fixture_blob)
    ir=compile_profile(layout)
    names={q.rsplit(".",1)[-1]:q for q in ROOTS}
    defs=layout["definitions"]
    observations=[]
    counts=dict.fromkeys(names,0)
    for t in fixture["tests"]:
        for o in t["observations"]:
            root=o["root"]
            if root not in names:
                continue
            it,irule,ot,orule=SIGNATURES[root]
            ci=Codec(defs,it,root_rule=irule,bounds=bounds())
            co=Codec(defs,ot,root_rule=orule,bounds=bounds())
            admission=admission_for(defs,it,irule)
            args=admission.admit(tag_fixture(it,o["arguments"],defs))
            got=interpret(ir,names[root],args)
            expected=co.encode(tag_fixture(ot,o["expected"],defs))
            actual=co.encode(got)
            if actual!=expected:
                raise ValueError(f"{root} mismatch at line {o['line']} occurrence {o['occurrence']}")
            counts[root]+=1
            observations.append({
                "root":names[root],"test":t["name"],"line":o["line"],"occurrence":o["occurrence"],
                "source_admission_id":admission.admission_id,
                "input_domain_id":ci.domain_id,"output_domain_id":co.domain_id,
                "input_sha256":sha(ci.encode(args)),"expected_sha256":sha(expected),"actual_sha256":sha(actual),
                "actual":got,
            })
    if counts!={"window_after":6,"halves_outcome":4,"keep_other_verdict":3}:
        raise ValueError("Unexpected coverage")
    ir_blob=canonical(ir)
    receipt={
        "format":"lq1-narrow-static-ir-receipt-v1",
        "source_commit":fixture["commit"],
        "layout_artifact_sha256":sha(layout_blob),
        "expectations_artifact_sha256":EXPECTATIONS_SHA,
        "ir_sha256":sha(ir_blob),
        "lowering_sha256":sha((HERE/"lowering.py").read_bytes()),
        "adapter_sha256":sha(Path(__file__).read_bytes()),
        "static_expected_matches":counts,
        "original_source_executions":0,
        "native_executions":0,
        "native_performance_samples":0,
        "observations":observations,
    }
    return {"ir.json":ir_blob,"static-receipt.json":canonical(receipt)}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check",action="store_true")
    mode.add_argument("--write",action="store_true")
    args=p.parse_args()
    for name,payload in capture().items():
        path=HERE/name
        if args.check:
            if path.read_bytes()!=payload:
                raise SystemExit(f"{name}: rebuilt bytes differ")
        else:
            path.write_bytes(payload)
        print(f"{name}: {len(payload)} bytes SHA-256 {sha(payload)}")
