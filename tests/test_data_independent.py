"""Public typed function differential cases independent of the emitter.

Only two of each program's frozen rows are supplied to migration. The
remaining rows exercise the exported native binary in a fresh directory.
This does not prove process isolation, arbitrary Python support, or speed.
"""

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
FIXTURES = ROOT / "tests" / "fixtures" / "data"
EXAMPLE = ROOT / "examples" / "data"
COMPILER = os.environ.get("BLOOD_ANYTHING_REAL_COMPILER")
BINARY = "migrant.exe" if os.name == "nt" else "migrant"
PROFILE = "python/bounded-data-function/v1"

MUTATIONS = {
    "inventory.py": ('format(mask, "b")[::-1]', 'format(mask, "b")', ("2",)),
    "zip_two.py": ("(a, b) for a, b", "(b, a) for a, b", ("2", "0")),
    "bits.py": ("spelling[::-1]", "spelling", ("2",)),
    "shape.py": ('return b if n else a', 'return a if n else b', ("1",)),
    "flag.py": ("True if items else False", "False if items else True", ("0",)),
    "empty_zip.py": ('["left", "right"]', '["right", "left"]', ("1",)),
}

# This oracle runs only our checked-in authored fixtures. It uses no project
# source adapter, parser, interpreter, or emitter to compare returned shapes.
ORACLE = """
import json,sys
def verify(shape, value):
    if shape == "i32":
        assert type(value) is int and -2**31 <= value < 2**31
    elif shape == "ascii":
        assert type(value) is str and all(32 <= ord(c) <= 126 for c in value)
    elif shape == "bool":
        assert type(value) is bool
    elif "tuple" in shape:
        assert type(value) is tuple and len(value) == len(shape["tuple"])
        for s,v in zip(shape["tuple"],value,strict=True): verify(s,v)
    elif "vector" in shape:
        assert type(value) is list
        for v in value: verify(shape["vector"],v)
    else:
        raise AssertionError(shape)
scope = {"__name__":"fixture"}
exec(compile(sys.stdin.buffer.read(),"<fixture>","exec"),scope)
shape = json.loads(sys.argv[1])
value = scope[sys.argv[2]](*[int(arg) for arg in sys.argv[3:]])
verify(shape,value)
print(json.dumps({"schema":shape,"value":value},separators=(",",":"),ensure_ascii=True))
"""


def cases():
    return json.loads((FIXTURES / "gold.json").read_text(encoding="utf-8"))


def source_path(filename):
    directory = EXAMPLE if filename == "inventory.py" else FIXTURES
    return directory / filename


def compact(data):
    return json.dumps(data, separators=(",", ":"), ensure_ascii=True)


def wire(fixture, row):
    return compact({"schema": fixture["schema"], "value": row[1]}) + "\n"


def manifest_case(fixture, index, row):
    return {"id": f"case-{index}", "argv": row[0],
            "expected": {"stdout": wire(fixture, row), "stderr": "", "exit_code": 0}}


def observe(argv, cwd, source=b""):
    env = {"PATH": "", "LC_ALL": "C"}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    result = subprocess.run(argv, cwd=cwd, input=source, capture_output=True,
                            env=env, check=False, timeout=5)
    return result.stdout, result.stderr, result.returncode


def source_observation(fixture, row, source, cwd):
    command = [sys.executable, "-I", "-S", "-B", "-c", ORACLE,
               compact(fixture["schema"]), fixture["function"], *row[0]]
    return observe(command, cwd, source)


def expected(fixture, row):
    return wire(fixture, row).encode("ascii"), b"", 0


def migrate(source, output, manifest, func, argc, maximum, compiler=None):
    command = [sys.executable, "-B", "-m", "blood_anything", "migrate", str(source),
               "--out", str(output), "--profile", PROFILE, "--function", func,
               "--arg-count", str(argc), "--max-arg-value", str(maximum),
               "--cases", str(manifest)]
    if compiler is not None:
        command.extend(["--blood", str(compiler)])
    return subprocess.run(command, cwd=ROOT, capture_output=True, check=False, timeout=120)


class IndependentDataTests(unittest.TestCase):
    def test_source_oracles_observable_mutations_and_shape(self):
        fixtures = cases()
        self.assertEqual({f["file"] for f in fixtures}, set(MUTATIONS))
        with tempfile.TemporaryDirectory() as work:
            for fixture in fixtures:
                filename = fixture["file"]
                source = source_path(filename).read_bytes()
                rows = fixture["rows"]
                self.assertEqual(len({tuple(row[0]) for row in rows}),len(rows))
                for row in rows:
                    with self.subTest(program=filename, argv=row[0]):
                        self.assertEqual(source_observation(fixture,row,source,work),expected(fixture,row))
                before, after, key = MUTATIONS[filename]
                self.assertEqual(source.count(before.encode("ascii")),1)
                row = next(r for r in rows if tuple(r[0]) == key)
                mutant = source.replace(before.encode("ascii"),after.encode("ascii"))
                self.assertNotEqual(source_observation(fixture,row,mutant,work),expected(fixture,row))
            # Tuple/list JSON payloads look identical; a real return type change
            # must fail independently of serialized element values.
            fixture = next(f for f in fixtures if f["file"]=="shape.py")
            row = fixture["rows"][0]
            original = source_path(fixture["file"]).read_bytes()
            mutant = original.replace(b"return b if n else a", b"return [b[0], b[1]] if n else [a[0], a[1]]")
            result = source_observation(fixture,row,mutant,work)
            self.assertNotEqual(result[2],0)
            self.assertIn(b"AssertionError", result[1])

    @unittest.skipUnless(COMPILER, "real Blood compiler unavailable")
    def test_native_precommitted_gold_and_unseen_inputs(self):
        for fixture in cases():
            filename = fixture["file"]
            with self.subTest(program=filename), tempfile.TemporaryDirectory() as work:
                source = source_path(filename)
                root = Path(work)
                manifest = root / "declared.json"
                rows = fixture["rows"]
                manifest.write_text(json.dumps({
                    "schema_version": 1,
                    "cases": [manifest_case(fixture,i,row) for i,row in enumerate(rows[:2])],
                }),encoding="utf-8")
                output = root / "out"
                migrated = migrate(source,output,manifest,fixture["function"],fixture["argc"],fixture["maximum"],COMPILER)
                self.assertEqual(migrated.returncode,0,(migrated.stdout,migrated.stderr))
                receipt = json.loads((output / "receipt.json").read_text(encoding="utf-8"))
                self.assertEqual(receipt["status"],"verified")
                self.assertEqual(receipt["case_count"],2)
                self.assertTrue(all(c["source_executed"] and c["native_executed"] for c in receipt["cases"]))
                self.assertIs(receipt["runtime_isolation_verified"],False)

                runtime = root / "runtime"
                runtime.mkdir()
                binary = Path(shutil.copy2(output / BINARY,runtime / BINARY))
                digest = hashlib.sha256(binary.read_bytes()).digest()
                self.assertEqual([binary],list(runtime.iterdir()))
                for row in rows[2:]:
                    with self.subTest(argv=row[0]):
                        self.assertEqual(observe([str(binary),*row[0]],runtime),expected(fixture,row))
                # Unsupported transport input must not yield a successful wire frame.
                rejected = (b"",b"outside declared integer transport\n",126)
                invalid = [[str(fixture["maximum"]+1)] + ["0"]*(fixture["argc"]-1),
                           ["-1"] + ["0"]*(fixture["argc"]-1),
                           ["00000"] + ["0"]*(fixture["argc"]-1),
                           [], ["0"]*(fixture["argc"]+1)]
                for args in invalid:
                    with self.subTest(invalid=args):
                        self.assertEqual(observe([str(binary),*args],runtime),rejected)
                self.assertEqual(hashlib.sha256(binary.read_bytes()).digest(),digest)

    def test_unsupported_source_is_rejected_before_source_observation(self):
        invalid = {
            "branch": b"def f(n):\n    return hidden(n) if n < 0 else 1\n",
            "effect": b"def f(n):\n    print(n)\n    return n\n",
            "codec": b"# coding: utf-7\ndef f(n):\n    return n\n",
            "unstable": b'def f(n):\n    return "one" if n else 1\n',
            "alias": b"def f(n):\n    a = [1]\n    alias = a\n    alias.append(2)\n    return a\n",
            "unguarded-max": b'def f(n):\n    items = [int(c) for c in format(n,"b") if int(c)]\n    return max(items)\n',
        }
        for label, raw in invalid.items():
            with self.subTest(source=label), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                source = root / "fixture.py"
                source.write_bytes(raw)
                output = root / "out"
                manifest = root / "cases.json"
                manifest.write_text(json.dumps({
                    "schema_version": 1,
                    "cases": [{"id":"a","argv":["1"],"expected":{
                        "stdout":'{"schema":"i32","value":1}\n',"stderr":"","exit_code":0
                    }}],
                }),encoding="utf-8")
                result = migrate(source,output,manifest,"f",1,9)
                self.assertEqual(result.returncode,2,(result.stdout,result.stderr))
                receipt = json.loads((output / "receipt.json").read_text(encoding="utf-8"))
                self.assertEqual(receipt["status"],"unsupported")
                self.assertFalse(receipt["source_executed"])
                self.assertFalse(receipt["target_compiled"])
                self.assertFalse((output / BINARY).exists())
