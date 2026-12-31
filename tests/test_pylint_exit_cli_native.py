"""Finite valid-domain original CLI evidence on one exact reviewed module.

The full original source is executed only after the fixed source/license and
independent whole-module proof have all been verified. This is not arbitrary
external-code execution, sandbox verification, help/error parity, or a speed
comparison. Only the exact reviewed pinned original is exercised here.
"""

import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_pylint_exit_cli_static import (
    ROOT, BENCH, SOURCE, SOURCE_SHA, LICENSE_SHA, GOLD_SHA, INVENTORY, REACHABLE_CALLS,
    SEED_ARGV, load_gold, require, sha, verify_pinned_source,
)


PROFILE = "python/argparse-whole-cli/v1"
COMPILER = os.environ.get("BLOOD_ANYTHING_REAL_COMPILER")
BINARY = "migrant.exe" if os.name == "nt" else "migrant"
DOMAINS = ((0,63),)
PROJECTION_SHA = "4bcc37f76ee62ebff7ca0930e59e3e4338a520b530f3df5fd9b464eee6b6464a"
SELECTED = ("argparse", "sys", "exit_code_list", "decode", "get_messages", "get_exit_code",
            "handle_exit_code", "parse_args", "apply_enforcement_setting", "handle_cli_flags", "main")
CLI_SCHEMA = {"schema_version":1,"max_tokens":16,"duplicate_flags":"idempotent","option_matching":"exact",
              "positionals":[{"name":"pylint_exit_code","metavar":"PYLINTRC","help":"pylint return code"}],
              "flags":[{"dest":"error_fail","aliases":["-efail","--error-fail"],"help":"Fail on issued error messages"},
                       {"dest":"warn_fail","aliases":["-wfail","--warn-fail"],"help":"fail on issued warnings messages"},
                       {"dest":"refactor_fail","aliases":["-rfail","--refactor-fail"],"help":"fail on issued refactor messages"},
                       {"dest":"convention_fail","aliases":["-cfail","--convention-fail"],"help":"fail on issued convention messages"}]}
INVALID = ([],["-efail"],["64"],["-1"],["+0"],["00000"],[" 0"],["0 "],["٠"],[""],
           ["0","1"],["0","--"],["0","--error"],["0","--warn-fai"],["0","-efailwfail"],
           ["0","--error-fail=true"],["0","--unknown"],["0","-h"],["0","--help"],
           ["0"]+["-efail"]*16)


def project_reviewed_declarations(raw):
    """Independent physical-frame selection from the already pinned AST."""
    text=raw.decode("ascii")
    chunks=[]
    for node in ast.parse(text).body:
        if (type(node) is ast.Import or type(node) is ast.If or
                type(node) is ast.Assign and any(target.id=="exit_code_list" for target in node.targets) or
                type(node) is ast.FunctionDef and node.name in REACHABLE_CALLS):
            chunks.append(ast.get_source_segment(text,node).encode("ascii"))
    projection=b"\n\n".join(chunks)+b"\n"
    require(len(chunks)==12 and len(projection)==6611 and sha(projection)==PROJECTION_SHA,
            "independent exact projected declaration hash changed")
    return projection


def inventory_matches_pinned_bytes(raw, manifest, projection):
    require(manifest["root"]=="main" and manifest["owner"]=="exit_code_list" and
            manifest["parser_blueprint"]=="parse_args" and manifest["source_sha256"]==SOURCE_SHA,
            "wrong whole-module root/owner/parser or input pin")
    require(manifest["execution_snapshot"]=="original" and manifest["source_executed"] is False and
            manifest["analysis_projection_sha256"]==PROJECTION_SHA and
            manifest["analysis_projection_separator"]=="LF",
            "proof inventory confused projected analysis and source execution")
    selected=[]; chunks=[]; cursor=0; declarations=[]
    spans=manifest["spans"]
    require(len(spans)==34,"exact original full-byte inventory count changed")
    for span in spans:
        start,end=span["byte_start"],span["byte_end"]
        require(start==cursor and start<end<=len(raw),"missing, overlapping, or out-of-range byte span")
        require(sha(raw[start:end])==span["sha256"],"physical inventory span digest mismatch")
        cursor=end
        if span["kind"]!="trivia":
            declarations.append(span)
        if span["selected"]:
            selected.extend(span["names"])
            chunks.append(raw[start:end])
    require(cursor==len(raw) and len(declarations)==len(INVENTORY),"incomplete original initializer/function inventory")
    require(tuple(selected)==SELECTED and len(chunks)==12 and b"\n".join(chunks)==projection,
            "selected analysis bytes differ from independently pinned expected declarations")
    unused={tuple(span["names"]) for span in declarations if span["kind"]=="function" and not span["selected"]}
    require(unused=={("show_workings",),("test",)},"unselected declaration scope changed")


def preflight(raw,license_raw):
    # The external-source authorization applies only this exact source/owner,
    # exact valid integer + flag domain, and exact independent projection.
    verify_pinned_source(raw,license_raw)
    projection=project_reviewed_declarations(raw)
    from blood_anything.python_whole_schema import parse_whole_schema
    from blood_anything.whole_schema_proof import verify_whole_schema
    from blood_anything.cli_schema import schema_record
    primary=parse_whole_schema(raw,DOMAINS)
    manifest=primary.manifest()
    require(primary.module.analysis_projection==projection,"primary projected source differs from independent pin")
    inventory_matches_pinned_bytes(raw,manifest,projection)
    require(verify_whole_schema(raw,projection,manifest,DOMAINS)==(primary.program,primary.schema),
            "independent whole-module proof disagrees")
    require(schema_record(primary.schema)==CLI_SCHEMA,"literal valid-domain parser differs")
    return manifest


def expected(row):
    return row["stdout"].encode("ascii"),row["stderr"].encode("ascii"),row["exit_code"]


def as_record(observation):
    stdout,stderr,status=observation
    return {"stdout":stdout.decode("ascii"),"stderr":stderr.decode("ascii"),"exit_code":status}


def observe(argv,cwd):
    env={"PATH":"","LC_ALL":"C"}
    if os.name=="nt":
        env["SystemRoot"]=os.environ["SystemRoot"]
    result=subprocess.run(argv,cwd=cwd,input=b"",env=env,capture_output=True,check=False,timeout=5)
    return result.stdout,result.stderr,result.returncode


def seed_manifest(rows):
    selected=[next(row for row in rows if tuple(row["argv"])==key) for key in SEED_ARGV]
    return {"schema_version":1,"cases":[{"id":row["id"],"argv":row["argv"],
            "expected":{key:row[key] for key in ("stdout","stderr","exit_code")}} for row in selected]}


def write_json(path,value):
    path.write_text(json.dumps(value,ensure_ascii=True,sort_keys=True,indent=2)+"\n",encoding="ascii")


def write_records(path,rows):
    path.write_text("".join(json.dumps(row,ensure_ascii=True,sort_keys=True,separators=(",",":"))+"\n" for row in rows),encoding="ascii")


class PylintExitCliNativeTests(unittest.TestCase):
    # An explicit replay can set this to a fresh scratch directory to retain
    # the exact tested evidence. Ordinary test runs emit no persistent artifacts.
    evidence_dir = None

    def test_production_preflight_exact_original_projection_and_inventory(self):
        manifest=preflight(SOURCE.read_bytes(),(BENCH/"LICENSE").read_bytes())
        self.assertEqual(len(manifest["spans"]),34)
        self.assertEqual(manifest["analysis_projection_sha256"],PROJECTION_SHA)

    @unittest.skipUnless(COMPILER,"real Blood compiler unavailable")
    def test_native_full_original_valid_domain_against_independent_gold(self):
        raw=SOURCE.read_bytes()
        original_manifest=preflight(raw,(BENCH/"LICENSE").read_bytes())
        rows=load_gold()
        seeds=seed_manifest(rows)
        seed_ids={row["id"] for row in seeds["cases"]}
        self.assertEqual(len(seed_ids),4)
        with tempfile.TemporaryDirectory() as work:
            scratch=Path(work)
            # Run only this exact reviewed original byte snapshot. The analysis
            # projection is not a program executed by either oracle process.
            snapshot=scratch/"reviewed.py"
            snapshot.write_bytes(raw)
            self.assertEqual(sha(snapshot.read_bytes()),SOURCE_SHA)
            seed=scratch/"seed.json"
            write_json(seed,seeds)
            output=scratch/"out"
            command=[sys.executable,"-B","-m","blood_anything","migrate",str(snapshot),
                     "--profile", PROFILE,"--arg-count","1","--max-arg-value","63",
                     "--cases",str(seed),"--out",str(output),"--blood",str(COMPILER)]
            migrated=subprocess.run(command,cwd=ROOT,capture_output=True,check=False,timeout=150)
            self.assertEqual(migrated.returncode,0,(migrated.stdout,migrated.stderr))
            receipt=json.loads((output/"receipt.json").read_bytes())
            self.assertEqual(receipt["status"],"verified")
            self.assertEqual(receipt["profile"],PROFILE)
            self.assertEqual(receipt["source_sha256"],SOURCE_SHA)
            self.assertEqual(receipt["observation"],"argparse-whole-cli-process/v1")
            self.assertEqual(receipt["source_executed_scope"],"exact-original-file-valid-domain")
            self.assertEqual(receipt["analysis_projection_sha256"],PROJECTION_SHA)
            self.assertIs(receipt["module_initialized"],True)
            self.assertIs(receipt["runtime_isolation_verified"],False)
            self.assertEqual(receipt["cli_schema"],CLI_SCHEMA)
            self.assertEqual(receipt["case_count"],4)
            self.assertEqual([row["id"] for row in receipt["cases"]],[row["id"] for row in seeds["cases"]])
            self.assertTrue(all(c["status"]=="verified" and c["source_executed"] and c["native_executed"] and not c["mismatches"]
                                for c in receipt["cases"]))
            manifest_bytes=(output/"module.json").read_bytes()
            self.assertEqual(sha(manifest_bytes),receipt["module_inventory_sha256"])
            self.assertEqual(json.loads(manifest_bytes),original_manifest)
            inventory_matches_pinned_bytes(raw,json.loads(manifest_bytes),project_reviewed_declarations(raw))
            runtime=scratch/"runtime"
            runtime.mkdir()
            binary=Path(shutil.copy2(output/BINARY,runtime/BINARY))
            digest=sha(binary.read_bytes())
            self.assertEqual(digest,receipt["binary_sha256"])
            self.assertEqual(list(runtime.iterdir()),[binary])
            records=[]
            for row in rows:
                with self.subTest(id=row["id"],argv=row["argv"]):
                    # No other application modules or credentials are provided.
                    # This is not a claim of OS/network sandboxing.
                    with tempfile.TemporaryDirectory(dir=scratch) as fresh:
                        actual=observe([sys.executable,"-I","-S","-B",str(snapshot),*row["argv"]],fresh)
                    native=observe([str(binary),*row["argv"]],runtime)
                    self.assertEqual(actual,expected(row))
                    self.assertEqual(native,expected(row))
                    records.append({"id":row["id"],"argv":row["argv"],"declared":row["id"] in seed_ids,
                                    "expected":as_record(expected(row)),"source":as_record(actual),"native":as_record(native)})
            refused=[]
            for args in INVALID:
                with self.subTest(invalid=args):
                    native=observe([str(binary),*args],runtime)
                    self.assertEqual(native,(b"",b"outside declared argparse transport\n",126))
                    refused.append({"argv":args,"native":as_record(native),"source_executed":False})
            self.assertEqual(sha(binary.read_bytes()),digest)
            self.assertEqual(sha(snapshot.read_bytes()),SOURCE_SHA)
            self.assertEqual(sha(SOURCE.read_bytes()),SOURCE_SHA)
            self.assertEqual(len(records),1042)
            self.assertEqual(len(refused),len(INVALID))
            if self.evidence_dir is not None:
                # Explicit replay only; data files, never executable artifacts.
                archive=Path(self.evidence_dir)
                archive.mkdir(mode=0o700,exist_ok=False)
                for src in (seed,output/"receipt.json",output/"module.json"):
                    shutil.copy2(src,archive/src.name)
                write_records(archive/"observations.jsonl",records)
                write_records(archive/"native-refusals.jsonl",refused)
                write_json(archive/"summary.json",{
                    "profile":PROFILE,"source_sha256":SOURCE_SHA,"license_sha256":LICENSE_SHA,
                    "analysis_projection_sha256":PROJECTION_SHA,"module_inventory_sha256":sha(manifest_bytes),
                    "gold_sha256":GOLD_SHA,"binary_sha256":digest,"compiler_version":receipt["compiler_version"],
                    "domain":{"positionals":[[0,63]],"flags":CLI_SCHEMA["flags"],"max_tokens":16},
                    "canonical":1024,"alias_order_duplicate_spelling":18,"matched":len(records),
                    "declared":len(seed_ids),"undeclared":len(records)-len(seed_ids),"native_only_refusals":len(refused),
                    "source_execution":"exact-original-file-valid-domain","runtime_isolation_verified":False,
                    "performance_claim":False})
                files=sorted(archive.iterdir())
                (archive/"manifest.sha256").write_text("".join(sha(path.read_bytes())+"  "+path.name+"\n" for path in files),encoding="ascii")
