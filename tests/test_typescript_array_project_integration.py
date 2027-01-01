"""Static conformance on an immutable es-toolkit dependency closure.

Only the trusted local TypeScript parser is a subprocess. Input modules are
passed as data, never imported, evaluated, transpiled or executed. The Blood
emitter returns text; this suite never invokes Blood or a generated executable.
"""
import hashlib
import json
from pathlib import Path
import re
import shutil
import unittest

from blood_anything.blood_ts_array_project_emit import emit_blood_ts_array_project
from blood_anything.data_ir import (
    Call, Function, I32, Let, MembershipFilter, Program, Ref, StableDistinct,
    TsArrayDomain, VecConcat, VectorT,
)
from blood_anything.process_capture import run_captured
from blood_anything.typescript_array_project import ProjectFile, admit_ts_array_project
from blood_anything.typescript_source import node_environment

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "benchmarks" / "es-toolkit-array-project"
MANIFEST_SHA256 = "1fb6493918a433247b1216eb1bb87e1d36dcf4cb9d6531d5c55d17b27228f02a"
EMITTED_SHA256 = "9467d2764becc52326bec4916558fa463b18da909a7d948232d466efee71a17e"
DOMAIN = TsArrayDomain(2, 32, 9999)
SOURCE_PATHS = (
    "src/array/difference.ts",
    "src/array/intersection.ts",
    "src/array/union.ts",
    "src/array/uniq.ts",
    "src/array/xor.ts",
)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def verify(condition, message):
    if not condition:
        raise AssertionError(message)


def read_fixture(relative, maximum):
    """Read only regular, bounded files below the checked-in fixture root."""
    path = FIXTURE.joinpath(*relative.split("/"))
    verify(path.is_file() and not path.is_symlink(),
           "expected a regular, non-symlink fixture file: " + relative)
    verify(all(not (ROOT / item).is_symlink() for item in path.relative_to(ROOT).parents),
           "symlink in fixture path: " + relative)
    with path.open("rb") as stream:
        return stream.read(maximum + 1)


def verified_snapshot(manifest_raw, read):
    """Independent byte identity checking; no resolver or source loader."""
    verify(digest(manifest_raw) == MANIFEST_SHA256, "upstream manifest pin differs")
    manifest = json.loads(manifest_raw)
    verify(tuple(record["path"] for record in manifest["files"]) == ("LICENSE", *SOURCE_PATHS),
           "upstream fixture path inventory differs")
    sources = []
    for record in manifest["files"]:
        path = record["path"]
        raw = read(path, record["size"])
        verify(len(raw) == record["size"] and digest(raw) == record["sha256"],
               "upstream file identity differs: " + path)
        blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\x00" + raw).hexdigest()
        verify(blob == record["git_blob_sha1"], "upstream Git blob identity differs: " + path)
        if record["kind"] == "source":
            sources.append(ProjectFile(path, raw))
        else:
            verify(path == "LICENSE" and record["kind"] == "license",
                   "upstream license inventory differs")
    verify(len(sources) == 5 and sum(len(file.raw) for file in sources) == 4425,
           "upstream source closure identity differs")
    return tuple(sources)


def official_snapshot():
    return verified_snapshot(read_fixture("manifest.json", 16384), read_fixture)


def expected_program():
    v = VectorT(I32)
    a, b = Ref(0), Ref(1)
    return Program((
        Function((v, v), v, Let(b, MembershipFilter(a, Ref(2), False))),
        Function((v, v), v, Let(b, MembershipFilter(a, Ref(2), True))),
        Function((v, v), v, Call(3, (VecConcat(a, b),))),
        Function((v,), v, StableDistinct(a)),
        Function((v, v), v, Call(0, (Call(2, (a, b)), Call(1, (a, b))))),
    ), 4)


def authored_renamed_snapshot():
    """Different paths, identifiers, layout and arrow spelling, same typed DAG."""
    return tuple(ProjectFile("alt/math/" + path, raw) for path, raw in (
        ("a-minus.ts", b"""
// This is an independently authored synthetic fixture, not an upstream file.
export function subtract<Row>(left: readonly Row[], right: readonly Row[]): Row[] {
  const keys = new Set(right);
  return left.filter((value) => !keys.has(value));
}
"""),
        ("b-overlap.ts", b"""
export function shared<Row>(left: readonly Row[], right: readonly Row[]): Row[] {
  const keys = new Set(right);
  return left.filter((value) => { return keys.has(value); });
}
"""),
        ("c-join.ts", b"""
import { distinct } from "./d-unique.ts";
export function merge<Row>(left: readonly Row[], right: readonly Row[]): Row[] {
  return distinct(left.concat(right));
}
"""),
        ("d-unique.ts", b"""
export function distinct<Row>(source: readonly Row[]): Row[] {
  return Array.from(new Set(source));
}
"""),
        ("e-root.ts", b"""
import { shared } from "./b-overlap.ts";
import { merge } from "./c-join.ts";
import { subtract } from "./a-minus.ts";
// Only one direct pure expression is returned.
export function choose<Row>(left: readonly Row[], right: readonly Row[]): Row[] {
  return subtract(merge(left, right), shared(left, right));
}
"""),
    ))


class FixtureIdentityTests(unittest.TestCase):
    def test_exact_upstream_snapshot_has_unchanged_license_and_modules(self):
        files = official_snapshot()
        self.assertEqual(tuple(file.path for file in files), SOURCE_PATHS)
        self.assertEqual(len(files), 5)
        self.assertEqual(sum(len(file.raw) for file in files), 4425)

    def test_modified_manifest_and_each_file_cannot_redefine_the_snapshot(self):
        raw = read_fixture("manifest.json", 16384)
        with self.assertRaisesRegex(AssertionError, "manifest pin"):
            verified_snapshot(raw + b" ", read_fixture)
        for path in ("LICENSE", *SOURCE_PATHS):
            with self.subTest(path=path):
                def read(relative, maximum):
                    data = read_fixture(relative, maximum)
                    # Preserve length, exercise content integrity rather than size.
                    return bytes([data[0] ^ 1]) + data[1:] if relative == path else data

                with self.assertRaisesRegex(AssertionError, "file identity differs"):
                    verified_snapshot(raw, read)


class ArrayProjectStaticIntegrationTests(unittest.TestCase):
    def setUp(self):
        # Skip per test so the required-CI-ID gate can detect missing parser runs.
        node = shutil.which("node")
        trusted_parser = ROOT / "node_modules" / "typescript" / "lib" / "typescript.js"
        if node is None or not trusted_parser.is_file():
            raise unittest.SkipTest("local pinned TypeScript parser unavailable")
        self.node = str(Path(node).resolve())
        self.sidecar = ROOT / "blood_anything" / "typescript_array_project_frontend.mjs"
        self.environment = node_environment()
        version = run_captured([self.node, "--version"], ROOT, b"", 15, self.environment, 65536)
        verify(version.error is None and type(version.exit_code) is int and version.exit_code == 0
               and not version.stderr and re.fullmatch(rb"v24\.[0-9]{1,4}\.[0-9]{1,4}\n", version.stdout)
               and int(version.stdout.split(b".")[1]) >= 12,
               "static integration requires local Node 24.12+ within major 24")

    def parse(self, snapshots, entry, selector):
        observations = tuple(run_captured(
            [self.node, str(self.sidecar)], ROOT, file.raw, 15, self.environment, 65536
        ) for file in snapshots)
        return admit_ts_array_project(snapshots, observations, entry, selector, DOMAIN)

    def check_static_target(self, admitted):
        self.assertEqual(admitted.program, expected_program())
        certificate = admitted.certificate
        self.assertEqual(certificate.max_result_cells, 65)
        self.assertLessEqual(certificate.max_work, 17112)
        self.assertLessEqual(certificate.max_output_bytes, 358)
        self.assertLessEqual(certificate.max_materialized_cells, 2081)
        self.assertGreater(certificate.max_work, 0)
        self.assertGreater(certificate.max_output_bytes, 0)
        self.assertGreater(certificate.max_materialized_cells, 0)
        emitted = emit_blood_ts_array_project(admitted.program, DOMAIN).encode("ascii")
        self.assertEqual(len(emitted), 4541)
        self.assertEqual(digest(emitted), EMITTED_SHA256)
        self.assertNotIn(b"\r", emitted)
        self.assertTrue(emitted.endswith(b"\n"))

    def test_exact_es_toolkit_parser_binder_ir_and_static_blood_emission(self):
        snapshots = official_snapshot()
        admitted = self.parse(snapshots, "src/array/xor.ts", "xor")
        self.assertEqual(tuple((m.path, m.sha256) for m in admitted.modules),
                         tuple((file.path, digest(file.raw)) for file in snapshots))
        self.assertEqual(tuple((d.path, d.name, d.calls) for d in admitted.declarations), (
            ("src/array/difference.ts", "difference", ()),
            ("src/array/intersection.ts", "intersection", ()),
            ("src/array/union.ts", "union", (3,)),
            ("src/array/uniq.ts", "uniq", ()),
            ("src/array/xor.ts", "xor", (0, 2, 1)),
        ))
        self.assertEqual(sum(len(m.imports) for m in admitted.modules), 4)
        self.check_static_target(admitted)

    def test_renamed_authored_modules_produce_identical_static_program(self):
        snapshots = authored_renamed_snapshot()[::-1]
        admitted = self.parse(snapshots, "alt/math/e-root.ts", "choose")
        self.assertEqual(tuple(d.name for d in admitted.declarations),
                         ("subtract", "shared", "merge", "distinct", "choose"))
        self.check_static_target(admitted)
