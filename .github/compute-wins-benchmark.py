"""One-off hosted A/B of the exact reviewed authored warehouse CLI.

No input project downloads, credentials, permanent benchmark gate, or edits to
archived evidence. Both variants run the pinned real compiler on identical
source/gold bytes; only successful complete paired observations are comparable.
The experiment is for an isolated hosted runner and this trusted authored
fixture. Direct subprocess timeouts are not process-tree sandbox enforcement.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import statistics
import subprocess
import sys
import tempfile
import time

BASE_SHA="58aa598b3e1601324a0b70074f0f852efd3449d5"
BASE_MANIFEST_SHA="2a7d341991359ceca992b700d4d7ea4ccac22b84a25737c139f2d8bca29a6e3f"
CANDIDATE_MANIFEST_SHA="0e8c8d51c7c51d01f970ef2d58c84499e904db365fa9fbeee20c534212d42584"
SOURCE_SHA="ca9e045a798d6f1876efb6c3ed6ca86dfab86e52a9e388ea6793aaa50ce53703"
GOLD_SHA="63027ddb45ced5bb1cc58f17491cb15892f5027bd97929366b08bfa6f03a3714"
MANIFEST_SHA="92c5fe72f1c928f4606be4ef3f575b93c4d908ac0240e7b9fd3c57889de86988"
MAIN_SHA="d20e9d8453e7c45189d9999841b00d464d0b0348d98c02a87784355a314b5f3f"
PACKAGE_SHA="21e3d18b0585c61c61ae0e05d059677c60c79d310cdda09e6bef398e0918ae79"
COMPILER_VERSION="blood 0.0.28 (#de7e0ab5, store vintage #b6a0044a)"
PROFILE="python/owned-state-cli/v1"
SOURCE="examples/owned/warehouse_positional.py"
GOLD="tests/fixtures/owned/gold.json"
PRODUCTION={
    "blood_anything/data_ir.py":"79051c16f71af3597f18e5657a9d6f6b27c60bca8bf4e7984c7cb32a1f5ab5f6",
    "blood_anything/cli.py":"f52c4f33b0955d5fa268538b19c963dbfb460611456599432308341a7476ca53",
    "tests/test_admitted_argv.py":"805aa14fe83d296ba604767e4a3bf866cd6985e4089660d9b4c457bac4d8fd82",
    ".github/workflows/ci.yml":"63e96e66682050c6e33518abec1e059ceafb75da5442bdd572e37fefb99ec41e",
}
TEMPORARY={".github/workflows/compute-wins-experiment.yml", ".github/compute-wins-benchmark.py"}
EXPERIMENT_WORKFLOW_SHA="47aeb6d6d1fe55ea847677ae0fe54103ecc010e5b4de443bd15aff84db335e11"
PAIRS=7


class BenchmarkError(RuntimeError):
    """Fixed, sanitized verification failure."""


def require(condition,reason):
    if not condition: raise BenchmarkError(reason)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def canonical(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode("ascii")


def manifest_digest(files):
    raw="".join(f"{files[name]}  {name}\n" for name in sorted(files)).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def git(root,*args):
    result=subprocess.run(["git","-C",str(root),*args],capture_output=True,check=False,timeout=10)
    require(result.returncode==0,"local git identity check failed")
    return result.stdout


def tracked(root,commit):
    require(git(root,"rev-parse","HEAD").decode().strip()==commit,"unexpected checkout commit")
    require(not git(root,"status","--porcelain","--untracked-files=all")
            and not git(root,"ls-files","--others","--ignored","--exclude-standard","-z"),
            "checkout contains changed or untracked files")
    names=git(root,"ls-files","-z").decode().split("\0")[:-1]
    require(len(names)==len(set(names)),"duplicate tracked paths")
    result={}
    for name in names:
        path=root/name
        require(path.is_file() and not path.is_symlink(),"unexpected tracked file type")
        result[name]=sha(path)
    return result


def verify_receipt(receipt, ids, binary_sha):
    expected={"schema_version":2,"profile":PROFILE,"status":"verified",
              "reason":"both processes matched all 139 expected cases","source_sha256":SOURCE_SHA,
              "cases_manifest_sha256":MANIFEST_SHA,"target_source_sha256":MAIN_SHA,
              "target_manifest_sha256":PACKAGE_SHA,"compiler_version":COMPILER_VERSION,
              "binary_sha256":binary_sha,"case_count":len(ids),"source_executed":True,
              "target_compiled":True,"native_executed":True,"runtime_isolation_verified":False,
              "mismatches":[]}
    require(type(receipt) is dict and all(type(receipt.get(k)) is type(v) and receipt[k]==v
                                         for k,v in expected.items()),"incomplete or inconsistent native receipt")
    cases=receipt.get("cases")
    require(type(cases) is list and len(cases)==len(ids),"receipt case count changed")
    for case,case_id in zip(cases,ids,strict=True):
        require(type(case) is dict and case.get("id")==case_id and case.get("status")=="verified"
                and case.get("source_executed") is True and case.get("native_executed") is True
                and case.get("mismatches")==[],"receipt case did not verify both processes")


def semantic_receipt(receipt):
    # Native binary hashes may differ by build location. Each is verified
    # separately against the published file, not silently trusted or ignored.
    # Canonical bytes distinguish nested bool/int and other JSON type changes.
    return canonical({k:v for k,v in receipt.items() if k!="binary_sha256"})


def command(args,cwd,env,deadline,*,raw=b"",maximum=120):
    remaining=deadline-time.perf_counter()
    require(remaining>0,"benchmark deadline exceeded")
    try:
        return subprocess.run(args,cwd=cwd,env=env,input=raw,capture_output=True,
                              check=False,timeout=min(maximum,remaining))
    except subprocess.TimeoutExpired as error:
        raise BenchmarkError("benchmark subprocess timed out") from error


def replay(output,source,rows,work,deadline):
    binary=output/"migrant"
    before=sha(binary)
    runtime_env={"PATH":"","LC_ALL":"C"}
    observations=[]
    for index,row in enumerate(rows):
        args,stdout,stderr,status=row
        expected=(stdout.encode("ascii"),stderr.encode("ascii"),status)
        with tempfile.TemporaryDirectory(dir=work) as fresh:
            py=command([sys.executable,"-I","-S","-B","-",*args],fresh,runtime_env,deadline,raw=source,maximum=5)
        with tempfile.TemporaryDirectory(dir=work) as fresh:
            target=command([str(binary),*args],fresh,runtime_env,deadline,maximum=5)
        require((py.stdout,py.stderr,py.returncode)==expected and
                (target.stdout,target.stderr,target.returncode)==expected,f"independent replay mismatch case-{index}")
        observations.append({"id":f"case-{index}","argv":args,
                             "source":{"stdout":py.stdout.decode("ascii"),"stderr":py.stderr.decode("ascii"),"exit_code":py.returncode},
                             "native":{"stdout":target.stdout.decode("ascii"),"stderr":target.stderr.decode("ascii"),"exit_code":target.returncode}})
    require(sha(binary)==before,"binary changed during independent replay")
    return {"matched_source":len(observations),"matched_native":len(observations),
            "observations_sha256":hashlib.sha256(canonical(observations)).hexdigest()}


def benchmark(args,report):
    require(sys.platform.startswith("linux") and platform.machine()=="x86_64" and sys.version_info[:2]==(3,12),
            "unexpected benchmark platform or Python")
    require(re.fullmatch(r"[0-9a-f]{40}",args.candidate_sha) is not None,"invalid candidate SHA")
    base,candidate,blood=map(lambda p:Path(p).resolve(),(args.base,args.candidate,args.blood))
    original=tracked(base,BASE_SHA);changed=tracked(candidate,args.candidate_sha)
    delta={name for name in original.keys()|changed.keys() if original.get(name)!=changed.get(name)}
    require(delta==set(PRODUCTION)|TEMPORARY and all(changed.get(k)==v for k,v in PRODUCTION.items()),
            "candidate differs from reviewed production and temporary experiment scope")
    require(not (TEMPORARY & original.keys()) and TEMPORARY<=changed.keys(),"unexpected temporary file placement")
    require(changed[".github/workflows/compute-wins-experiment.yml"]==EXPERIMENT_WORKFLOW_SHA,
            "temporary workflow differs from reviewed payload")
    production={name:digest for name,digest in changed.items() if name not in TEMPORARY}
    require(len(original)==230 and manifest_digest(original)==BASE_MANIFEST_SHA
            and len(production)==231 and manifest_digest(production)==CANDIDATE_MANIFEST_SHA,
            "complete reviewed tree manifest differs")
    for files in (original,changed):
        require(files.get(SOURCE)==SOURCE_SHA and files.get(GOLD)==GOLD_SHA,"authored source or gold changed")
    report.update(base_commit=BASE_SHA,candidate_commit=args.candidate_sha,source_sha256=SOURCE_SHA,
                  gold_sha256=GOLD_SHA,manifest_sha256=MANIFEST_SHA,python=platform.python_version(),
                  machine=platform.machine(),cpu_count=os.cpu_count(),base_tree_sha256=BASE_MANIFEST_SHA,
                  candidate_production_tree_sha256=CANDIDATE_MANIFEST_SHA,
                  temporary_files={name:changed[name] for name in sorted(TEMPORARY)})
    run_id=os.environ.get("GITHUB_RUN_ID", "");attempt=os.environ.get("GITHUB_RUN_ATTEMPT", "")
    require(re.fullmatch(r"[1-9][0-9]*",run_id) and re.fullmatch(r"[1-9][0-9]*",attempt),"invalid hosted run identity")
    report.update(github_run_id=run_id,github_run_attempt=attempt,
                  execution_boundary="isolated hosted runner, trusted authored fixture; direct subprocess timeout, no process-tree sandbox guarantee")
    deadline=time.perf_counter()+18*60
    cache=Path(os.environ["BLOOD_CACHE_DIR"]).resolve()
    require(cache.is_dir() and not any(cache.iterdir()),"compiler cache must begin empty")
    require(not cache.is_relative_to(base) and not cache.is_relative_to(candidate),"compiler cache inside checkout")
    std_store=Path(os.environ["BLOOD_STD_STORE"]).resolve();cc=Path(os.environ["BLOOD_CC"]).resolve()
    require(blood.is_file() and os.access(blood,os.X_OK) and std_store.is_dir() and cc.is_file(),"pinned tools missing")
    env={"PATH":os.environ.get("PATH",os.defpath),"HOME":os.environ["HOME"],"LC_ALL":"C",
         "BLOOD_CACHE_DIR":str(cache),"BLOOD_STD_STORE":str(std_store),"BLOOD_CC":str(cc),"BLOOD_OFFLINE":"1"}
    version=command([str(blood),"--version"],base,env,deadline,maximum=10)
    require(version.returncode==0 and version.stdout.decode().strip()==COMPILER_VERSION,"compiler pin mismatch")
    clang=command([str(cc),"-dumpversion"],base,env,deadline,maximum=10)
    require(clang.returncode==0 and re.fullmatch(rb"[0-9]+(?:\.[0-9]+)*\s*",clang.stdout),"Clang version unavailable")
    report.update(compiler=COMPILER_VERSION,compiler_binary_sha256=sha(blood),clang_version=clang.stdout.decode().strip(),
                  cache_policy="one fresh empty private cache shared by identical emitted artifacts; candidate then base warmup, independent replay, alternating warm pairs, independent replay")
    fixture=next(row for row in json.loads((base/GOLD).read_bytes()) if row["file"]==Path(SOURCE).name)
    rows=fixture["rows"]
    require(len(rows)==139 and fixture["argc"]==4 and fixture["maximum"]==15,"unexpected frozen domain")
    ids=[f"case-{i}" for i in range(len(rows))]
    manifest={"schema_version":1,"cases":[{"id":i,"argv":row[0],"expected":{"stdout":row[1],"stderr":row[2],"exit_code":row[3]}}
                                           for i,row in zip(ids,rows,strict=True)]}
    raw_source=(base/SOURCE).read_bytes()
    compared=None;last={}
    with tempfile.TemporaryDirectory(prefix="compute-wins-hosted-") as temporary:
        work=Path(temporary);manifest_path=work/"cases.json"
        manifest_path.write_text(json.dumps(manifest),encoding="utf-8")
        require(sha(manifest_path)==MANIFEST_SHA,"manifest serialization changed")
        for pair in range(-1,PAIRS):
            order=("base","candidate") if pair%2==0 else ("candidate","base")
            for name in order:
                tree=base if name=="base" else candidate
                out=work/f"{pair}-{name}"
                command_args=[sys.executable,"-S","-B","-m","blood_anything","migrate",str(base/SOURCE),"--out",str(out),
                      "--profile",PROFILE,"--arg-count","4","--max-arg-value","15","--cases",str(manifest_path),"--blood",str(blood)]
                start=time.perf_counter();observed=command(command_args,tree,env,deadline);elapsed=time.perf_counter()-start
                run={"pair":pair,"variant":name,"seconds":elapsed,"exit_code":observed.returncode,"verified":False}
                report["runs"].append(run)
                require(observed.returncode==0,f"migration failed for {name} pair {pair}, exit {observed.returncode}")
                require(sha(out/"main.blood")==MAIN_SHA and sha(out/"package.blood")==PACKAGE_SHA,"emitted artifact changed")
                require((out/"migrant").is_file() and not (out/"migrant").is_symlink(),"native export missing")
                receipt=json.loads((out/"receipt.json").read_bytes());binary_sha=sha(out/"migrant")
                verify_receipt(receipt,ids,binary_sha)
                semantic=semantic_receipt(receipt)
                if compared is None: compared=semantic
                require(semantic==compared,"semantic receipt differs between variants or repetitions")
                run.update(verified=True,source_cases=len(ids),native_cases=len(ids),binary_sha256=binary_sha,
                           receipt_sha256=sha(out/"receipt.json"),semantic_receipt_sha256=hashlib.sha256(semantic).hexdigest())
                last[name]=out
            if pair==-1:
                report["independent_replay_before"]={}
                for name,out in last.items():
                    fresh=work/f"replay-before-{name}";fresh.mkdir()
                    report["independent_replay_before"][name]=replay(out,raw_source,rows,fresh,deadline)
                require(report["independent_replay_before"]["base"]==report["independent_replay_before"]["candidate"],
                        "independent replay before timing differs")
        report["independent_replay_after"]={}
        for name,out in last.items():
            fresh=work/f"replay-after-{name}";fresh.mkdir()
            report["independent_replay_after"][name]=replay(out,raw_source,rows,fresh,deadline)
        require(report["independent_replay_before"]==report["independent_replay_after"],"independent replay after timing differs")
    require(tracked(base,BASE_SHA)==original and tracked(candidate,args.candidate_sha)==changed,"checkout changed during benchmark")
    measured={name:[r["seconds"] for r in report["runs"] if r["variant"]==name and r["pair"]>=0] for name in ("base","candidate")}
    require(all(len(values)==PAIRS for values in measured.values()),"incomplete paired measurement")
    before,after=map(statistics.median,(measured["base"],measured["candidate"]))
    report.update(base_median_seconds=before,candidate_median_seconds=after,
                  reduction_percent=100*(before-after)/before,matched_per_migration=139,
                  performance_scope="authored warehouse full CLI, warm compiler cache, this runner only")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("base","candidate","candidate-sha","blood","output"):
        parser.add_argument("--"+name,required=True)
    args=parser.parse_args()
    report={"schema_version":1,"status":"failed","runs":[]}
    try:
        benchmark(args,report)
        report["status"]="verified"
    except Exception as error:
        # Fixed verification errors are useful; OS/JSON/KeyError details may
        # include paths or content, so only expose their exception category.
        report["failure"]=str(error) if type(error) is BenchmarkError else type(error).__name__
    with Path(args.output).open("x",encoding="ascii") as stream:
        stream.write(canonical(report).decode("ascii")+"\n")
    print(canonical(report).decode("ascii"),flush=True)
    return 0 if report["status"]=="verified" else 1


if __name__=="__main__":
    raise SystemExit(main())
