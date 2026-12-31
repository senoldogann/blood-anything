"""Independent finite-domain oracle for the real selected pylint-exit closures."""

import ast
import hashlib
from itertools import product
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "benchmarks" / "pylint-exit"
SOURCE = BENCH / "pylint_exit.py"
SOURCE_SHA = "0ca1cbd0fd287a5cc93f425835f02e70e2dd10c2d3a200e96f8d9986587e8d71"
LICENSE_SHA = "8180820a55420f040fa2524461cc9f7b816f23683514b808e08c0f50dfd8d487"
PROFILE = "python/declared-function-closure/v1"
COMPILER = os.environ.get("BLOOD_ANYTHING_REAL_COMPILER")
BINARY = "migrant.exe" if os.name == "nt" else "migrant"
ROOTS = {
    "decode": {"vector": {"tuple": ["i32", "ascii", "i32"]}},
    "get_messages": {"vector": "ascii"},
    "get_exit_code": "i32",
}
GOLD_SHA = {
    "decode": "8b0d7e496659c632f95c793841161a1aa7c39b63aaa788e6f998e92e83b3ae09",
    "get_messages": "e788bbe5757af5b0f5da7169ec24e9901432bd2ff5f9ee87878216c20fd23ff6",
    "get_exit_code": "f3ad61f82c0535f48f9810b203104aac1c7da6464b65c21790b9b60b68252bb3",
}
LABELS = ("fatal message issued", "error message issued", "warning message issued",
          "refactor message issued", "convention message issued", "usage error")
# Explicit independently reviewed spans of the fixed upstream source.
SPANS = {
    "exit_code_list": (15, 22, "6257df2d2cf2240839b7be46af4aa5c93fa8487a6ebd639d49b74ef6ec71218c"),
    "decode": (25, 43, "8376caca3d848b00824b48c6d1ede078ab34e0e1d94a4c2c5fca40c8c383c920"),
    "get_messages": (46, 64, "0b04d0da454a7d209bb285783796452f5e5817e81580cc4cf0720746899e296e"),
    "get_exit_code": (67, 91, "6e4f865250fb9bc4dadb9737d5ad8778d702557af4e1d03132f3349430e288d6"),
}


CLOSURE_SHA = {
    "decode": "85056983b3045002ac6e72c4e8048d55a5bc28a6c0d593ec0570d5db1c378193",
    "get_messages": "0167876a0664edc3f4dace814a375beae44682f2eb3d6296a03f728cfd4e3d55",
    "get_exit_code": "653832456ba6be1a380c60288301f078f9a2867fac9c7634168abe92451c68c9",
}

ORACLE = """
import json,sys
def verify(shape, value):
    if shape == "i32":
        assert type(value) is int and -2**31 <= value < 2**31
    elif shape == "ascii":
        assert type(value) is str and all(32 <= ord(c) <= 126 for c in value)
    elif "tuple" in shape:
        assert type(value) is tuple and len(value) == len(shape["tuple"])
        for s,v in zip(shape["tuple"],value,strict=True): verify(s,v)
    elif "vector" in shape:
        assert type(value) is list
        for v in value: verify(shape["vector"],v)
    else:
        raise AssertionError(shape)
scope = {"__name__":"reviewed_declared_closure"}
exec(compile(sys.stdin.buffer.read(),"<reviewed-declaration>","exec"),scope)
shape = json.loads(sys.argv[1])
value = scope[sys.argv[2]](int(sys.argv[3]))
verify(shape,value)
print(json.dumps({"schema":shape,"value":value},separators=(",",":"),ensure_ascii=True))
"""


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def compact(data):
    return json.dumps(data,separators=(",",":"),ensure_ascii=True)


def values():
    """Enumerate sets over weights rather than reimplementing format/zip/decode."""
    result = {}
    for bits in product((False, True), repeat=6):
        indices = [i for i in range(6) if bits[i]]
        mask = sum(2**i for i in indices)
        result[mask] = {
            "decode": [[2**i,LABELS[i],int(i in {0,5})] for i in indices],
            "get_messages": [LABELS[i] for i in indices],
            "get_exit_code": int(bits[0] or bits[5]),
        }
    return result


def reviewed_spans(raw):
    text = raw.decode("ascii")
    found = {}
    for node in ast.parse(text).body:
        if type(node) is ast.FunctionDef:
            name = node.name
        elif (type(node) is ast.Assign and len(node.targets)==1
              and type(node.targets[0]) is ast.Name):
            name = node.targets[0].id
        else:
            continue
        if name in SPANS:
            source = ast.get_source_segment(text,node).encode("ascii")
            if name in found:
                raise AssertionError(f"duplicate span {name}")
            found[name] = (node.lineno,node.end_lineno,source)
    return found


def observe(command, cwd, source=b""):
    env = {"PATH": "", "LC_ALL": "C"}
    if os.name=="nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    result = subprocess.run(command,cwd=cwd,input=source,capture_output=True,
                            env=env,check=False,timeout=5)
    return result.stdout,result.stderr,result.returncode


class PylintExitIndependentTests(unittest.TestCase):
    def test_pinned_source_and_independent_frozen_values(self):
        raw = SOURCE.read_bytes()
        self.assertEqual(sha(raw),SOURCE_SHA)
        self.assertEqual(sha((BENCH/"LICENSE").read_bytes()),LICENSE_SHA)
        spans = reviewed_spans(raw)
        self.assertEqual(set(spans),set(SPANS))
        for name,(first,last,blob) in spans.items():
            self.assertEqual((first,last,sha(blob)),SPANS[name])
        oracle = values()
        self.assertEqual(set(oracle),set(range(64)))
        self.assertEqual(sum(r["get_exit_code"] for r in oracle.values()),48)
        for name,schema in ROOTS.items():
            raw_gold = (BENCH/f"{name}-all64.json").read_bytes()
            self.assertEqual(sha(raw_gold),GOLD_SHA[name])
            manifest = json.loads(raw_gold)
            self.assertEqual(manifest["schema_version"],1)
            rows = manifest["cases"]
            self.assertEqual(len(rows),64)
            for mask,row in enumerate(rows):
                expected = compact({"schema":schema,"value":oracle[mask][name]})+"\n"
                self.assertEqual(row,{"id":f"mask-{mask:02d}", "argv":[str(mask)],
                                      "expected":{"stdout":expected,"stderr":"","exit_code":0}})
            self.assertEqual(len({tuple(row["argv"]) for row in rows}),64)

    @unittest.skipUnless(COMPILER, "real Blood compiler unavailable")
    def test_native_all_masks_against_independent_reviewed_closure(self):
        # The original complete module is bytes and AST only. For the source
        # oracle below, feed exactly the reviewed selected declarations,
        # verify their hashes and AST, and use no external app/module imports.
        raw = SOURCE.read_bytes()
        self.assertEqual(sha(raw),SOURCE_SHA)
        spans = reviewed_spans(raw)
        self.assertEqual(set(spans),set(SPANS))
        for n,(first,last,blob) in spans.items():
            self.assertEqual((first,last,sha(blob)),SPANS[n])
        from blood_anything.closure_proof import verify_python_closure
        from blood_anything.python_closure import extract_python_closure

        for name,schema in ROOTS.items():
            with self.subTest(root=name), tempfile.TemporaryDirectory() as work:
                # The exact audited allowlist must also be checked before the
                # CLI can observe source, not only after its receipt exists.
                names = ["exit_code_list","decode"] if name=="decode" else ["exit_code_list","decode",name]
                reviewed = b"\n\n".join(spans[n][2] for n in names)+b"\n"
                self.assertEqual(sha(reviewed),CLOSURE_SHA[name])
                plan = extract_python_closure(raw,name,((0,63),))
                self.assertEqual(plan.source,reviewed)
                self.assertEqual(verify_python_closure(raw,reviewed,plan.manifest(),((0,63),),function=name),
                                 plan.program)
                scratch=Path(work)
                full_manifest = (BENCH/f"{name}-all64.json").read_bytes()
                self.assertEqual(sha(full_manifest),GOLD_SHA[name])
                cases = json.loads(full_manifest)["cases"]
                seed = scratch/"seed.json"
                seed.write_text(json.dumps({"schema_version":1,"cases":[cases[0],cases[-1]]}))
                output = scratch/"out"
                command = [sys.executable,"-B","-m","blood_anything","migrate",str(SOURCE),
                           "--profile",PROFILE,"--function",name,"--arg-count","1",
                           "--max-arg-value","63","--cases",str(seed),"--out",str(output),
                           "--blood",str(COMPILER)]
                migrated = subprocess.run(command,cwd=ROOT,capture_output=True,check=False,timeout=120)
                self.assertEqual(migrated.returncode,0,(migrated.stdout,migrated.stderr))
                receipt = json.loads((output/"receipt.json").read_bytes())
                self.assertEqual(receipt["status"],"verified")
                self.assertEqual(receipt["source_sha256"],SOURCE_SHA)
                self.assertEqual(receipt["observation"],"declared-function-closure-result/v1")
                self.assertIs(receipt["module_initialized"],False)
                self.assertEqual(receipt["source_executed_scope"],"selected-declarations-only")
                self.assertIs(receipt["runtime_isolation_verified"],False)
                self.assertEqual(receipt["result_schema"],schema)
                self.assertEqual(receipt["function"],name)
                self.assertEqual(receipt["case_count"],2)
                self.assertTrue(all(c["source_executed"] and c["native_executed"] for c in receipt["cases"]))
                closure=(output/"closure.py").read_bytes()
                self.assertEqual(sha(closure),receipt["declared_closure_sha256"])
                expected_names = ["exit_code_list","decode"] if name=="decode" else ["exit_code_list","decode",name]
                # Check that every top-level declaration is one of exactly the
                # expected spans, byte-for-byte; no module import, metadata,
                # main guard or unrelated function can reach execution.
                expected_bytes = [spans[n][2] for n in expected_names]
                self.assertEqual(closure,b"\n\n".join(expected_bytes)+b"\n")
                self.assertEqual(sha(closure),CLOSURE_SHA[name])
                proof_bytes=(output/"closure.json").read_bytes()
                self.assertEqual(sha(proof_bytes),receipt["closure_manifest_sha256"])
                proof=json.loads(proof_bytes)
                self.assertEqual(proof["root"],name)
                self.assertEqual(proof["source_sha256"],SOURCE_SHA)
                self.assertEqual(proof["extracted_sha256"],CLOSURE_SHA[name])
                self.assertIs(proof["module_initialized"],False)
                # Prove the complete module inventory records each byte once,
                # then verify selected span ordering and content independently.
                cursor, chosen, names = 0, [], []
                for item in proof["spans"]:
                    start,end=item["byte_start"],item["byte_end"]
                    self.assertEqual(start,cursor)
                    self.assertGreater(end,start)
                    self.assertLessEqual(end,len(raw))
                    self.assertEqual(sha(raw[start:end]),item["sha256"])
                    cursor=end
                    if item["selected"]:
                        chosen.append(raw[start:end])
                        names.extend(item["names"])
                self.assertEqual(cursor,len(raw))
                self.assertEqual(names,expected_names)
                self.assertEqual(b"\n".join(chosen),closure)
                nodes = ast.parse(closure.decode("ascii")).body
                self.assertEqual([ast.get_source_segment(closure.decode("ascii"),node).encode("ascii")
                                  for node in nodes],expected_bytes)

                runtime=scratch/"runtime"
                runtime.mkdir()
                binary=Path(shutil.copy2(output/BINARY,runtime/BINARY))
                digest=sha(binary.read_bytes())
                # A fresh working directory and clean environment for every
                # original selected closure and native observation. No original
                # source module is available as an imported Python file there.
                for row in cases:
                    with self.subTest(mask=row["argv"][0]):
                        expected=(row["expected"]["stdout"].encode("ascii"),b"",0)
                        with tempfile.TemporaryDirectory(dir=scratch) as src_cwd:
                            actual=observe([sys.executable,"-I","-S","-B","-c",ORACLE,
                                            compact(schema),name,*row["argv"]],src_cwd,closure)
                        self.assertEqual(actual,expected)
                        self.assertEqual(observe([str(binary),*row["argv"]],runtime),expected)
                for spelling,index in (("0000",0),("0063",63)):
                    expected=(cases[index]["expected"]["stdout"].encode("ascii"),b"",0)
                    self.assertEqual(observe([str(binary),spelling],runtime),expected)
                for args in (["64"],["-1"],["00000"],[],["0","0"]):
                    self.assertEqual(observe([str(binary),*args],runtime),
                                     (b"",b"outside declared integer transport\n",126))
                self.assertEqual(sha(binary.read_bytes()),digest)
