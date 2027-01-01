"""Pinned es-toolkit v2 source identity and static selected-root conformance.

The upstream test assertions are read as evidence, not executed. Only the
trusted TypeScript parser subprocess receives source bytes as data. These
tests exercise the lowered IR predictor; they never evaluate the original
TypeScript modules or compile/run a Blood executable.
"""
import hashlib
import json
from pathlib import Path
import re
import shutil
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = {
    "v1": ROOT / "benchmarks" / "es-toolkit-array-project",
    "v2": ROOT / "benchmarks" / "es-toolkit-array-project-v2",
}
V1_MANIFEST_SHA256 = "1fb6493918a433247b1216eb1bb87e1d36dcf4cb9d6531d5c55d17b27228f02a"
V2_MANIFEST_SHA256 = "74ee4c590c2d3080f12fdd32bdec4d9006b38254645e53a85e7bc78be4f52793"
V1_PATHS = (
    "LICENSE",
    "src/array/difference.ts",
    "src/array/intersection.ts",
    "src/array/union.ts",
    "src/array/uniq.ts",
    "src/array/xor.ts",
)
V2_PATHS = ("src/array/isSubset.ts", "src/array/without.ts")
SELECTED = {
    "isSubset": ("src/array/difference.ts", "src/array/isSubset.ts"),
    "without": ("src/array/difference.ts", "src/array/without.ts"),
}
MODE = {"isSubset": "vectors", "without": "vector-rest-i32"}
SCHEMA = {"isSubset": '"bool"', "without": '{"vector":"i32"}'}

# Exactly six statically read in-domain assertions, keyed by source spec line.
# For without, the right vector represents the source rest arguments, not a
# second array argument to the TypeScript function.
OFFICIAL = (
    ("without", 6, (), (1, 2, 3), ()),
    ("without", 10, (1, 2, 3), (), (1, 2, 3)),
    ("without", 14, (1, 2, 3, 4, 5), (2, 4), (1, 3, 5)),
    ("without", 19, (1, 2, 3), (4, 5), (1, 2, 3)),
    ("isSubset", 11, (1, 2, 3, 4), (1, 3), True),
    ("isSubset", 13, (1, 2, 3, 4), (1, 5), False),
)
# Authored outside the tiny exhaustive alphabet/length domain: boundaries,
# duplicates, distinct order, an absent member, and length 32 on either side.
HELDOUT = (
    ((0,) * 32, ()),
    ((), (9999,)),
    ((9999,), ()),
    ((0, 9999, 0, 4, 9999, 3), (9999, 9999, 2)),
    ((0, 4, 0), (0, 4, 0)),
    ((5,), (5, 5, 5)),
    ((5, 5, 5), (5,)),
    (tuple(range(32)), (31, 0)),
    (tuple(range(32)), tuple(range(32))),
    (tuple(range(32)), tuple(range(31)) + (9999,)),
    ((9999,) * 32, (9999,) * 32),
    ((9999, 0) * 16, (0, 9999) * 16),
)
INVALID = (
    (), ("0",), ("0", "0", "0"), ("1", "3"), ("0", "1"),
    ("33", "0"), ("0", "33"), ("-1", "0"), ("+1", "0"),
    ("1", "10000", "0"), ("1", "-0", "0"), ("1", "1.0", "0"),
    ("1", "１", "0"), ("1", "00000", "0"), ("0", "00000"),
    ("0", "1", ""), ("0", "1", " "),
    ("32",) + ("0",) * 31 + ("0",),
)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def read_fixture(storage, relative, maximum):
    allowed = {"v1": V1_PATHS + ("manifest.json",),
               "v2": V2_PATHS + ("manifest.json",)}
    require(storage in allowed and relative in allowed[storage],
            "non-fixture path requested")
    path = FIXTURES[storage].joinpath(*relative.split("/"))
    require(path.is_file() and not path.is_symlink(),
            "expected regular fixture: " + relative)
    require(all(not (ROOT / p).is_symlink()
                for p in path.relative_to(ROOT).parents),
            "symlink in fixture path: " + relative)
    with path.open("rb") as stream:
        return stream.read(maximum + 1)


def verified_v2_snapshot(v1_raw, v2_raw, read):
    """Fixed inventory plus both immutable manifests and source/license bytes."""
    require(digest(v1_raw) == V1_MANIFEST_SHA256, "historical manifest pin differs")
    require(digest(v2_raw) == V2_MANIFEST_SHA256, "v2 manifest pin differs")
    prior, current = json.loads(v1_raw), json.loads(v2_raw)
    require(current["prior_snapshot"] == {
        "fixture": "v1", "manifest_sha256": V1_MANIFEST_SHA256
    }, "historical manifest reference differs")
    require(tuple(x["path"] for x in prior["files"]) == V1_PATHS,
            "historical inventory differs")
    historical = [dict((k, v) for k, v in x.items() if k != "fixture")
                  for x in current["files"] if x["fixture"] == "v1"]
    require(historical == prior["files"], "historical record changed")
    new_paths = tuple(x["path"] for x in current["files"] if x["fixture"] == "v2")
    require(new_paths == V2_PATHS, "v2 path inventory differs")
    require(tuple(x["path"] for x in current["files"]) == tuple(sorted(V1_PATHS + V2_PATHS)),
            "combined inventory differs")
    roots = current["selected_roots"]
    require({x["selector"]: tuple(x["closure"]) for x in roots} == SELECTED,
            "selected-root closure differs")
    require({x["selector"]: x["transport"] for x in roots} == MODE,
            "selected-root transport differs")
    require({x["selector"]: json.dumps(x["result_schema"], separators=(",", ":"))
             for x in roots} == SCHEMA, "selected-root schema differs")
    require(tuple((x["path"], tuple(x["admitted_assertion_lines"]))
                  for x in current["source_test_provenance"]) == (
                     ("src/array/isSubset.spec.ts", (11, 13)),
                     ("src/array/without.spec.ts", (6, 10, 14, 19)),
                  ), "upstream assertion provenance differs")
    sources = {}
    for rec in current["files"]:
        storage, path = rec["fixture"], rec["path"]
        raw = read(storage, path, rec["size"])
        blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\x00" + raw).hexdigest()
        require(len(raw) == rec["size"] and digest(raw) == rec["sha256"]
                and blob == rec["git_blob_sha1"], "file identity differs: " + path)
        if rec["kind"] == "source":
            sources[path] = raw
        else:
            require((storage, path, rec["kind"]) == ("v1", "LICENSE", "license"),
                    "license reference differs")
    require(len(sources) == 7 and sum(map(len, sources.values())) == 6191,
            "combined source inventory differs")
    return sources


def official_snapshot():
    return verified_v2_snapshot(read_fixture("v1", "manifest.json", 16384),
                                read_fixture("v2", "manifest.json", 16384),
                                read_fixture)


def transport(left, right):
    return tuple(map(str, (len(left), *left, len(right), *right)))


def independent_expected(selector, left, right):
    # Independent nested equality oracle, with order and duplicates retained.
    if selector == "without":
        return tuple(v for v in left if all(v != excluded for excluded in right))
    if selector == "isSubset":
        return all(any(member == available for available in left) for member in right)
    raise ValueError("unknown fixture selector")


class V2FixtureIdentityTests(unittest.TestCase):
    def test_exact_v2_sources_reuse_historical_license_and_modules(self):
        sources = official_snapshot()
        self.assertEqual(tuple(sources), tuple(sorted(V1_PATHS[1:] + V2_PATHS)))
        self.assertEqual(len(sources), 7)
        self.assertEqual(sum(len(sources[x]) for x in V2_PATHS), 1766)

    def test_manifest_and_each_file_identity_cannot_be_redefined(self):
        prior = read_fixture("v1", "manifest.json", 16384)
        current = read_fixture("v2", "manifest.json", 16384)
        with self.assertRaisesRegex(AssertionError, "historical manifest pin"):
            verified_v2_snapshot(prior + b" ", current, read_fixture)
        with self.assertRaisesRegex(AssertionError, "v2 manifest pin"):
            verified_v2_snapshot(prior, current + b" ", read_fixture)
        for storage, paths in (("v1", V1_PATHS), ("v2", V2_PATHS)):
            for path in paths:
                with self.subTest(storage=storage, path=path):
                    def read(bucket, relative, maximum):
                        value = read_fixture(bucket, relative, maximum)
                        if (bucket, relative) == (storage, path):
                            return bytes((value[0] ^ 1,)) + value[1:]
                        return value

                    with self.assertRaisesRegex(AssertionError, "file identity differs"):
                        verified_v2_snapshot(prior, current, read)


class V2SelectedRootStaticTests(unittest.TestCase):
    def setUp(self):
        from blood_anything.data_ir import TsArrayDomain
        from blood_anything.process_capture import run_captured
        from blood_anything.typescript_source import node_environment

        node = shutil.which("node")
        parser = ROOT / "node_modules" / "typescript" / "lib" / "typescript.js"
        if node is None or not parser.is_file():
            raise unittest.SkipTest("local pinned TypeScript parser unavailable")
        self.node = str(Path(node).resolve())
        self.sidecar = ROOT / "blood_anything" / "typescript_array_project_v2_frontend.mjs"
        self.environment = node_environment()
        self.domain = TsArrayDomain(2, 32, 9999)
        version = run_captured([self.node, "--version"], ROOT, b"", 15,
                               self.environment, 65536)
        require(version.error is None and type(version.exit_code) is int
                and version.exit_code == 0 and not version.stderr
                and re.fullmatch(rb"v24\.[0-9]{1,4}\.[0-9]{1,4}\n", version.stdout)
                and int(version.stdout.split(b".")[1]) >= 12,
                "static integration requires local Node 24.12+ within major 24")

    def parse(self, selector):
        from blood_anything.process_capture import run_captured
        from blood_anything.typescript_array_project import ProjectFile, admit_ts_array_project_v2

        raw = official_snapshot()
        files = tuple(ProjectFile(path, raw[path]) for path in SELECTED[selector])
        observed = tuple(run_captured([self.node, str(self.sidecar)], ROOT, file.raw,
                                     15, self.environment, 65536) for file in files)
        admitted = admit_ts_array_project_v2(
            files, observed, "src", SELECTED[selector][-1], selector, self.domain)
        self.assertEqual(admitted.project_root, "src")
        self.assertEqual(admitted.invocation, MODE[selector])
        self.assertEqual(admitted.result_schema, SCHEMA[selector])
        self.assertEqual(tuple((m.path, m.sha256) for m in admitted.modules),
                         tuple((file.path, digest(file.raw)) for file in files))
        self.assertEqual(tuple((d.path, d.name, d.calls) for d in admitted.declarations), (
            (SELECTED[selector][0], "difference", ()),
            (SELECTED[selector][1], selector, (0,)),
        ))
        self.assertEqual(tuple(len(m.imports) for m in admitted.modules), (0, 1))
        self.assertEqual(admitted.modules[1].imports[0].target_path, SELECTED[selector][0])
        return admitted

    def observe(self, admitted, selector, argv, expected):
        from blood_anything.ts_array_project_v2_ir import predict_ts_array_project_v2

        value = predict_ts_array_project_v2(admitted.program, self.domain, argv)
        if selector == "isSubset":
            self.assertIs(type(value), bool)
            self.assertIs(value, expected)
        else:
            self.assertIs(type(value), list)
            self.assertTrue(all(type(item) is int for item in value))
            self.assertEqual(value, list(expected))

    def test_exact_without_rest_root_static_official_and_heldout_predictions(self):
        admitted = self.parse("without")
        for selector, line, left, right, expected in OFFICIAL:
            if selector == "without":
                with self.subTest(upstream_assertion_line=line):
                    self.assertEqual(independent_expected(selector, left, right), expected)
                    self.observe(admitted, selector, transport(left, right), expected)
        for index, (left, right) in enumerate(HELDOUT):
            with self.subTest(heldout=index):
                self.observe(admitted, "without", transport(left, right),
                             independent_expected("without", left, right))
        # The zero rest count means no scalar exclusions, not an array argument.
        self.observe(admitted, "without", ("0003", "0001", "2", "0001", "0000"), (1, 2, 1))

    def test_exact_is_subset_boolean_root_static_official_and_heldout_predictions(self):
        admitted = self.parse("isSubset")
        for selector, line, left, right, expected in OFFICIAL:
            if selector == "isSubset":
                with self.subTest(upstream_assertion_line=line):
                    self.assertIs(independent_expected(selector, left, right), expected)
                    self.observe(admitted, selector, transport(left, right), expected)
        for index, (left, right) in enumerate(HELDOUT):
            with self.subTest(heldout=index):
                self.observe(admitted, "isSubset", transport(left, right),
                             independent_expected("isSubset", left, right))
        self.observe(admitted, "isSubset", ("0001", "0001", "0002", "0001", "1"), True)

    def test_selected_roots_refuse_malformed_transport_before_prediction(self):
        from blood_anything.data_ir import Unsupported
        from blood_anything.ts_array_project_v2_ir import predict_ts_array_project_v2

        for selector in SELECTED:
            admitted = self.parse(selector)
            for index, argv in enumerate(INVALID):
                with self.subTest(selector=selector, invalid=index):
                    with self.assertRaises(Unsupported):
                        predict_ts_array_project_v2(admitted.program, self.domain, argv)
