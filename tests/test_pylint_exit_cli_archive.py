"""Data-only integrity gate for the finite valid-domain original CLI evidence."""

import hashlib
import json
from pathlib import Path
import unittest

from test_pylint_exit_cli_static import (
    BENCH, SOURCE, SOURCE_SHA, LICENSE_SHA, GOLD_SHA, INVENTORY, SEED_ARGV,
    load_gold, verify_pinned_source,
)
from test_pylint_exit_cli_native import CLI_SCHEMA, INVALID, PROFILE, PROJECTION_SHA, SELECTED


MANIFEST_SHA = "8e2224e900e642de8fe9f071ebdf575942023c0ff2677175f445da649bcffd43"
PAYLOADS = {
    "module.json":"41af881d2f86a5f194e2f00861535d507e9846c73cb929f77eb5a3cf6d7c7812",
    "native-refusals.jsonl":"7f59119654db0ef31d0028b400b321a16a6d6abd3b7ba41d64cb410bb16b3e34",
    "observations.jsonl":"e00bc8bcb1314a97722f1b708ed28e59cbd9f4e4c3267b85f6345ba0c6dae779",
    "receipt.json":"e51d589a7bd6d0ab58c0b37a0ca8ad35f793748193d815ea7175f4f530aaa2e0",
    "seed.json":"b9b96b909aaaa160eebcfbc340a99de918f31a3c4a7ec9cdd74f1b4a64dddf29",
    "summary.json":"390df8be9de2830db573e853f9d6f37207bd5e46c93a858cee30bee95e2249dd",
}
BINARY_SHA = "b506b356536db28c75e71aa3378dd2885b078569094a988db375561ff38ebd9c"
COMPILER_VERSION = "blood 0.0.28 (#de7e0ab5, store vintage #b6a0044a)"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def output(row):
    return {key:row[key] for key in ("stdout","stderr","exit_code")}


class PylintExitCliArchiveTests(unittest.TestCase):
    # The same data-only check can inspect the exact approved scratch archive
    # before publication. Ordinary discovery uses the canonical evidence tree.
    archive_dir = BENCH / "cli-evidence"

    def test_archived_whole_cli_evidence_exact_and_complete(self):
        archive = Path(self.archive_dir)
        manifest = (archive / "manifest.sha256").read_bytes()
        self.assertEqual(sha(manifest),MANIFEST_SHA)
        listed={}
        for line in manifest.decode("ascii").splitlines():
            digest,name=line.split("  ",1)
            self.assertIn(name,PAYLOADS)
            self.assertNotIn(name,listed)
            self.assertRegex(digest,r"^[0-9a-f]{64}$")
            listed[name]=digest
        self.assertEqual(listed,PAYLOADS)
        entries=list(archive.iterdir())
        self.assertTrue(all(path.is_file() and not path.is_symlink() for path in entries))
        self.assertEqual({path.name for path in entries},set(PAYLOADS)|{"manifest.sha256"})
        data={name:(archive/name).read_bytes() for name in PAYLOADS}
        for name,raw in data.items():
            self.assertEqual(sha(raw),PAYLOADS[name])
            raw.decode("ascii")  # The archive has no executable/binary payloads.

        original=SOURCE.read_bytes()
        verify_pinned_source(original,(BENCH/"LICENSE").read_bytes())
        offsets=(0,)+tuple(index+1 for index,byte in enumerate(original) if byte==10)
        inventory=json.loads(data["module.json"])
        self.assertEqual(inventory["schema_version"],1)
        self.assertEqual(inventory["root"],"main")
        self.assertEqual(inventory["owner"],"exit_code_list")
        self.assertEqual(inventory["parser_blueprint"],"parse_args")
        self.assertEqual(inventory["source_sha256"],SOURCE_SHA)
        self.assertEqual(inventory["analysis_projection_sha256"],PROJECTION_SHA)
        self.assertEqual(inventory["analysis_projection_separator"],"LF")
        self.assertEqual(inventory["execution_snapshot"],"original")
        self.assertIs(inventory["source_executed"],False)
        cursor=0; chosen=[]; names=[]; declarations=[]
        self.assertEqual(len(inventory["spans"]),34)
        for span in inventory["spans"]:
            start,end=span["byte_start"],span["byte_end"]
            self.assertEqual(start,cursor)
            self.assertGreater(end,start)
            self.assertLessEqual(end,len(original))
            self.assertEqual(start,offsets[span["start_line"]-1])
            self.assertEqual(end,offsets[span["end_line"]])
            self.assertEqual(sha(original[start:end]),span["sha256"])
            self.assertIs(type(span["selected"]),bool)
            cursor=end
            if span["kind"]!="trivia":
                declarations.append(span)
            if span["selected"]:
                chosen.append(original[start:end])
                names.extend(span["names"])
        self.assertEqual(cursor,len(original))
        self.assertEqual(len(declarations),len(INVENTORY))
        self.assertEqual(tuple(names),SELECTED)
        self.assertEqual(len(chosen),12)
        self.assertEqual(sha(b"\n".join(chosen)),PROJECTION_SHA)
        self.assertEqual({tuple(s["names"]) for s in declarations if s["kind"]=="function" and not s["selected"]},
                         {("show_workings",),("test",)})

        gold=load_gold()
        seeds=[next(row for row in gold if tuple(row["argv"])==key) for key in SEED_ARGV]
        expected_seed={"schema_version":1,"cases":[{"id":row["id"],"argv":row["argv"],"expected":output(row)}
                                                    for row in seeds]}
        self.assertEqual(json.loads(data["seed.json"]),expected_seed)
        seed_ids=[row["id"] for row in seeds]
        receipt=json.loads(data["receipt.json"])
        for key,value in {
            "profile":PROFILE,"status":"verified","schema_version":2,"source_sha256":SOURCE_SHA,
            "observation":"argparse-whole-cli-process/v1","source_executed_scope":"exact-original-file-valid-domain",
            "analysis_projection_sha256":PROJECTION_SHA,"module_inventory_sha256":sha(data["module.json"]),
            "cases_manifest_sha256":sha(data["seed.json"]),"cli_schema":CLI_SCHEMA,
            "compiler_version":COMPILER_VERSION,"binary_sha256":BINARY_SHA,"case_count":4,"mismatches":[],
            "target_source_sha256":"993ef6753a93424e18706f5fcaf265355a649581ae1e52e2af5fe9b5569a683e",
            "target_manifest_sha256":"21e3d18b0585c61c61ae0e05d059677c60c79d310cdda09e6bef398e0918ae79",
        }.items():
            self.assertEqual(receipt[key],value)
        for flag in ("module_initialized","source_executed","native_executed","target_compiled"):
            self.assertIs(receipt[flag],True)
        self.assertIs(receipt["runtime_isolation_verified"],False)
        self.assertEqual(receipt["static_bounds"],{"arg_count":1,"flag_count":4,"max_arg_value":63,
            "max_output_bytes":510,"max_result_cells":513,"max_tokens":16,"max_work":44287})
        self.assertEqual([case["id"] for case in receipt["cases"]],seed_ids)
        for case in receipt["cases"]:
            self.assertEqual(case["status"],"verified")
            self.assertIs(case["source_executed"],True)
            self.assertIs(case["native_executed"],True)
            self.assertEqual(case["mismatches"],[])
        summary=json.loads(data["summary.json"])
        self.assertEqual(summary,{
            "profile":PROFILE,"source_sha256":SOURCE_SHA,"license_sha256":LICENSE_SHA,
            "analysis_projection_sha256":PROJECTION_SHA,"module_inventory_sha256":sha(data["module.json"]),
            "gold_sha256":GOLD_SHA,"binary_sha256":BINARY_SHA,"compiler_version":COMPILER_VERSION,
            "domain":{"positionals":[[0,63]],"flags":CLI_SCHEMA["flags"],"max_tokens":16},
            "canonical":1024,"alias_order_duplicate_spelling":18,"matched":1042,"declared":4,"undeclared":1038,
            "native_only_refusals":20,"source_execution":"exact-original-file-valid-domain",
            "runtime_isolation_verified":False,"performance_claim":False})

        seen=[json.loads(line) for line in data["observations.jsonl"].splitlines()]
        self.assertEqual(len(seen),1042)
        for actual,expected in zip(seen,gold,strict=True):
            with self.subTest(id=expected["id"]):
                triple=output(expected)
                self.assertEqual(actual,{"id":expected["id"],"argv":expected["argv"],
                    "declared":expected["id"] in seed_ids,"expected":triple,"source":triple,"native":triple})
                self.assertIs(type(actual["declared"]),bool)
        self.assertEqual(sum(row["declared"] for row in seen),4)
        self.assertEqual(sum(row["expected"]["exit_code"] for row in seen[:1024]),943)
        self.assertEqual(sum(row["expected"]["exit_code"] for row in seen[1024:]),15)
        refused=[json.loads(line) for line in data["native-refusals.jsonl"].splitlines()]
        self.assertEqual(len(refused),20)
        self.assertEqual([row["argv"] for row in refused],list(INVALID))
        self.assertEqual(refused,[{"argv":argv,"native":{"stdout":"","stderr":"outside declared argparse transport\n",
                                                           "exit_code":126},"source_executed":False} for argv in INVALID])
        self.assertTrue(all(row["source_executed"] is False for row in refused))
