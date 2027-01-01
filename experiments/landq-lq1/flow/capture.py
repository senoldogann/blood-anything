"""Reproduce the LQ1 static inventory on the pinned fixture, or check its receipt."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from flow_plan import plan

REV="50a1921b5702da0e5eadf7767ff9c0642e196942"
SRC=HERE.parent/"fixtures"/"upstream"/"src"
FILES={
    "landq/__init__.py": "425451af45c3250987f7b3633fc5298ae95a33ae80231bbfbd280db243d392be",
    "landq/core/__init__.py":"2a7bcb600add68a08e8eff3c04667594ccd5f02632b6c506419fb2bf24c6432a",
    "landq/core/bisect.py":"1001aa8740180819191b2b89befe7af2e9c0691bf545e45abdbb4eb2f6921f06",
    "landq/core/model.py":"f1644ca8058931c64e8423489a912f226ad474f636d65ee1fa091aaf703ae8b8",
    "landq/core/settle.py":"bd699f3352a3a003d5f916437b89e9076d17849cfbec83ae9aae03f11ad15655",
}
ROOTS = [*(f"landq.core.settle.{n}" for n in ("decide","window_after","blame_split")),
         *(f"landq.core.bisect.{n}" for n in ("halves_outcome","keep_other_verdict"))]

def inputs():
    data={}
    for path,sha in FILES.items():
        b=(SRC/path).read_bytes()
        if hashlib.sha256(b).hexdigest()!=sha: raise ValueError(f"source digest mismatch: {path}")
        data[path.removesuffix(".py").replace("/",".").removesuffix(".__init__")]=b
    return data

def render():
    receipt={"source_commit":REV,"report":plan(inputs(),ROOTS)}
    return (json.dumps(receipt,sort_keys=True,separators=(",",":"),ensure_ascii=True)+"\n").encode()

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__); p.add_argument("--check",action="store_true"); a=p.parse_args()
    b=render()
    if a.check:
        if b!=(HERE/"plan.json").read_bytes(): raise SystemExit("static plan receipt differs from exact inputs")
        print(f"Static flow plan matches ({len(b)} bytes, SHA-256 {hashlib.sha256(b).hexdigest()})")
    else: sys.stdout.buffer.write(b)
