"""Reproduce the exact re-reviewed rich Blood candidate; no compiler or runner."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parents[1]
for folder in ("flow","schema","wire","lower","native_schema","native_functions","lower_decide","native_rich"):
    sys.path.insert(0,str(HERE/folder))
from emit_rich import render_bundle,canonical
from capture_rich import inputs,run
def candidates():
    abi=json.loads((HERE/"native_schema/abi.json").read_bytes())
    # Re-bind the first-stage source/schema/admission evidence rather than
    # trusting a selection from serialized output. Nothing runs upstream.
    ir,receipt=run()
    for path,b in (("typed.json",ir),("receipt.json",receipt)):
        if b!=(HERE/"lower_decide"/path).read_bytes(): raise ValueError(f"unreproducible frozen {path}")
    text,r=render_bundle(abi,json.loads(ir),inputs())
    return {"rich.blood":text.encode(), "native_receipt.json":canonical(r)}
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("mode",choices=("rich.blood","native_receipt.json","check")); cmd=p.parse_args().mode
    data=candidates()
    if cmd=="check":
        for path,b in data.items():
            if b!=(HERE/"native_rich"/path).read_bytes(): raise ValueError("unreproducible target "+path)
            print(f"{path}: {len(b)} bytes SHA-256 {hashlib.sha256(b).hexdigest()}")
    else: sys.stdout.buffer.write(data[cmd])
