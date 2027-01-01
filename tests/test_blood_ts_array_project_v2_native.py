"""Native-only V2 conformance: pinned parser input, independent gold, two targets.

Source modules are passed as data to the local parser, not executed. The
authored generic plans must equal the actual admitted plans and emit the same
pinned Blood bytes. Only those generated targets are compiled and run.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
import unittest

from blood_anything.blood_ts_array_project_v2_emit import emit_blood_ts_array_project_v2
from blood_anything.data_ir import TsArrayDomain
from blood_anything.process_capture import run_captured
from blood_anything.process_environment import blood_compiler_environment, runtime_environment
from blood_anything.typescript_array_project import ProjectFile, admit_ts_array_project_v2
from blood_anything.typescript_source import node_environment

from test_blood_ts_array_project_v2_emit import subset_plan, without_plan
from test_typescript_array_project_v2_integration import (
    HELDOUT, INVALID, MODE, OFFICIAL, ROOT, SCHEMA, SELECTED,
    independent_expected, official_snapshot, transport,
)

COMPILER = os.environ.get("BLOOD_ANYTHING_REAL_COMPILER")
DOMAIN = TsArrayDomain(2, 32, 9999)
VERSION = b"blood 0.0.28 (#de7e0ab5, store vintage #b6a0044a)"
PACKAGE = b'Package { name: "migrant", version: "0.1.0", entry: "migrant.main" }\n'
SOURCE_PINS = {
    "without": (3058, "c42676c7d143ebbac0df27c16300fbd5705ea514351f9c11257cbedd6093ae47"),
    "isSubset": (2821, "76e83097a192f695879ce49c9efd9278f368447180245fd58a983536741a9210"),
}
AUTHORED = {"without": without_plan, "isSubset": subset_plan}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def wire(selector, expected):
    if selector == "isSubset":
        if type(expected) is not bool:
            raise ValueError("fixed boolean gold must be exact bool")
        schema, value = "bool", expected
    elif selector == "without":
        if type(expected) is not tuple or any(type(x) is not int for x in expected):
            raise ValueError("fixed vector gold must contain exact integers")
        schema, value = {"vector": "i32"}, expected
    else:
        raise ValueError("unknown fixture selector")
    return (json.dumps({"schema": schema, "value": value}, separators=(",", ":"),
                       ensure_ascii=True) + "\n").encode("ascii")


def diagnostic(stage, observation):
    # All callers set stage from a fixed literal; never echo raw channels or paths.
    return (stage, observation.exit_code, observation.error is not None,
            len(observation.stdout), digest(observation.stdout),
            len(observation.stderr), digest(observation.stderr))


@unittest.skipUnless(COMPILER, "real Blood compiler unavailable")
class ArrayProjectV2NativeTests(unittest.TestCase):
    def remaining(self, cap):
        seconds = int(self.deadline - time.monotonic())
        self.assertGreaterEqual(seconds, 1, "V2 native gate deadline exhausted")
        return min(cap, seconds)

    def compiler(self, root, stage, *args, quiet=False):
        result = run_captured([str(Path(COMPILER).resolve()), *args], root,
                              b"", self.remaining(60), blood_compiler_environment(), 65536)
        self.assertTrue(result.error is None and type(result.exit_code) is int
                        and result.exit_code == 0 and (not quiet or not result.stderr),
                        diagnostic(stage, result))
        return result

    def observe(self, target, root, argv, expected):
        result = run_captured([str(target), *argv], root, b"", self.remaining(5),
                              runtime_environment(), 65536)
        self.assertTrue(result.error is None and type(result.exit_code) is int
                        and (result.exit_code, result.stdout, result.stderr) == expected,
                        diagnostic("target", result))

    def source(self, selector):
        node = shutil.which("node")
        parser = ROOT / "node_modules" / "typescript" / "lib" / "typescript.js"
        self.assertTrue(node is not None and parser.is_file(),
                        "V2 native gate requires pinned local TypeScript parser")
        node = str(Path(node).resolve())
        environment = node_environment()
        version = run_captured([node, "--version"], ROOT, b"", self.remaining(5), environment, 65536)
        self.assertTrue(version.error is None and type(version.exit_code) is int
                        and version.exit_code == 0 and not version.stderr
                        and re.fullmatch(rb"v24\.[0-9]{1,4}\.[0-9]{1,4}\n", version.stdout)
                        and int(version.stdout.split(b".")[1]) >= 12,
                        diagnostic("node-version", version))
        raw = official_snapshot()
        files = tuple(ProjectFile(path, raw[path]) for path in SELECTED[selector])
        sidecar = ROOT / "blood_anything" / "typescript_array_project_v2_frontend.mjs"
        replies = tuple(run_captured([node, str(sidecar)], ROOT, file.raw,
                                     self.remaining(15), environment, 65536) for file in files)
        # Exact byte/protocol/correspondence checks reside in the reviewed binder.
        admitted = admit_ts_array_project_v2(
            files, replies, "src", SELECTED[selector][-1], selector, DOMAIN)
        self.assertEqual(admitted.profile, "typescript/bounded-array-project/v2")
        self.assertEqual(admitted.domain, DOMAIN)
        self.assertEqual(admitted.invocation, MODE[selector])
        self.assertEqual(admitted.result_schema, SCHEMA[selector])
        self.assertEqual(admitted.program, AUTHORED[selector]())
        emitted = emit_blood_ts_array_project_v2(admitted.program, DOMAIN).encode("ascii")
        independent = emit_blood_ts_array_project_v2(AUTHORED[selector](), DOMAIN).encode("ascii")
        self.assertEqual(emitted, independent)
        self.assertEqual((len(emitted), digest(emitted)), SOURCE_PINS[selector])
        return emitted

    def test_native_selected_roots_match_official_and_independent_typed_gold(self):
        self.deadline = time.monotonic() + 180
        valid = invalid = 0
        for selector in ("without", "isSubset"):
            with self.subTest(root=selector), tempfile.TemporaryDirectory() as work:
                source = self.source(selector)
                root = Path(work)
                (root / "package.blood").write_bytes(PACKAGE)
                (root / "main.blood").write_bytes(source)
                version = self.compiler(root, "version", "--version")
                self.assertTrue((version.stdout.strip(), version.stderr) == (VERSION, b""),
                                diagnostic("version", version))
                self.compiler(root, "check", "check", "main.blood", "--offline", quiet=True)
                self.compiler(root, "lint", "lint", "main.blood", quiet=True)
                target = root / ("migrant.exe" if os.name == "nt" else "migrant")
                self.compiler(root, "build", "build", "migrant.main", "-o", str(target), "--offline")
                self.assertTrue(target.is_file() and not target.is_symlink())
                for name, line, left, right, expected in OFFICIAL:
                    if name != selector:
                        continue
                    with self.subTest(official_assertion_line=line):
                        self.assertEqual(wire(selector, independent_expected(selector, left, right)),
                                         wire(selector, expected))
                        self.observe(target, root, transport(left, right),
                                     (0, wire(selector, expected), b""))
                        valid += 1
                for index, (left, right) in enumerate(HELDOUT):
                    with self.subTest(heldout=index):
                        expected = independent_expected(selector, left, right)
                        self.observe(target, root, transport(left, right),
                                     (0, wire(selector, expected), b""))
                        valid += 1
                if selector == "without":
                    argv = ("0003", "0001", "2", "0001", "0000")
                    expected = (1, 2, 1)
                else:
                    argv = ("0001", "0001", "0002", "0001", "1")
                    expected = True
                self.observe(target, root, argv, (0, wire(selector, expected), b""))
                valid += 1
                for index, argv in enumerate(INVALID):
                    with self.subTest(invalid=index):
                        self.observe(target, root, argv,
                                     (126, b"", b"outside declared array-project transport\n"))
                        invalid += 1
                self.assertEqual((root / "main.blood").read_bytes(), source)
                self.assertEqual((root / "package.blood").read_bytes(), PACKAGE)
        self.assertEqual((valid, invalid), (32, 36))
