"""LQ1 target-only conformance harness. No captured source execution.

Pure planning, typed comparison and failure receipts. Actual process execution
requires a separately audited exact bundle and explicit hosted run approval.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
for part in ("wire","native_wire","native_harness"):
    sys.path.insert(0,str(ROOT/part))
from run_static import SIGNATURES, tag_fixture, bounds
from codec import Codec, TransportRefusal

PIN="50a1921b5702da0e5eadf7767ff9c0642e196942"
VERSION="0.0.28"
VERSION_LINE=b"blood 0.0.28 (#de7e0ab5, store vintage #b6a0044a)\n"
BLOOD_COMMIT="c3b7430d145ebedb7248e0b92a86780d14c8c211"
ARCHIVE_SIZE=149681457
ARCHIVE_SHA="6722f48ec0407017595c0539682077132385607710f1657e3766884a6483365b"
ENTRY="migrant.driver.main"
MAX_OUTPUT=1024*1024
EXPECT_SHA="86f4a23509a9dabc16cdc051ea4807300465a52f5507805d922637f100e45b4d"
UPSTREAM_INPUT_SHA="0d3eb4d3d01f4d8173c8688df0d6d9d6b9a5fd22b025c27a45983c13f0aede94"
EXTRA_INPUT_SHA="44da58b4626e014105d3e2e0fbc3d59f76648ff99c2c733df7c6bd7673f78ea0"
EXTRA_GOLD_SHA="b4b364957e5d5242282c4b9d0e73031e70397772e74f2e5bf09fff730f08424b"
LAYOUT_SHA="bfa03666245d1f3b0524caf44f8958bf145de8eda572d7f179ee3bd99ecb13c2"
HEX=re.compile(r"[0-9a-f]{64}")

class HarnessRefusal(ValueError):
    """Stable diagnostic category; do not include private raw output."""

def need(ok,reason):
    if not ok: raise HarnessRefusal(reason)

def sha(b): return hashlib.sha256(b).hexdigest()

def canonical(o):
    return (json.dumps(o,sort_keys=True,ensure_ascii=True,separators=(",",":"),allow_nan=False)+"\n").encode("ascii")

def strict_pairs(pairs):
    d=dict(pairs)
    need(len(d)==len(pairs),"Duplicate JSON key")
    return d

def exact_json(path,expected):
    b=path.read_bytes()
    need(sha(b)==expected,"Frozen fixture/layout identity changed")
    return json.loads(b,object_pairs_hook=strict_pairs)

def definitions():
    return exact_json(ROOT/"schema/layout.json",LAYOUT_SHA)["definitions"]

def cases_and_gold():
    """Expected outputs never enter the generator input argument."""
    fixture=exact_json(ROOT/"fixtures/expectations.json",EXPECT_SHA)
    need(fixture["commit"]==PIN,"Fixture upstream commit mismatch")
    original=exact_json(HERE/"upstream-inputs.json",UPSTREAM_INPUT_SHA)
    extra=exact_json(HERE/"extra-inputs.json",EXTRA_INPUT_SHA)
    extra_gold=exact_json(HERE/"extra-gold.json",EXTRA_GOLD_SHA)
    reconstructed=[]; expected=[]
    for t in fixture["tests"]:
        for o in t["observations"]:
            need(t["selected"],"Excluded test has observations")
            cid=f"{t['name']}:{o['line']}:{o['occurrence']}"
            reconstructed.append({"id":cid,"root":o["root"],"arguments":o["arguments"]})
            expected.append({"id":cid,"root":o["root"],"expected":o["expected"]})
    need(original==reconstructed and len(original)==34,"Sanitized upstream inputs mismatch")
    need(len(extra)==len(extra_gold)==15,"Authored edge case count mismatch")
    cases=original+extra; expected+=extra_gold
    need(len(cases)==len({c["id"] for c in cases})==49,"Case IDs must be unique")
    defs=definitions()
    output={}
    for c,g in zip(cases,expected,strict=True):
        need(set(c)=={"id","root","arguments"} and set(g)=={"id","root","expected"},
             "Unrecognized case/gold fields")
        need(c["id"]==g["id"] and c["root"]==g["root"],"Case and expected root differ")
        _,_,ot,orr=SIGNATURES[c["root"]]
        co=Codec(defs,ot,root_rule=orr,bounds=bounds())
        output[c["id"]]=co.encode(tag_fixture(ot,g["expected"],defs))
    return cases,output

@dataclass(frozen=True)
class Stage:
    name:str
    argv:tuple[str,...]
    timeout_s:int

@dataclass(frozen=True)
class StageResult:
    status:str
    code:int|None
    stdout:bytes
    stderr:bytes

def stages(compiler,output):
    need(compiler.is_absolute() and output.is_absolute(),"Absolute executable paths required")
    c=str(compiler);out=str(output)
    return (
        Stage("version",(c,"--version"),15),
        Stage("check",(c,"check"),180),
        Stage("lint",(c,"lint"),180),
        Stage("build",(c,"build","--release",ENTRY,"-o",out),300),
        Stage("target",(out,),15),
    )

def safe_env(work,std_store,clang=None):
    need(work.is_absolute() and std_store.is_absolute(),"Absolute isolated paths required")
    # New fixed environment, never copy os.environ. Offline flags are defense in
    # depth; they are NOT network isolation and never certify it.
    env=dict(PATH="/usr/bin:/bin",HOME=str(work/"home"),TMPDIR=str(work/"tmp"),
                LANG="C",LC_ALL="C",TZ="UTC",NO_COLOR="1",CI="true",
                XDG_CACHE_HOME=str(work/"cache"),BLOOD_CACHE_DIR=str(work/"blood-cache"),
                BLOOD_OFFLINE="1",BLOOD_TOOLCHAIN_AUTO="0",BLOOD_TOOLCHAIN=VERSION,
                BLOOD_STD_STORE=str(std_store))
    if clang is not None:
        need(clang.is_absolute(),"Absolute compiler dependency path required")
        env["BLOOD_CC"]=str(clang)
    return env

def valid_result(r):
    need(type(r) is StageResult and r.status in {"ok","timeout","output-limit","spawn-error"}
         and type(r.stdout) is bytes and type(r.stderr) is bytes,"Unrecognized process result")
    need(len(r.stdout)+len(r.stderr)<=MAX_OUTPUT,"Output limit exceeded")
    need(r.status=="ok","Process "+r.status)
    need(type(r.code) is int and r.code==0,"Process failed")

def validate_version(r):
    valid_result(r)
    need(not r.stderr and r.stdout==VERSION_LINE,"Compiler version is not the pinned release")
    return {"version":VERSION,"compiler_short":"de7e0ab5","store_vintage_short":"b6a0044a"}

def compare_target(cases,gold,r):
    valid_result(r)
    need(not r.stderr,"Target diagnostics are not an observation")
    from adapter import parse_output
    try:
        actual=parse_output(definitions(),cases,r.stdout,r.code,r.stderr)
    except (TransportRefusal,ValueError,TypeError,KeyError):
        raise HarnessRefusal("Target output shape, identity or canonical frame rejected") from None
    need(list(actual)==list(gold),"Target observation order/count mismatch")
    observations=[]
    for c in cases:
        key=c["id"]
        # Exact byte equality after strict shape, order and canonicality validation.
        need(actual[key]==gold[key],"Full expected result mismatch: "+key)
        observations.append({"id":key,"root":c["root"],"expected_sha256":sha(gold[key]),
                             "actual_sha256":sha(actual[key])})
    return {"matches":len(observations),"observations":observations}

def diagnostic(step,r):
    """Only fixed diagnostic categories and safe generated source coordinates.

    Never include arbitrary compiler text, command paths or target payloads.
    """
    if r.status!="ok":
        return {"category":r.status,"codes":[],"positions":[]}
    if len(r.stdout)+len(r.stderr)>MAX_OUTPUT:
        return {"category":"output-limit","codes":[],"positions":[]}
    if step.name not in {"check","lint","build"}:
        return {"category":"exit-failure" if r.code else "none","codes":[],"positions":[]}
    raw=r.stdout+b"\n"+r.stderr
    category="none" if r.code==0 else "compiler-error"
    if r.code:
        for label,patterns in (
            ("ownership",(b"ownership",b"use after move",b"borrow")),
            ("syntax",(b"syntax",b"parse error",b"unexpected token")),
            ("unresolved",(b"unresolved",b"undefined",b"not found")),
            ("type",(b"type mismatch",b"type error",b"expected type")),
            ("capability",(b"capability",b"capabilities",b"grant")),
            ("link",(b"linker",b"link failed",b"undefined reference")),
        ):
            if any(p in raw.lower() for p in patterns):
                category=label;break
    codes=[]
    for m in re.finditer(rb"(?:error|warning)\[([A-Z][0-9]{3,5})\]",raw):
        code=m.group(1).decode("ascii")
        if code not in codes:codes.append(code)
        if len(codes)>=8:break
    positions=[]
    for m in re.finditer(rb"(?<![A-Za-z0-9_.-])(layout|functions|rich|serializer|driver)\.blood:([1-9][0-9]{0,6})(?::([1-9][0-9]{0,6}))?",raw):
        location={"file":m.group(1).decode("ascii")+".blood","line":int(m.group(2))}
        if m.group(3):location["column"]=int(m.group(3))
        if location not in positions:positions.append(location)
        if len(positions)>=8:break
    return {"category":category,"codes":codes,"positions":positions}

def summarize(step,r):
    return {"stage":step.name,"status":r.status,"code":r.code,
            "stdout_bytes":len(r.stdout),"stderr_bytes":len(r.stderr),
            "stdout_sha256":sha(r.stdout),"stderr_sha256":sha(r.stderr),
            "diagnostic":diagnostic(step,r)}

def run_sequence(plan,runner,compare):
    """Testable protocol. Never claims execution environment from injected runner."""
    receipt={"format":"lq1-target-sequence-v1","mode":"pure-runner-protocol",
             "passed":False,"source_executions":0,"target_observations":0,
             "performance_samples":0,"stages":[]}
    for step in plan:
        try:
            r=runner(step)
            if type(r) is StageResult:
                receipt["stages"].append(summarize(step,r))
            valid_result(r)
            if step.name=="version": receipt["compiler"]=validate_version(r)
            if step.name=="target":
                matched=compare(r)
                need(matched.get("matches")==49,"Incorrect conformance count")
                receipt["target_observations"]=matched["matches"]
                receipt["conformance"]=matched
        except HarnessRefusal:
            receipt["failed_stage"]=step.name
            # The pure protocol only returns a stable category, never raw compiler text.
            return receipt
    if receipt["target_observations"]==49 and [x["stage"] for x in receipt["stages"]]==["version","check","lint","build","target"]:
        receipt["passed"]=True
    return receipt

def build_lock(files,host):
    def records(d):
        return [{"path":p,"size":len(b),"sha256":sha(b)} for p,b in sorted(d.items())]
    return {"format":"lq1-target-only-bundle-v1","source_commit":PIN,"release_version":VERSION,
            "release_commit":BLOOD_COMMIT,"release_asset_sha256":ARCHIVE_SHA,
            "release_asset_size":ARCHIVE_SIZE,"target_files":records(files),"host_files":records(host)}

def output_receipt(o): return sha(canonical(o))

def verify_lock(lock,reviewed_digest,files,host):
    need(type(reviewed_digest) is str and HEX.fullmatch(reviewed_digest),"Separate review digest required")
    need(output_receipt(lock)==reviewed_digest,"Bundle lock is not independently approved")
    need(lock==build_lock(files,host),"Bundle files changed after freeze")
