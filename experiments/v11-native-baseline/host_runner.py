"""One-off authored V11 native baseline host. No arbitrary input project.

Reviewed experiment-only branch, exact released source checkout and prepared
data required. This module has not run any native experiment locally.
"""
from pathlib import Path
import argparse
import contextlib
import hashlib
import io
import json
import math
import multiprocessing
import os
import re
import shutil
import socket
import stat
import statistics
import sys
import time
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import prepare
import host_observation
import verify_record

PLAN_PIN="a66b4cf9bffafb55e6fef744153215adc0045c7d39bc2c4cae916fd957ae0ffc"
FULL_COMPILER="blood 0.0.28 (#de7e0ab5, store vintage #b6a0044a)"
CAPTURE_LIMIT=65536
FRAME_LIMIT=300_000
SMOKE_TEXT="baseline generated root smoke"
RAW_FIELDS={"stdout_hex","stderr_hex","exit_code","error","outer_wall_ns",
            "child_peak_rss_kib","child_user_cpu_s","child_system_cpu_s"}
MUTATIONS={
    # Frozen independent mutant results at these specific witnesses.
    "sum_squares.ts":(b"return x * x;",b"return x + x;",("1",),2),
    "rolling.ts":(b"total * 2",b"total * 1",("1","2"),3),
    "count.ts":(b"total += 1",b"total += 0",("1","2"),0),
    "scalar.ts":(b"return x + 1;",b"return x + 2;",("1","2"),6),
}
# Independent already-reviewed authored TypeScript observer; no source interpolation.
ORACLE=b'''import * as fixture from "./fixture.ts";
const [name, mode, ...raw] = process.argv.slice(2);
const values = raw.map(Number);
const selected = fixture[name];
if (typeof selected !== "function" || (mode !== "scalar" && mode !== "vector")) {
    throw new Error("invalid independent test selector");
}
const result = mode === "vector" ? selected(values) : selected(...values);
if (typeof result !== "number" || !Number.isSafeInteger(result) || Object.is(result, -0) || result < 0 || result > 2147483647) {
    throw new Error("independent test observed invalid i32 return");
}
process.stdout.write(JSON.stringify({schema: "i32", value: result}) + "\\n");
'''


def sha(raw):return hashlib.sha256(raw).hexdigest()


def strict_json(raw,limit=FRAME_LIMIT):
    if type(raw) is not bytes or len(raw)>limit:raise ValueError("JSON frame size/type invalid")
    def invalid(_):raise ValueError("nonfinite JSON value")
    try:
        return json.loads(raw.decode("ascii"),object_pairs_hook=prepare.unique_pairs,parse_constant=invalid)
    except (UnicodeError,ValueError,RecursionError) as error:
        raise ValueError("invalid bounded JSON frame") from error


def wire(value):
    if type(value) is not int or not 0<=value<=2147483647:raise ValueError("invalid expected i32")
    return f'{{"schema":"i32","value":{value}}}\n'.encode("ascii")


def json_bytes(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False).encode("ascii")


class SampleRejected(ValueError):
    def __init__(self,reason,raw):
        super().__init__(reason);self.raw=raw


class Ledger:
    """Raw private evidence in one fresh file; public exact only approved authored streams."""
    def __init__(self,path,public_sink=None):
        self.stream=path.open("xb");self.ids=set()
        self.public_sink=public_sink if public_sink is not None else lambda line:print(line,flush=True)
    def record(self,identity,record,*,public_exact,public_detail=None,public_status=None):
        if type(identity) is not str or identity in self.ids or not identity:
            raise ValueError("duplicate or invalid evidence ordinal")
        if type(public_exact) is not bool:raise ValueError("missing evidence visibility decision")
        if public_status is not None and public_status not in (
            "matched","failed","malformed","unavailable","observed",
            "diagnostic-completed","diagnostic-unavailable"):
            raise ValueError("unknown public evidence status")
        if public_detail is not None and (public_exact or not valid_diagnostic_detail(public_detail)):
            raise ValueError("invalid separate public diagnostic")
        raw=json_bytes(record)
        row={"id":identity,"record":record}
        self.stream.write(json_bytes(row)+b"\n");self.stream.flush()
        self.ids.add(identity)
        public={"id":identity,"raw_retained":True,"raw_retention":"ephemeral-runner-job",
                "record_sha256":sha(raw),"public_exact":public_exact}
        if public_status is not None:public["status"]=public_status
        if public_exact:public["record"]=record
        elif type(record) is dict:
            # Numeric status only, no unexpected compiler stderr, path or error text.
            code=record.get("exit_code")
            if type(code) is int or code is None:public["exit_code"]=code
        if public_detail is not None:public["diagnostic"]=public_detail
        self.public_sink(json_bytes(public).decode("ascii"))
    def close(self):self.stream.close()


def raw_observation(obs):
    if (type(obs.stdout) is not bytes or type(obs.stderr) is not bytes or
            len(obs.stdout)>CAPTURE_LIMIT or len(obs.stderr)>CAPTURE_LIMIT or
            (obs.exit_code is not None and type(obs.exit_code) is not int) or
            (obs.error is not None and (type(obs.error) is not str or len(obs.error)>512))):
        raise ValueError("malformed bounded observation")
    return {"stdout_hex":obs.stdout.hex(),"stderr_hex":obs.stderr.hex(),
            "exit_code":obs.exit_code,"error":obs.error}


def diagnostic_public(raw):
    # Unknown compiler/runner diagnostics are never public text. A printable
    # or path-free token could still be sensitive; publish sizes/digests only.
    detail={"runner_error":raw.get("error") is not None}
    for key in ("stdout","stderr"):
        data=bytes.fromhex(raw[key+"_hex"])
        detail[key+"_sha256"]=sha(data)
        detail[key+"_bytes"]=len(data)
    return detail


def valid_diagnostic_detail(detail):
    if (type(detail) is not dict or set(detail)!={"runner_error","stdout_sha256","stdout_bytes",
                                                  "stderr_sha256","stderr_bytes"}
            or type(detail["runner_error"]) is not bool):
        return False
    return all(type(detail[key+"_sha256"]) is str and
               re.fullmatch(r"[0-9a-f]{64}",detail[key+"_sha256"]) is not None and
               type(detail[key+"_bytes"]) is int and 0<=detail[key+"_bytes"]<=CAPTURE_LIMIT
               for key in ("stdout","stderr"))


def exact_observation(obs,out,err,code):
    return obs.error is None and (obs.stdout,obs.stderr,obs.exit_code)==(out,err,code)


def validate_list(data):
    if (type(data) is not dict or data.get("listing") is not True or data.get("ok") is not True
            or type(data.get("listed")) is not int or data["listed"]!=1):
        raise ValueError("native smoke listing did not select one test")
    choices=data.get("choices")
    if type(choices) is not list or len(choices)!=1 or type(choices[0]) is not dict:
        raise ValueError("native smoke choice list mismatch")
    name=choices[0].get("name")
    if name not in (SMOKE_TEXT,"migrant."+SMOKE_TEXT):
        raise ValueError("unexpected selected native smoke test identity")
    return name


def validate_smoke(data,name):
    if (type(data) is not dict or data.get("route")!="query-v2" or data.get("requested_engine")!="native"
            or data.get("release") is not True or data.get("listing") is not False
            or data.get("ok") is not True or data.get("refusals")!=[] or data.get("exclusions")!=[]):
        raise ValueError("native smoke did not actually run the requested release-native test")
    for key,want in {"picked":1,"executed":1,"cached":0,"passed":1,"failed":0,
                     "skipped":0,"refused":0,"omitted":0,"exit_code":0}.items():
        if type(data.get(key)) is not int or data[key]!=want:raise ValueError("native smoke counts mismatch")
    choices=data.get("choices")
    if type(choices) is not list or len(choices)!=1 or type(choices[0]) is not dict:raise ValueError("native smoke roster mismatch")
    choice=choices[0];observation=choice.get("observation")
    if (choice.get("name")!=name or choice.get("engine")!="native" or choice.get("cached") is not False
            or choice.get("refusal")!="" or type(choice.get("cases")) is not int or choice["cases"]!=1
            or type(observation) is not dict or observation.get("engine")!="native"
            or observation.get("stop")!="Complete" or type(observation.get("ran")) is not int
            or observation["ran"]!=1 or observation.get("budget_reached") is not False
            or observation.get("stdout")!="" or observation.get("stderr")!=""):
        raise ValueError("native smoke actual test observation mismatch")


def check_monitor_raw(raw):
    if type(raw) is not dict or set(raw)!=RAW_FIELDS:
        raise ValueError("malformed raw monitor record")
    for field in ("stdout_hex","stderr_hex"):
        value=raw[field]
        if type(value) is not str or len(value)>CAPTURE_LIMIT*2 or len(value)%2 or not re.fullmatch(r"[0-9a-f]*",value):
            raise ValueError("invalid monitor captured channel")
    for field in ("child_user_cpu_s","child_system_cpu_s"):
        value=raw[field]
        if type(value) not in (int,float) or not math.isfinite(value) or value<0:
            raise ValueError("invalid monitor CPU counter")
    if (type(raw["outer_wall_ns"]) is not int or not 1<=raw["outer_wall_ns"]<=verify_record.U64_MAX
            or type(raw["child_peak_rss_kib"]) is not int or not 0<=raw["child_peak_rss_kib"]<=verify_record.U64_MAX
            or (raw["exit_code"] is not None and type(raw["exit_code"]) is not int)
            or (raw["error"] is not None and (type(raw["error"]) is not str or len(raw["error"])>512))):
        raise ValueError("invalid monitor status/resource fields")


def decode_monitor(frame,identity,case):
    data=strict_json(frame)
    if type(data) is not dict or set(data)!={"identity","status","raw","failure"}:
        raise ValueError("monitor envelope mismatch")
    got=data["identity"]
    if (type(got) is not dict or set(got)!=set(identity) or
            any(type(got[k]) is not type(v) or got[k]!=v for k,v in identity.items())):
        raise ValueError("monitor sample identity mismatch")
    raw=data["raw"]
    # Malformed raw must never enter the exact public record path. Check
    # failure frames too; zero RSS and no exit are valid only as failures.
    if raw is not None:
        try:check_monitor_raw(raw)
        except (ValueError,TypeError,OverflowError) as error:
            raise ValueError("malformed monitor observation") from error
    if data["status"]=="failed":
        if (data["failure"] not in ("sample-failed","monitor-failed") or
                (data["failure"]=="sample-failed")!=(raw is not None)):
            raise ValueError("malformed monitor failure")
        raise SampleRejected("native monitor reported failure",raw)
    if data["status"]!="completed" or data["failure"] is not None or raw is None:
        raise ValueError("monitor completion envelope mismatch")
    try:
        if raw["child_peak_rss_kib"]<1 or type(raw["exit_code"]) is not int or raw["exit_code"]!=0 or raw["error"] is not None:
            raise ValueError("invalid completed monitor status/resource fields")
        out=bytes.fromhex(raw["stdout_hex"]);err=bytes.fromhex(raw["stderr_hex"])
        result={"identity":identity,**raw}
        if identity["mode"]=="driver":
            result["driver"]=verify_record.verify(out,err,raw["exit_code"],case,outer_wall_ns=raw["outer_wall_ns"])
        elif identity["mode"]=="cli":
            if out!=wire(case["warm_value"]) or err:raise ValueError("native CLI differs from expected wire")
        else:raise ValueError("unknown sample mode")
        return result
    except (ValueError,TypeError,OverflowError) as error:
        raise SampleRejected("native monitor observation rejected",raw) from error


def exact_group(samples,count):
    if type(count) is not int or count<1 or len(samples)!=count:raise ValueError("incomplete sample group")
    first={k:v for k,v in samples[0]["identity"].items() if k!="ordinal"}
    ordinals=[]
    for sample in samples:
        identity=sample["identity"];ordinal=identity["ordinal"]
        if type(ordinal) is not int or {k:v for k,v in identity.items() if k!="ordinal"}!=first:
            raise ValueError("mixed sample group")
        ordinals.append(ordinal)
    if sorted(ordinals)!=list(range(1,count+1)):raise ValueError("missing or duplicate sample ordinal")
    return sorted(samples,key=lambda item:item["identity"]["ordinal"])


def invalid_args(length,argc,maximum):
    prefix=["0"]*(argc-1) if argc is not None else []
    invalid=[prefix+[bad] for bad in ("","00000",str(maximum+1),"-0","+1","1.0","1e0"," 1","1 ","١","０","\t1")]
    if argc is not None:invalid.extend([[],["0"],["0"]*(argc+1)])
    elif length is not None:invalid.append(["0"]*(length+1))
    else:raise ValueError("unknown frozen input domain")
    return invalid


def canonical(path):
    path=path.absolute()
    if path.resolve()!=path:raise ValueError("unexpected symlink/noncanonical path")
    return path


def file_hash(path,limit=64*1024*1024):
    return sha(prepare.read_regular(path,limit)[0])


def checked_binary(path,digest,owned):
    path=canonical(path)
    if not path.is_relative_to(owned) or not path.is_file() or file_hash(path)!=digest:
        raise ValueError("tested artifact identity changed")
    if not (path.lstat().st_mode & stat.S_IXUSR):raise ValueError("tested artifact not executable")
    return path


def monitor_entry(sock,repo,artifact,cwd,owned,identity,case):
    # Fresh multiprocessing spawn child; only exact parent-approved sample.
    raw=[];status="failed";failure="monitor-failed"
    try:
        if cwd.resolve()!=cwd or not cwd.is_relative_to(owned) or list(cwd.iterdir()):
            raise ValueError("sample cwd not fresh and owned")
        checked_binary(artifact,identity["artifact_sha256"],owned)
        sys.path.insert(0,str(repo))
        from blood_anything.cli import _run
        from blood_anything.process_environment import runtime_environment
        host_observation.collect(_run,artifact,tuple(case["argv"]),cwd,runtime_environment(),
                                 mode=identity["mode"],measurement_case=case,emit_raw=raw.append)
        checked_binary(artifact,identity["artifact_sha256"],owned)
        if list(cwd.iterdir()):raise ValueError("unexpected sample directory effects")
        status="completed";failure=None
    except BaseException:
        failure="sample-failed" if raw else "monitor-failed"
    finally:
        try:
            frame=json_bytes({"identity":identity,"status":status,"raw":raw[0] if raw else None,"failure":failure})
            if len(frame)>FRAME_LIMIT:raise ValueError("monitor frame too large")
            sock.sendall(frame)
        finally:sock.close()


def read_monitor_frame(receiver,process,deadline):
    parts=bytearray()
    while True:
        remaining=deadline-time.monotonic()
        if remaining<=0:raise TimeoutError("monitor deadline")
        receiver.settimeout(remaining)
        part=receiver.recv(min(16384,FRAME_LIMIT+1-len(parts)))
        if not part:break
        parts.extend(part)
        if len(parts)>FRAME_LIMIT:raise ValueError("monitor frame exceeds cap")
    process.join(max(0,deadline-time.monotonic()))
    if process.is_alive() or process.exitcode!=0:raise ValueError("monitor did not exit cleanly")
    return bytes(parts)


def sample_monitor(repo,artifact,cwd,owned,identity,case,ledger,evidence_id):
    checked_binary(artifact,identity["artifact_sha256"],owned)
    ctx=multiprocessing.get_context("spawn")
    receiver,sender=socket.socketpair()
    proc=ctx.Process(target=monitor_entry,args=(sender,repo,artifact,cwd,owned,identity,case))
    frame=None
    try:
        proc.start();sender.close()
        frame=read_monitor_frame(receiver,proc,time.monotonic()+12)
        try:
            result=decode_monitor(frame,identity,case)
        except SampleRejected as error:
            ledger.record(evidence_id,{"identity":identity,"status":"failed","actual":error.raw},
                          public_exact=False,public_status="failed")
            raise
        except ValueError:
            ledger.record(evidence_id,{"identity":identity,"status":"malformed","frame_hex":frame.hex()},
                          public_exact=False,public_status="malformed")
            raise
        checked_binary(artifact,identity["artifact_sha256"],owned)
        if list(cwd.iterdir()):raise ValueError("unexpected native sample directory effects")
        ledger.record(evidence_id,result,public_exact=True,public_status="matched")
        return result
    except (OSError,ValueError,TimeoutError,KeyboardInterrupt):
        if evidence_id not in ledger.ids:
            ledger.record(evidence_id,{"identity":identity,"status":"monitor-unavailable",
                                      "frame_hex":None if frame is None else frame.hex(),
                                      "cleanup_uncertain":True},public_exact=False,public_status="unavailable")
        raise
    finally:
        receiver.close();sender.close()
        # Only the owned direct monitor. Any unknown-effect native descendant
        # on watchdog failure is explicitly uncertain, so the experiment stops.
        if proc.pid is not None:
            if proc.is_alive():proc.terminate();proc.join(2)
            if proc.is_alive():proc.kill();proc.join(2)
            if not proc.is_alive():proc.close()


def copy_package(source,target,meta,driver=False):
    target.mkdir(mode=0o700)
    wanted={"main.blood":meta["generated_sha256"],"package.blood":meta["package_sha256"]}
    if driver:wanted["baseline.blood"]=meta["driver_sha256"]
    if {p.name for p in source.iterdir()}!=set(wanted):raise ValueError("prepared package inventory changed")
    for name,digest in wanted.items():
        data,_=prepare.read_regular(source/name,1024*1024)
        if sha(data)!=digest:raise ValueError("prepared package bytes changed")
        (target/name).write_bytes(data)
    return wanted


def assert_package(directory,wanted):
    for name,digest in wanted.items():
        if file_hash(directory/name,1024*1024)!=digest:raise ValueError("compiler changed reviewed generated source")


def ready_inputs(repo,prepared,work):
    repo=canonical(repo);prepared=canonical(prepared);work=canonical(work)
    if (work.is_relative_to(repo) or prepared.is_relative_to(repo) or
            work.is_relative_to(prepared) or prepared.is_relative_to(work)):
        raise ValueError("source, prepared and work roots must be distinct")
    prepare.exact_tree(repo,npm_installed=True)
    raw,_=prepare.read_regular(prepared/"plan.json",65536)
    if sha(raw)!=PLAN_PIN:raise ValueError("unexpected prepared plan identity")
    plan=strict_json(raw,65536)
    golden,_=prepare.read_regular(repo/"tests/fixtures/typescript-data/gold.json",1024*1024)
    if sha(golden)!=prepare.GOLD:raise ValueError("unexpected authored gold identity")
    fixtures=strict_json(golden,1024*1024)["fixtures"]
    if {f["file"] for f in fixtures}!=set(prepare.PINS):raise ValueError("unexpected fixture set")
    expected_names={"plan.json","parser",*(Path(f["file"]).stem for f in fixtures)}
    prepare.plain_directory(prepared)
    if {p.name for p in prepared.iterdir()}!=expected_names:raise ValueError("prepared inventory changed")
    prepare.plain_directory(prepared/"parser")
    if list((prepared/"parser").iterdir()):raise ValueError("unexpected prepared parser payload")
    for meta in plan["fixtures"]:
        folder=prepared/Path(meta["fixture"]).stem
        prepare.plain_directory(folder)
        if {p.name for p in folder.iterdir()}!={"original","driver"}:raise ValueError("prepared fixture inventory")
        for mode,extra in (("original",{}),("driver",{"baseline.blood":meta["driver_sha256"]})):
            directory=folder/mode;prepare.plain_directory(directory)
            pins={"main.blood":meta["generated_sha256"],"package.blood":meta["package_sha256"],**extra}
            if {p.name for p in directory.iterdir()}!=set(pins):raise ValueError("prepared file inventory")
            assert_package(directory,pins)
    work.mkdir(mode=0o700,parents=False,exist_ok=False)
    return repo,prepared,work,plan,fixtures


def tool(run,blood,args,cwd,env,ledger,identity,*,statuses=(0,),timeout=120):
    obs=run([str(blood),*args],cwd,b"",timeout=timeout,environment=env)
    raw=raw_observation(obs)
    good=obs.error is None and type(obs.exit_code) is int and obs.exit_code in statuses
    ledger.record(identity,{**raw,"argv":args},public_exact=False,public_detail=diagnostic_public(raw),
                  public_status="observed" if good else "failed")
    if not good:
        raise ValueError("pinned compiler tool failed: "+identity)
    return obs


def child_dir(parent,name):
    path=parent/name;path.mkdir(mode=0o700);return path


def ensure_disk(path,min_mib):
    if shutil.disk_usage(path).free<min_mib*1024*1024:raise ValueError("insufficient owned runner disk headroom")


def source_case(run,node,fixture,raw,args,expected,root,env,ledger,identity,*,mutant=False):
    if mutant:
        _,_,witness,mutant_value=MUTATIONS[fixture["file"]]
        mutant_wire=wire(mutant_value)
        if tuple(args)!=witness or expected==mutant_wire:
            raise ValueError("invalid frozen independent mutant witness")
        expected=mutant_wire
    directory=child_dir(root,identity.rsplit("/",1)[-1])
    snapshot=directory/"fixture.ts";snapshot.write_bytes(raw)
    (directory/"package.json").write_bytes(b'{"type":"module"}\n')
    (directory/"observe.mjs").write_bytes(ORACLE)
    mode="scalar" if "argc" in fixture else "vector"
    obs=run([node,str(directory/"observe.mjs"),fixture["function"],mode,*args],directory,b"",
            timeout=5,environment=env)
    good=exact_observation(obs,expected,b"",0)
    actual=raw_observation(obs)
    ledger.record(identity,actual,public_exact=good,public_status="matched" if good else "failed")
    if not good:raise ValueError("authored actual source observation mismatch")
    if (file_hash(snapshot,4096)!=sha(raw) or file_hash(directory/"observe.mjs",4096)!=sha(ORACLE)
            or (directory/"package.json").read_bytes()!=b'{"type":"module"}\n'
            or {p.name for p in directory.iterdir()}!={"fixture.ts","package.json","observe.mjs"}):
        raise ValueError("authored source observation changed its private snapshot")


def migration(cli,source,fixture,meta,work,blood,ledger,*,wrong=False):
    rows=fixture["rows"][:5]
    manifest={"schema_version":1,"cases":[{"id":f"case-{i:03d}","argv":args,"expected":{
        "stdout":wire(value+(1 if wrong and i==0 else 0)).decode(),"stderr":"","exit_code":0}}
        for i,(args,value) in enumerate(rows)]}
    directory=child_dir(work,"wrong" if wrong else "migration")
    manifest_path=directory/"cases.json";manifest_raw=json_bytes(manifest)+b"\n";manifest_path.write_bytes(manifest_raw)
    out=directory/"out"
    ensure_disk(work,512)
    guard=(patch.object(cli,"_build_target",side_effect=AssertionError("wrong gold reached build"))
           if wrong else contextlib.nullcontext())
    with guard,contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
        status=cli.migrate(source,out,str(blood),profile=cli.TS_DATA_PROFILE,cases_path=manifest_path,
                           function=fixture["function"],arg_count=fixture.get("argc"),
                           max_arg_value=fixture["maximum"],max_vector_length=fixture.get("max_vector_length"))
    receipt_bytes,_=prepare.read_regular(out/"receipt.json",256*1024)
    receipt=strict_json(receipt_bytes,256*1024)
    ledger.record(f'{meta["fixture"]}/'+("wrong-gold" if wrong else "migration-receipt"),
                  {"status":status,"receipt_sha256":sha(receipt_bytes),"receipt":receipt},public_exact=False,
                  public_status="observed" if type(status) is int and status==(1 if wrong else 0) else "failed")
    if wrong:
        # The released path exports generated source/manifest before attempting
        # source cases. No compiled native output or digest may exist. Prove
        # the exact source-only reason, not just a generic failed return.
        expected_fields={"status":"failed","reason":"at least one source case differs from expected",
            "profile":cli.TS_DATA_PROFILE,"source_executed":True,"target_compiled":False,"native_executed":False,
            "mismatches":["case-000.source.stdout"],"function":fixture["function"],"result_schema":"i32",
            "observation":"typescript-typed-function-result/v1","module_initialized":False,
            "source_sha256":meta["source_sha256"],"source_adapter_version":"6.0.3",
            "source_runtime_version":"v24.24.0","source_executed_scope":"exact-original-module-valid-domain",
            "target_source_sha256":meta["generated_sha256"],"target_manifest_sha256":meta["package_sha256"],
            "runtime_isolation_verified":False,"case_count":5,"cases_manifest_sha256":sha(manifest_raw)}
        expected_cases=[{"id":f"case-{i:03d}","status":"failed" if i==0 else "not_run",
            "reason":"source differs from expected" if i==0 else "source matched expected; target not run",
            "mismatches":["source.stdout"] if i==0 else [],"source_executed":True,"native_executed":False}
            for i in range(5)]
        observed=receipt.get("cases")
        if (type(status) is not int or status!=1 or "binary_sha256" in receipt or
                any(type(receipt.get(k)) is not type(v) or receipt[k]!=v for k,v in expected_fields.items()) or
                type(observed) is not list or len(observed)!=len(expected_cases) or
                any(type(row) is not dict or set(row)!=set(expected) or
                    any(type(row[k]) is not type(v) or row[k]!=v for k,v in expected.items())
                    for row,expected in zip(observed,expected_cases,strict=True)) or
                {p.name for p in out.iterdir()}!={"main.blood","package.blood","receipt.json"}):
            raise ValueError("wrong independent seed failed exact source-only mismatch gate")
        if file_hash(source,4096)!=meta["source_sha256"] or file_hash(manifest_path,256*1024)!=sha(manifest_raw):
            raise ValueError("wrong-gold source/manifest changed")
        assert_package(out,{"main.blood":meta["generated_sha256"],"package.blood":meta["package_sha256"]})
        # The raw receipt stays ephemeral. Publish only this checked,
        # allowlisted negative observation (no private receipt diagnostics).
        ledger.record(f'{meta["fixture"]}/wrong-gold-verified',
                      {"status":"verified-negative","reason":expected_fields["reason"],
                       "source_executed":True,"target_compiled":False,"native_executed":False,
                       "mismatches":expected_fields["mismatches"],"cases":expected_cases},public_exact=True)
        return None
    if (status!=0 or receipt.get("status")!="verified" or receipt.get("profile")!=cli.TS_DATA_PROFILE
            or receipt.get("observation")!="typescript-typed-function-result/v1"
            or receipt.get("function")!=fixture["function"] or receipt.get("result_schema")!="i32"
            or receipt.get("source_sha256")!=meta["source_sha256"] or receipt.get("source_adapter_version")!="6.0.3"
            or receipt.get("source_runtime_version")!="v24.24.0"
            or receipt.get("source_executed_scope")!="exact-original-module-valid-domain"
            or receipt.get("module_initialized") is not True or receipt.get("source_executed") is not True
            or receipt.get("target_compiled") is not True or receipt.get("native_executed") is not True
            or receipt.get("runtime_isolation_verified") is not False or receipt.get("mismatches")!=[]
            or receipt.get("compiler_version")!=FULL_COMPILER or receipt.get("cases_manifest_sha256")!=sha(manifest_raw)
            or receipt.get("target_source_sha256")!=meta["generated_sha256"]
            or receipt.get("target_manifest_sha256")!=meta["package_sha256"] or receipt.get("case_count")!=5):
        raise ValueError("actual migration receipt failed exact verification")
    cases=receipt.get("cases")
    if (type(cases) is not list or [c.get("id") for c in cases]!=[f"case-{i:03d}" for i in range(5)]
            or any(c.get("status")!="verified" or c.get("source_executed") is not True or
                   c.get("native_executed") is not True or c.get("mismatches")!=[] for c in cases)):
        raise ValueError("actual seed evidence incomplete")
    if file_hash(source,4096)!=meta["source_sha256"] or file_hash(manifest_path,256*1024)!=sha(manifest_raw):
        raise ValueError("migration source/manifest changed")
    assert_package(out,{"main.blood":meta["generated_sha256"],"package.blood":meta["package_sha256"]})
    tested=out/cli.BINARY
    digest=file_hash(tested)
    if receipt.get("binary_sha256")!=digest:raise ValueError("migrated binary hash differs from tested receipt")
    artifact=work/"verified_cli";shutil.copy2(tested,artifact)
    checked_binary(artifact,digest,work)
    ledger.record(f'{meta["fixture"]}/cli-artifact',{"sha256":digest,"bytes":artifact.stat().st_size,
              "generated_sha256":meta["generated_sha256"],"package_sha256":meta["package_sha256"]},public_exact=True)
    return artifact,digest,out


def native_correctness(run,artifact,digest,fixture,work,env,ledger):
    root=child_dir(work,"native-cases")
    for i,(args,value) in enumerate(fixture["rows"]):
        cwd=child_dir(root,f"gold-{i}")
        obs=run([str(artifact),*args],cwd,b"",timeout=5,environment=env)
        good=exact_observation(obs,wire(value),b"",0)
        actual=raw_observation(obs)
        ledger.record(f'{fixture["file"]}/native/gold-{i}',actual,public_exact=good,public_status="matched" if good else "failed")
        if not good or list(cwd.iterdir()):raise ValueError("native frozen gold mismatch/effects")
    invalid=invalid_args(fixture.get("max_vector_length"),fixture.get("argc"),fixture["maximum"])
    for i,args in enumerate(invalid):
        cwd=child_dir(root,f"invalid-{i}")
        obs=run([str(artifact),*args],cwd,b"",timeout=5,environment=env)
        good=exact_observation(obs,b"",b"outside declared integer transport\n",126)
        actual=raw_observation(obs)
        ledger.record(f'{fixture["file"]}/native/invalid-{i}',actual,public_exact=good,public_status="matched" if good else "failed")
        if not good or list(cwd.iterdir()):raise ValueError("native target invalid transport mismatch")
    checked_binary(artifact,digest,work)
    return len(invalid)


def build_driver(run,blood,prepared,meta,work,env,ledger):
    name=Path(meta["fixture"]).stem
    original=child_dir(work,"original-tools")
    # copy_package requires fresh target; remove no data: use an owned child.
    orig=original/"package"
    pins=copy_package(prepared/name/"original",orig,meta)
    tool(run,blood,["check","--offline"],orig,env,ledger,f'{meta["fixture"]}/original-check')
    tool(run,blood,["lint"],orig,env,ledger,f'{meta["fixture"]}/original-lint')
    tool(run,blood,["lint","--dead","--entry","migrant.main"],orig,env,ledger,
         f'{meta["fixture"]}/original-dead-lint',statuses=(0,1))
    assert_package(orig,pins)
    driver_dir=work/"driver-package"
    pins=copy_package(prepared/name/"driver",driver_dir,meta,driver=True)
    tool(run,blood,["check","--offline"],driver_dir,env,ledger,f'{meta["fixture"]}/driver-check')
    tool(run,blood,["lint"],driver_dir,env,ledger,f'{meta["fixture"]}/driver-lint')
    listing=tool(run,blood,["--json","test","--list","-k",SMOKE_TEXT,"--offline"],driver_dir,env,
                 ledger,f'{meta["fixture"]}/native-smoke-list')
    selected=validate_list(strict_json(listing.stdout,CAPTURE_LIMIT))
    test=tool(run,blood,["--json","test","--release","--engine","native","--offline","--exact","-k",selected],
              driver_dir,env,ledger,f'{meta["fixture"]}/native-smoke')
    validate_smoke(strict_json(test.stdout,CAPTURE_LIMIT),selected)
    ledger.record(f'{meta["fixture"]}/native-smoke-verified',{"name":selected,"engine":"native",
                  "executed":1,"passed":1,"cached":0,"failed":0,"skipped":0},public_exact=True)
    ensure_disk(work,512)
    artifact=work/"driver"
    tool(run,blood,["build","migrant.baseline_kernel","-o",str(artifact),"--offline"],
         driver_dir,env,ledger,f'{meta["fixture"]}/build-driver')
    assert_package(driver_dir,pins)
    digest=file_hash(artifact)
    checked_binary(artifact,digest,work)
    ledger.record(f'{meta["fixture"]}/driver-artifact',{"sha256":digest,"bytes":artifact.stat().st_size,
                  "driver_source_sha256":meta["driver_sha256"]},public_exact=True)
    return artifact,digest


def group_summary(samples,count,mode):
    ordered=exact_group(samples,count)
    values=[s["driver"]["elapsed_ns"] if mode=="driver" else s["outer_wall_ns"] for s in ordered]
    sorted_values=sorted(values)
    result={"count":count,"samples_ns":values,"median_ns":statistics.median(values),
            "p95_nearest_rank_ns":sorted_values[math.ceil(0.95*count)-1],
            "peak_child_rss_kib":max(s["child_peak_rss_kib"] for s in ordered),
            "median_child_cpu_s":statistics.median(s["child_user_cpu_s"]+s["child_system_cpu_s"] for s in ordered)}
    if mode=="driver":
        result["iterations"]=prepare.ITERATIONS
        result["per_call_counters"]=[{k:s["driver"][k]/prepare.ITERATIONS for k in
            ("call_allocs","call_heap_bytes","call_buffer_copies")} for s in ordered]
    return result


def observe_measurements(repo,meta,work,artifacts,ledger):
    root=child_dir(work,"measurement-cwd");summaries=[]
    for case in meta["measurement_cases"]:
        index=case["gold_index"]
        for mode,phase,count in (("driver","measured",7),("cli","warm",5),("cli","measured",21)):
            samples=[]
            artifact,digest=artifacts[mode]
            for ordinal in range(1,count+1):
                name=f"{index}-{mode}-{phase}-{ordinal}"
                cwd=child_dir(root,name)
                identity={"fixture":meta["fixture"],"gold_index":index,"mode":mode,
                          "phase":phase,"ordinal":ordinal,"artifact_sha256":digest}
                evidence_id=f'{meta["fixture"]}/sample/{name}'
                samples.append(sample_monitor(repo,artifact,cwd,work,identity,case,ledger,evidence_id))
            if phase=="measured":
                summary={"fixture":meta["fixture"],"gold_index":index,"mode":mode,
                         **group_summary(samples,count,mode)}
                summaries.append(summary)
    return summaries


def optional_profile(run,blood,meta,artifact,digest,owned,env,ledger):
    # Separate diagnostic of the exact normal CLI binary, not a timed driver
    # or a rebuild. No checksum bypass, optional profiler failures stay visible.
    longest=max(meta["measurement_cases"],key=lambda row:(len(row["argv"]),row["warm_value"]))
    for label,flags in (("normal",[]),("alloc",["--alloc","--limit","20"])):
        cwd=child_dir(owned,"diagnostic-"+label)
        checked_binary(artifact,digest,owned)
        obs=run([str(blood),"profile","--bin",str(artifact),"--runs","9","--warmup","3",
                 *flags,"--",*longest["argv"]],cwd,b"",timeout=60,environment=env)
        raw=raw_observation(obs)
        status="diagnostic-completed" if obs.error is None and obs.exit_code==0 else "diagnostic-unavailable"
        ledger.record(f'{meta["fixture"]}/profile/{label}',{"status":status,"actual":raw},public_exact=False,
                      public_detail=diagnostic_public(raw),public_status=status)
        ledger.record(f'{meta["fixture"]}/profile/{label}/status',{"status":status,"exit_code":obs.exit_code},public_exact=True)
        checked_binary(artifact,digest,owned)


def run_experiment(repo,prepared,work,blood):
    repo,prepared,work,plan,fixtures=ready_inputs(repo,prepared,work)
    sys.path.insert(0,str(repo))
    from blood_anything import cli
    from blood_anything.process_environment import runtime_environment,blood_compiler_environment
    run=cli._run;runtime=runtime_environment();compiler=blood_compiler_environment()
    ledger=Ledger(work/"raw-observations.jsonl")
    try:
        blood=canonical(blood)
        if (os.environ.get("BLOOD_ANYTHING_REAL_COMPILER")!=str(blood) or
                not stat.S_ISREG(blood.lstat().st_mode) or not os.access(blood,os.X_OK)):
            raise ValueError("compiler does not match verified workflow provisioning")
        ensure_disk(work,512)
        probe_dir=child_dir(work,"tool-probes")
        obs=tool(run,blood,["--version"],probe_dir,compiler,ledger,"tool/blood-version",timeout=10)
        if not exact_observation(obs,(FULL_COMPILER+"\n").encode(),b"",0):raise ValueError("exact Blood version mismatch")
        node=shutil.which("node")
        if not node:raise ValueError("verified Node unavailable")
        node=str(Path(node).resolve())
        obs=run([node,"--version"],probe_dir,b"",timeout=5,environment=runtime)
        good=exact_observation(obs,b"v24.24.0\n",b"",0)
        ledger.record("tool/node-version",raw_observation(obs),public_exact=good,public_status="matched" if good else "failed")
        if not good:raise ValueError("exact Node version mismatch")
        metas={m["fixture"]:m for m in plan["fixtures"]}
        count=0;invalid=0;ready=[]
        # Complete correctness for all fixtures before any telemetry.
        for fixture in fixtures:
            name=fixture["file"];meta=metas[name]
            local=child_dir(work,Path(name).stem)
            source=repo/meta["source_path"]
            raw,_=prepare.read_regular(source,4096)
            if sha(raw)!=meta["source_sha256"]:raise ValueError("authored source bytes changed")
            source_dir=child_dir(local,"source-cases")
            for i,(args,want) in enumerate(fixture["rows"]):
                source_case(run,node,fixture,raw,args,wire(want),source_dir,runtime,ledger,f"{name}/source/gold-{i}")
            old,new,key,_=MUTATIONS[name]
            if raw.count(old)!=1:raise ValueError("authored mutant identity changed")
            want=next(value for args,value in fixture["rows"] if tuple(args)==key)
            source_case(run,node,fixture,raw.replace(old,new),list(key),wire(want),source_dir,runtime,
                        ledger,f"{name}/source/mutant",mutant=True)
            migration(cli,source,fixture,meta,local,blood,ledger,wrong=True)
            artifact,digest,out=migration(cli,source,fixture,meta,local,blood,ledger)
            count+=len(fixture["rows"])
            invalid+=native_correctness(run,artifact,digest,fixture,local,runtime,ledger)
            driver,driver_sha=build_driver(run,blood,prepared,meta,local,compiler,ledger)
            ready.append((meta,local,{"cli":(artifact,digest),"driver":(driver,driver_sha)},out))
        if count!=607 or invalid!=54:raise ValueError("incomplete authored correctness coverage")
        ledger.record("correctness-complete",{"unique_source":count,"unique_native":count,"invalid_target":invalid},
                      public_exact=True)
        summaries=[]
        for meta,local,artifacts,out in ready:
            summaries.extend(observe_measurements(repo,meta,local,artifacts,ledger))
            for artifact,digest in artifacts.values():checked_binary(artifact,digest,work)
            assert_package(out,{"main.blood":meta["generated_sha256"],"package.blood":meta["package_sha256"]})
        if len(summaries)!=30:raise ValueError("incomplete native telemetry groups")
        # Profile one representative actual CLI artifact, after primary raw samples.
        for meta,local,artifacts,_ in ready:
            if meta["fixture"]=="sum_squares.ts":
                optional_profile(run,blood,meta,*artifacts["cli"],local,compiler,ledger)
        prepare.exact_tree(repo,npm_installed=True)
        summary={"status":"completed-native-baseline","source_cases":count,"native_cases":count,
                 "invalid_target_cases":invalid,"groups":summaries,
                 "claim":"baseline only; no optimization or speed ratio"}
        (work/"summary.json").write_bytes(json_bytes(summary)+b"\n")
        ledger.record("summary",summary,public_exact=True)
    except BaseException as error:
        if "experiment-failed" not in ledger.ids:
            ledger.record("experiment-failed",{"status":"incomplete","raw_attempts":len(ledger.ids),
                                                "failure_kind":type(error).__name__},
                          public_exact=True)
        raise
    finally:ledger.close()


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo",type=Path,required=True)
    ap.add_argument("--prepared",type=Path,required=True)
    ap.add_argument("--work",type=Path,required=True)
    ap.add_argument("--blood",type=Path,required=True)
    args=ap.parse_args()
    try:
        run_experiment(args.repo,args.prepared,args.work,args.blood)
    except KeyboardInterrupt:
        raise SystemExit("Native baseline interrupted; no completion claim")
    except Exception as error:
        # Exact raw attempts stay only in the ephemeral owned job ledger, not
        # a traceback carrying runner paths or untrusted diagnostic text.
        raise SystemExit(f"Native baseline incomplete ({type(error).__name__}); inspect structured evidence")
