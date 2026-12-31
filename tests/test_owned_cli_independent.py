"""Independent, precommitted stdout/stderr/status gold for local owned-state CLI."""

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
FIXTURES = ROOT / "tests" / "fixtures" / "owned"
EXAMPLES = ROOT / "examples" / "owned"
COMPILER = os.environ.get("BLOOD_ANYTHING_REAL_COMPILER")
BINARY = "migrant.exe" if os.name == "nt" else "migrant"
PROFILE = "python/owned-state-cli/v1"
GOLD_SHA = "63027ddb45ced5bb1cc58f17491cb15892f5027bd97929366b08bfa6f03a3714"

MUTATIONS = {
    # Release must overwrite the earlier review regardless of truthy values.
    "warehouse_positional.py": (
        'if release:\n        position = positions["crate"]\n        ident, title, policy = items[position]\n        items[position] = ident, title, 0',
        'if release:\n        position = positions["crate"]\n        ident, title, policy = items[position]\n        items[position] = ident, title, 1',
        ("1", "1", "1", "0"),
    ),
    "revision.py": ("print(old)", "print(level)", ("0", "0")),
    "empty_order.py": ('print("  @ %s" % title)', 'print("  ? %s" % title)', ("2",)),
    "once.py": ('"Ready"', '"Changed"', ()),
}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def fixtures():
    raw = (FIXTURES / "gold.json").read_bytes()
    if sha(raw) != GOLD_SHA:
        raise AssertionError("independent frozen owned CLI gold hash changed")
    return json.loads(raw)


def source_path(filename):
    directory = EXAMPLES if filename == "warehouse_positional.py" else FIXTURES
    return directory / filename


def observe(argv, cwd, source=b""):
    env = {"PATH": "", "LC_ALL": "C"}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    result = subprocess.run(argv, cwd=cwd, input=source, capture_output=True,
                            env=env, check=False, timeout=5)
    return result.stdout,result.stderr,result.returncode


def expected(row):
    return row[1].encode("ascii"),row[2].encode("ascii"),row[3]


def manifest_case(index,row):
    return {"id":f"case-{index}","argv":row[0],"expected":{
        "stdout":row[1],"stderr":row[2],"exit_code":row[3],
    }}


def migrate(source,output,manifest,argc,maximum,compiler=None):
    command=[sys.executable,"-B","-m","blood_anything","migrate",str(source),
             "--out",str(output),"--profile",PROFILE,"--arg-count",str(argc),
             "--max-arg-value",str(maximum),"--cases",str(manifest)]
    if compiler is not None:
        command.extend(["--blood",str(compiler)])
    return subprocess.run(command,cwd=ROOT,capture_output=True,check=False,timeout=120)


class IndependentOwnedCliTests(unittest.TestCase):
    def test_source_oracles_and_observable_mutations(self):
        programs=fixtures()
        self.assertEqual({f["file"] for f in programs},set(MUTATIONS))
        for fixture in programs:
            filename=fixture["file"]
            with self.subTest(program=filename), tempfile.TemporaryDirectory() as work:
                source=source_path(filename).read_bytes()
                rows=fixture["rows"]
                self.assertEqual(len({tuple(row[0]) for row in rows}),len(rows))
                for row in rows:
                    with self.subTest(argv=row[0]):
                        args=[sys.executable,"-I","-S","-B","-",*row[0]]
                        self.assertEqual(observe(args,work,source),expected(row))
                before,after,key=MUTATIONS[filename]
                self.assertEqual(source.count(before.encode("ascii")),1)
                row=next(row for row in rows if tuple(row[0])==key)
                changed=source.replace(before.encode("ascii"),after.encode("ascii"))
                args=[sys.executable,"-I","-S","-B","-",*row[0]]
                actual=observe(args,work,changed)
                self.assertEqual(actual[1],b"")
                self.assertNotEqual(actual,expected(row))

    @unittest.skipUnless(COMPILER, "real Blood compiler unavailable")
    def test_native_precommitted_gold_and_unseen_inputs(self):
        for fixture in fixtures():
            filename=fixture["file"]
            with self.subTest(program=filename), tempfile.TemporaryDirectory() as work:
                source=source_path(filename)
                root=Path(work)
                manifest=root/"declared.json"
                rows=fixture["rows"]
                indices=(0,len(rows)-1) if len(rows)>1 else (0,)
                manifest.write_text(json.dumps({"schema_version":1,
                    "cases":[manifest_case(index,rows[index]) for index in indices]}),encoding="utf-8")
                output=root/"out"
                migrated=migrate(source,output,manifest,fixture["argc"],fixture["maximum"],COMPILER)
                self.assertEqual(migrated.returncode,0,(migrated.stdout,migrated.stderr))
                receipt=json.loads((output/"receipt.json").read_bytes())
                self.assertEqual(receipt["status"],"verified")
                self.assertEqual(receipt["profile"],PROFILE)
                self.assertEqual(receipt["case_count"],len(indices))
                self.assertEqual(receipt["source_sha256"],sha(source.read_bytes()))
                self.assertEqual(receipt["observation"],"owned-state-cli-process/v1")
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
                        with self.subTest(argv=row[0]):
                            self.assertEqual(observe([str(binary),*row[0]],runtime),expected(row))
                argc=fixture["argc"]
                invalid=[["0"]*(argc+1)]
                if argc:
                    invalid.extend([[],[str(fixture["maximum"]+1)]+["0"]*(argc-1),
                                    ["-1"]+["0"]*(argc-1),["00000"]+["0"]*(argc-1)])
                for args in invalid:
                    with self.subTest(invalid=args):
                        self.assertEqual(observe([str(binary),*args],runtime),
                                         (b"",b"outside declared integer transport\n",126))
                self.assertEqual(sha(binary.read_bytes()),digest)

    def test_unsupported_source_is_rejected_before_source_observation(self):
        declarations={
            "alias": "def report(n):\n    rows = [(1, 'a', 0)]\n    alias = rows\n    alias[0] = (2, 'b', n)\n    return rows[0][2]\n",
            "unsafe-index": "def report(n):\n    rows = [(1, 'a', 0)]\n    rows[n] = (2, 'b', 0)\n    return 0\n",
            "mutating-loop": "def report(n):\n    rows = [(1, 'a', 0), (2, 'b', 0)]\n    for value in rows:\n        rows[0] = (2, 'x', n)\n    return 0\n",
            "stateful-helper": "def alter(rows):\n    rows[0] = (2, 'b', 0)\n    return 0\ndef report(n):\n    rows = [(1, 'a', 0)]\n    alter(rows)\n    return 0\n",
            "status": "def report(n):\n    return 126\n",
        }
        guard='\nif __name__ == "__main__":\n    sys.exit(report(int(sys.argv[1])))\n'
        invalid={label:("import sys\n\n"+body+guard).encode("ascii") for label,body in declarations.items()}
        invalid["codec"]=b"# coding: utf-7\n"+b'import sys\ndef report(n):\n    return 0\n'+guard.encode("ascii")
        for label,raw in invalid.items():
            with self.subTest(source=label), tempfile.TemporaryDirectory() as work:
                root=Path(work)
                source=root/"fixture.py"
                source.write_bytes(raw)
                output=root/"out"
                manifest=root/"cases.json"
                manifest.write_text(json.dumps({"schema_version":1,
                    "cases":[manifest_case(0,[["0"],"","",0])]}),encoding="utf-8")
                result=migrate(source,output,manifest,1,9)
                self.assertEqual(result.returncode,2,(result.stdout,result.stderr))
                receipt=json.loads((output/"receipt.json").read_bytes())
                self.assertEqual(receipt["status"],"unsupported")
                self.assertFalse(receipt["source_executed"])
                self.assertFalse(receipt["target_compiled"])
                self.assertFalse((output/BINARY).exists())
