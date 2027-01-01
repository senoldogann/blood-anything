"""Reproduce the exact experiment's static gates before an approved native run."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from bundle import verify
from harness import ROOT, HarnessRefusal, Stage, valid_result, need
from supervisor import run_bounded

# Fixed authored static commands. No generic discovery in the upstream capture.
LANES=("schema","flow","wire","lower","lower_decide","native_schema",
       "schema_admission","native_functions","native_rich","native_wire","native_harness")
UNIT_CODE="""import sys,unittest
from pathlib import Path
d=str(Path.cwd())
sys.path.insert(0,d)
suite=unittest.defaultTestLoader.discover(d,pattern='test_*.py',top_level_dir=d)
result=unittest.TextTestRunner(verbosity=1).run(suite)
print(f'static_test_count={result.testsRun}; skipped={len(result.skipped)}')
if not result.wasSuccessful() or result.testsRun==0 or result.skipped: raise SystemExit(1)
"""
SCRIPT_CODE="""import runpy,sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
script=sys.argv[1]
sys.argv=sys.argv[1:]
runpy.run_path(script,run_name='__main__')
"""
REPRO=[
    ("fixtures","test_fixture_identity.py",[],None),
    ("schema","check.py",[],None),
    ("flow","capture.py",["--check"],None),
    ("wire","run_static.py",[],"wire/static-receipt.json"),
    ("wire","run_admitted.py",[],"wire/admitted-receipt.json"),
    ("lower","capture_lower.py",["--check"],None),
    ("lower_decide","capture_rich.py",["check"],None),
    ("native_schema","check_native_schema.py",[],None),
    ("schema_admission","admission.py",[],"schema_admission/receipt.json"),
    ("native_functions","check_native_functions.py",[],None),
    ("native_rich","capture_native.py",["check"],None),
]
ADAPTER_CODE="""import json,sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from adapter import DEFINITIONS,ABI,load_inputs,generate
s,d,p=generate(DEFINITIONS,ABI,load_inputs())
for name,data in (('serializer.blood',s.encode()),('driver.blood',d.encode()),('plan.json',(json.dumps(p,sort_keys=True,indent=2)+'\\n').encode())):
    if Path(name).read_bytes()!=data: raise SystemExit(1)
print('native adapter candidate exactly reproduced')
"""

def check(reviewed,strict_tree,work_root):
    verify(reviewed,strict_tree)
    counts={}
    with tempfile.TemporaryDirectory(prefix="lq1-static-",dir=work_root) as tmp:
        env={"PATH":"/usr/bin:/bin","HOME":tmp,"TMPDIR":tmp,"LANG":"C","LC_ALL":"C",
             "PYTHONNOUSERSITE":"1","PYTHONDONTWRITEBYTECODE":"1"}
        def call(label,lane,code,args=()):
            stage=Stage(label,(sys.executable,"-B","-I","-c",code,*args),60)
            result=run_bounded(stage,ROOT/lane,env)
            try:valid_result(result)
            except HarnessRefusal:raise HarnessRefusal("Authored static gate failed: "+label) from None
            return result.stdout
        for lane in LANES:
            output=call("tests:"+lane,lane,UNIT_CODE)
            line=output.decode("ascii").strip()
            need(line.startswith("static_test_count=") and line.endswith("; skipped=0"),
                 "Missing deterministic static test count")
            count=int(line.partition("=")[2].partition(";")[0])
            counts[lane]=count
            print(f"PASS {lane}: {count} authored static tests")
        for lane,script,args,expected in REPRO:
            out=call("reproduce:"+lane+"/"+script,lane,SCRIPT_CODE,[script,*args])
            if expected:
                need(out==(ROOT/expected).read_bytes(),"Static receipt byte mismatch: "+expected)
            print("PASS static reproduction: "+lane+"/"+script)
        call("native adapter reproduction","native_wire",ADAPTER_CODE)
        print("PASS native adapter exact candidate")
    verify(reviewed,strict_tree)
    return counts

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("reviewed_sha256")
    p.add_argument("--strict-tree",action="store_true")
    p.add_argument("--work-root",type=Path,required=True)
    a=p.parse_args()
    try:
        counts=check(a.reviewed_sha256,a.strict_tree,a.work_root)
        print(json.dumps({"static_tests":sum(counts.values()),"lanes":counts,
                          "source_executions":0,"target_executions":0},sort_keys=True))
    except HarnessRefusal as exc:
        raise SystemExit("Static experiment refused: "+str(exc)) from None
