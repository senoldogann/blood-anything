"""Frozen independent stdout/stderr/status gold for authored argparse CLI fixtures.

Only local synthetic sources authored for this test are executed. The valid
transport domain is intentionally smaller than arbitrary CPython argparse.
"""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "argparse"
EXAMPLES = ROOT / "examples" / "argparse"
COMPILER = os.environ.get("BLOOD_ANYTHING_REAL_COMPILER")
BINARY = "migrant.exe" if os.name == "nt" else "migrant"
PROFILE = "python/argparse-state-cli/v1"
PROGRAMS = (
    (EXAMPLES / "warehouse.py", 63, 1042,
     "5ed9a4c14978c6ba6d1c4e95510e6ef0fbd008ba2cbfb52f5ab98598fc1c1217",
     "823929ba481dc2c93e7bb4504aee9961e0662ac0c92f9ae253461652a94738d1",
     {"name":"mask","metavar":"MASK","help":"inventory bits"},
     (("review", "-r", "--review", "review crate"),
      ("release", "-p", "--release", "release crate"),
      ("inspect", "-i", "--inspect", "inspect note"),
      ("clear", "-c", "--clear", "clear remaining item"))),
    (FIXTURES / "quota.py", 3, 44,
     "31ea019a300f74f90aef47f5f5954c357c46053e3226a7b2e91bb9c45091c0f9",
     "5487a54594681906cb30a0630b000a2b6e1ec4bb2c9c5112c3953883b251a19a",
     {"name":"slot","metavar":"SLOT","help":"slot index"},
     (("grant", "-g", "--grant", "increase quota"),
      ("zero", "-z", "--zero", "reset quota"),
      ("verify", "-v", "--verify", "add verification unit"))),
)
MUTATIONS = {
    "warehouse.py": (
        ('alter("crate", 0)', 'alter("crate", 1)', ("--release", "--review", "1")),
        ('alter("return", 0)', 'alter("return", 1)', ("0032", "--clear")),
        ('format(mask, "b")[::-1]', 'format(mask, "b")', ("32",)),
        ('print("  ! %s" % name)', 'print(" ! %s" % name)', ("4",)),
    ),
    "quota.py": (
        ("old + amount", "old + amount + 1", ("0", "--grant")),
        ("return old", "return old + amount", ("1", "--grant")),
        ("wipe(options.slot)", "wipe(0)", ("3", "--zero")),
        ("return score", "return 0", ("0",)),
    ),
}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def load_gold(program):
    source, _, count, gold_hash, source_hash, _, _ = program
    raw = (FIXTURES / (source.stem + "-gold.jsonl")).read_bytes()
    if sha(raw) != gold_hash or sha(source.read_bytes()) != source_hash:
        raise AssertionError("frozen authored source or independent gold hash changed")
    rows = [json.loads(line) for line in raw.splitlines()]
    if len(rows) != count or len({tuple(row["argv"]) for row in rows}) != count:
        raise AssertionError("frozen independent gold cardinality changed")
    return rows


def observe(argv, cwd, source=b""):
    env = {"PATH":"", "LC_ALL":"C"}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    result = subprocess.run(argv, cwd=cwd, input=source, capture_output=True,
                            env=env, check=False, timeout=5)
    return result.stdout, result.stderr, result.returncode


def expected(row):
    return row["stdout"].encode("ascii"), row["stderr"].encode("ascii"), row["exit_code"]


def run_concurrently(function,items):
    # Every item still gets exactly the same fresh-process invocation as
    # the serial loop; only wall-clock overlap changes. pool.map returns
    # results in input order, so assertions/subTests match the serial run.
    workers=min(8,os.cpu_count() or 1,len(items))
    if workers<=1:
        return [function(item) for item in items]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(function,items))


def manifest_case(index, row):
    return {"id":f"case-{index}","argv":row["argv"],"expected":{
        key:row[key] for key in ("stdout","stderr","exit_code")}}


def migrate(source, output, manifest, maximum, compiler=None):
    command=[sys.executable,"-B","-m","blood_anything","migrate",str(source),
             "--out",str(output),"--profile",PROFILE,"--arg-count","1",
             "--max-arg-value",str(maximum),"--cases",str(manifest)]
    if compiler is not None:
        command.extend(["--blood",str(compiler)])
    return subprocess.run(command,cwd=ROOT,capture_output=True,check=False,timeout=120)


def source_schema(position, flags):
    return {"schema_version":1,"max_tokens":16,"positionals":[position],
            "flags":[{"dest":name,"aliases":[short,long],"help":help_text}
                     for name,short,long,help_text in flags],
            "duplicate_flags":"idempotent","option_matching":"exact"}


class IndependentArgparseStateTests(unittest.TestCase):
    def test_source_oracles_and_observable_mutations(self):
        for program in PROGRAMS:
            source = program[0]
            rows = load_gold(program)
            with self.subTest(program=source.name), tempfile.TemporaryDirectory() as work:
                def run_row(row):
                    args=[sys.executable,"-I","-S","-B",str(source),*row["argv"]]
                    return observe(args,work)
                for row,actual in zip(rows,run_concurrently(run_row,rows),strict=True):
                    with self.subTest(argv=row["argv"]):
                        self.assertEqual(actual,expected(row))
                raw=source.read_bytes()
                for original,replacement,key in MUTATIONS[source.name]:
                    with self.subTest(mutation=original):
                        before,after=original.encode("ascii"),replacement.encode("ascii")
                        self.assertEqual(raw.count(before),1)
                        row=next(row for row in rows if tuple(row["argv"])==key)
                        args=[sys.executable,"-I","-S","-B","-",*key]
                        actual=observe(args,work,raw.replace(before,after))
                        self.assertEqual(actual[1],b"")
                        self.assertNotEqual(actual,expected(row))

    @unittest.skipUnless(COMPILER, "real Blood compiler unavailable")
    def test_native_precommitted_gold_and_unseen_inputs(self):
        for program in PROGRAMS:
            source,maximum,_,_,_,position,flags=program
            rows=load_gold(program)
            with self.subTest(program=source.name), tempfile.TemporaryDirectory() as work:
                root=Path(work)
                manifest=root/"declared.json"
                indices=(0,len(rows)-1)
                manifest.write_text(json.dumps({"schema_version":1,
                    "cases":[manifest_case(index,rows[index]) for index in indices]}),encoding="utf-8")
                output=root/"out"
                result=migrate(source,output,manifest,maximum,COMPILER)
                self.assertEqual(result.returncode,0,(result.stdout,result.stderr))
                receipt=json.loads((output/"receipt.json").read_bytes())
                self.assertEqual(receipt["status"],"verified")
                self.assertEqual(receipt["profile"],PROFILE)
                self.assertEqual(receipt["observation"],"argparse-state-cli-process/v1")
                self.assertEqual(receipt["case_count"],len(indices))
                self.assertEqual(receipt["source_sha256"],sha(source.read_bytes()))
                self.assertEqual(receipt["cli_schema"],source_schema(position,flags))
                self.assertEqual([c["id"] for c in receipt["cases"]],[f"case-{i}" for i in indices])
                self.assertTrue(all(c["status"]=="verified" and c["source_executed"]
                                    and c["native_executed"] and not c["mismatches"]
                                    for c in receipt["cases"]))
                self.assertIs(receipt["runtime_isolation_verified"],False)
                runtime=root/"runtime"
                runtime.mkdir()
                binary=Path(shutil.copy2(output/BINARY,runtime/BINARY))
                digest=sha(binary.read_bytes())
                self.assertEqual(digest,receipt["binary_sha256"])
                self.assertEqual([binary],list(runtime.iterdir()))
                for index,row in enumerate(rows):
                    if index not in indices:
                        with self.subTest(argv=row["argv"]):
                            self.assertEqual(observe([str(binary),*row["argv"]],runtime),expected(row))
                short,long=flags[0][1:3]
                invalid=[[],[short],[str(maximum+1)], ["0","1"],["-1"],["+0"],[" 0"],
                         ["00000"],["٠"],[""],["0","--unknown"],["0","--help"],["0","-h"],
                         ["0","--"],["0",short+flags[1][1][1:]], ["0",long[:-1]],
                         ["0",long+"=true"],["0"]+[short]*16]
                for args in invalid:
                    with self.subTest(invalid=args):
                        self.assertEqual(observe([str(binary),*args],runtime),
                                         (b"",b"outside declared argparse transport\n",126))
                self.assertEqual(sha(binary.read_bytes()),digest)

    def test_unsupported_source_is_rejected_before_source_observation(self):
        quota=PROGRAMS[1][0].read_bytes()
        mutations={
            "alternate-codec":(b'import argparse',b'# coding: utf-7\nimport argparse'),
            "custom-default":(b'action="store_true", help="increase quota"',b'action="store_true", default=True, help="increase quota"'),
            "alias-collision":(b'"-z", "--zero"',b'"-g", "--zero"'),
            "parser-argv":(b'p.parse_args()',b'p.parse_args([])'),
            "namespace-mutation":(b'    revise(options)',b'    options.grant = True\n    revise(options)'),
            "state-alias":(b'    slots[index] = ident, label, old + amount',b'    alias = slots\n    alias[index] = ident, label, old + amount'),
            "unproved-index":(b'    slots[index] = ident, label, old + amount',b'    slots[index + 4] = ident, label, old + amount'),
            "nested-effect":(b'        previous = bump(options.slot, 2)\n        print(previous)',b'        print(bump(options.slot, 2))'),
            "unknown-effect":(b'    print("adjust")',b'    print("adjust")\n    open("unplanned", "w")'),
        }
        for label,(before,after) in mutations.items():
            with self.subTest(source=label), tempfile.TemporaryDirectory() as work:
                # Codec cookie must be on the first or second physical line.
                if label=="alternate-codec":
                    raw=b"# coding: utf-7\n"+quota
                else:
                    self.assertEqual(quota.count(before),1)
                    raw=quota.replace(before,after)
                root=Path(work)
                source=root/"fixture.py"
                source.write_bytes(raw)
                manifest=root/"cases.json"
                manifest.write_text(json.dumps({"schema_version":1,"cases":[
                    manifest_case(0,load_gold(PROGRAMS[1])[0])]}),encoding="utf-8")
                output=root/"out"
                result=migrate(source,output,manifest,3)
                self.assertEqual(result.returncode,2,(result.stdout,result.stderr))
                receipt=json.loads((output/"receipt.json").read_bytes())
                self.assertEqual(receipt["status"],"unsupported")
                self.assertFalse(receipt["source_executed"])
                self.assertFalse(receipt["target_compiled"])
                self.assertFalse((output/BINARY).exists())
