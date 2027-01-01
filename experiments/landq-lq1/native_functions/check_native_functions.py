"""Reproduce the exact static three-function source and verify prerequisite receipt."""
import json
from pathlib import Path
import subprocess
import sys
from render import render_reviewed, canonical, sha

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
IR_PIN='fde462e9fa5df50e9355d764c8f1b4ced1503d5fc63b9f5d26ac1fff61c0a8b9'
ABI_PIN='0c2de3ec8171027c0eb29eac7dcbb18cc2eb45db3161553f911e1789fbfbaa8b'
GATE_PIN='61712724f824ea0ac9cba3bfff646dfb850be6d52062f3fd9316dc7c05fa43e5'

def main():
    out=subprocess.check_output([sys.executable,'-B',str(ROOT/'schema_admission/admission.py')],cwd=ROOT)
    if sha(out)!=GATE_PIN or out!=(ROOT/'schema_admission/receipt.json').read_bytes():
        raise ValueError('static admission receipt mismatch')
    layout=json.loads((ROOT/'schema/layout.json').read_bytes())
    abi=json.loads((ROOT/'native_schema/abi.json').read_bytes())
    ir=json.loads((ROOT/'lower/ir.json').read_bytes())
    sources={m['name']:(ROOT/'fixtures/upstream'/m['path']).read_bytes() for m in layout['modules']}
    code,receipt=render_reviewed(ir,abi,layout,sources,expected_ir_sha256=IR_PIN,expected_abi_sha256=ABI_PIN)
    if code.encode()!=(HERE/'functions.blood').read_bytes() or canonical(receipt)!=(HERE/'receipt.json').read_bytes():
        raise ValueError('static native function output not reproducible')
    print(f"PASS static three-root rendering, schema admission SHA {GATE_PIN}, target {receipt['blood_sha256']}; not compiled")

if __name__=='__main__': main()
