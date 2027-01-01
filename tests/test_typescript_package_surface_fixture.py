"""Exact reduced es-toolkit package-surface fixture identity.

All captured sources are input data. The 112 remaining named target paths
are immutable upstream Git metadata, not captured source files or evidence
of conversion. The snapshot pins cover only files whose bytes were captured.
"""
import hashlib
import json
from pathlib import Path
import unittest

from blood_anything.project_inventory import InventoryError, checked_snapshot, read_regular_snapshot

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "benchmarks" / "es-toolkit-package-surface"
SNAPSHOT = FIXTURE / "snapshot"
REVISION = "b8fdd549a063400a49eb9183340519513fa6586c"
TREE = "26f6236c837f822dc42d06156aba0e8a77aedc88"
PINS_PIN = "8eaa72de48685776275448358d36305d9873077d34b4bf3fe925bf85f0af076b"
MANIFEST_PIN = "5278ffcc2a12592a8e75025b1c5e91dc640ec3d8eed1bf90ac83b2b9554120b5"
LICENSE_PIN = "ed68888a2a28f32a05e88f24d4d4ee75075a1bda2b6372a1f2e00fa0576a5524"
LICENSE_BLOB = "4f8206b6a7189b76fc03e7aedaaf85c2baeaf9e3"
BARRELS = (
    "src/index.ts", "src/array/index.ts", "src/compat/index.ts", "src/error/index.ts",
    "src/function/index.ts", "src/math/index.ts", "src/object/index.ts",
    "src/predicate/index.ts", "src/promise/index.ts", "src/string/index.ts",
    "src/util/index.ts",
)
PRIOR = {
    "es-toolkit-array-project": ("difference", "intersection", "union", "uniq", "xor"),
    "es-toolkit-array-project-v2": ("isSubset", "without"),
}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def blob(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()


def require(condition, reason):
    if not condition:
        raise AssertionError(reason)


def read_external(path, maximum):
    require(path.is_file() and not path.is_symlink(),
            "expected regular fixture metadata file")
    require(all(not (ROOT / p).is_symlink() for p in path.relative_to(ROOT).parents),
            "symlink in fixture metadata path")
    with path.open("rb") as stream:
        return stream.read(maximum + 1)


def pinned_records(pins_raw):
    require(digest(pins_raw) == PINS_PIN, "captured pins identity differs")
    data = json.loads(pins_raw)
    require(set(data) == {"schema_version", "files"} and type(data["schema_version"]) is int
            and data["schema_version"] == 1, "captured pins schema differs")
    require(len(data["files"]) == 72, "captured pins count differs")
    return tuple((row["path"], row["sha256"], row["size"]) for row in data["files"])


def verify_provenance(manifest_raw, pins_raw, license_raw, files):
    require(digest(manifest_raw) == MANIFEST_PIN, "provenance manifest identity differs")
    pins = pinned_records(pins_raw)
    manifest = json.loads(manifest_raw)
    require(manifest["upstream"]["revision"] == REVISION
            and manifest["upstream"]["git_tree_sha1"] == TREE,
            "upstream revision/tree differs")
    require(manifest["pins"] == {"path": "pins.json", "size": len(pins_raw), "sha256": PINS_PIN},
            "manifest pins reference differs")
    license = manifest["license"]
    require(license["path"] == "LICENSE" and license["mode"] == "100644"
            and len(license_raw) == license["size"] == 1424
            and digest(license_raw) == license["sha256"] == LICENSE_PIN
            and blob(license_raw) == license["git_blob_sha1"] == LICENSE_BLOB,
            "MIT notice identity differs")
    actual, _ = checked_snapshot(files, pins)
    captured, metadata = manifest["captured"], manifest["metadata_only"]
    require(tuple((x["path"], x["sha256"], x["size"]) for x in captured) == pins,
            "captured metadata and pins differ")
    require(len(captured) == 72 and sum(x["size"] for x in captured) == 118671,
            "captured scope differs")
    require(len(metadata) == 112 and sum(x["size"] for x in metadata) == 251406,
            "metadata-only scope differs")
    require(len({x["path"] for x in captured + metadata}) == 184
            and sum(x["size"] for x in captured + metadata) == 370077,
            "curated scope differs")
    require(manifest["scope"]["captured_paths"] == len(captured)
            and manifest["scope"]["metadata_only_paths"] == len(metadata)
            and manifest["scope"]["curated_paths"] == len(captured) + len(metadata),
            "declared scope differs")
    require(set(x["path"] for x in captured if x["kind"] == "package") == {"package.json"},
            "package fixture differs")
    require(set(x["path"] for x in captured if x["kind"] == "barrel") == set(BARRELS),
            "barrel inventory differs")
    array_paths = [x["path"] for x in captured if x["kind"] == "leaf"]
    require(len(array_paths) == 60 and all(p.startswith("src/array/") and p.endswith(".ts")
                                           and not p.endswith("/index.ts") for p in array_paths),
            "captured array leaf inventory differs")
    require(all(set(x) == {"path", "kind", "mode", "size", "git_blob_sha1"}
                and x["kind"] == "leaf" and x["mode"] == "100644"
                and x["path"] not in actual and not x["path"].startswith("src/array/")
                and len(x["git_blob_sha1"]) == 40
                for x in metadata), "metadata-only row masquerades as captured bytes")
    for x in captured:
        raw = actual[x["path"]]
        require(x["mode"] == "100644" and len(raw) == x["size"]
                and digest(raw) == x["sha256"] and blob(raw) == x["git_blob_sha1"],
                "captured Git identity differs: " + x["path"])
    return actual


def fixture_data():
    manifest = read_external(FIXTURE / "manifest.json", 65536)
    pins_raw = read_external(FIXTURE / "pins.json", 65536)
    license = read_external(FIXTURE / "LICENSE", 2048)
    pins = pinned_records(pins_raw)
    files = read_regular_snapshot(SNAPSHOT, pins)
    return manifest, pins_raw, license, files


class PackageSurfaceFixtureIdentityTests(unittest.TestCase):
    def test_exact_reduced_capture_and_adjacent_mit_notice(self):
        manifest, pins, license, files = fixture_data()
        actual = verify_provenance(manifest, pins, license, files)
        self.assertEqual(len(actual), 72)
        self.assertEqual(sum(map(len, actual.values())), 118671)
        self.assertEqual(sum(path.startswith("src/array/") for path in actual), 61)
        self.assertEqual(len(actual) + 1, 73)
        self.assertEqual(sum(map(len, actual.values())) + len(license), 120095)

    def test_provenance_pins_license_and_captured_bytes_cannot_be_redefined(self):
        manifest, pins, license, files = fixture_data()
        for changed, expected in (
                ((manifest + b" ", pins, license, files), "provenance manifest identity"),
                ((manifest, pins + b" ", license, files), "captured pins identity"),
                ((manifest, pins, bytes([license[0] ^ 1]) + license[1:], files), "MIT notice identity")):
            with self.subTest(reason=expected), self.assertRaisesRegex(AssertionError, expected):
                verify_provenance(*changed)
        meta = json.loads(manifest)["metadata_only"][0]
        promoted = json.loads(pins)
        promoted["files"].append({"path": meta["path"], "sha256": "0" * 64, "size": meta["size"]})
        with self.assertRaisesRegex(AssertionError, "captured pins identity"):
            verify_provenance(manifest, json.dumps(promoted).encode(), license, files)
        path, raw = files[0]
        changed = ((path, bytes([raw[0] ^ 1]) + raw[1:]),) + files[1:]
        with self.assertRaises(InventoryError):
            verify_provenance(manifest, pins, license, changed)
        with self.assertRaises(InventoryError):
            verify_provenance(manifest, pins, license, files[1:])
        with self.assertRaises(InventoryError):
            verify_provenance(manifest, pins, license, files + ((meta["path"], b"not captured"),))

    def test_seven_prior_array_sources_and_notice_match_exact_bytes(self):
        manifest, pins, license, files = fixture_data()
        actual = verify_provenance(manifest, pins, license, files)
        old_license = read_external(ROOT / "benchmarks" / "es-toolkit-array-project" / "LICENSE", 2048)
        self.assertEqual(license, old_license)
        for directory, names in PRIOR.items():
            for name in names:
                path = "src/array/" + name + ".ts"
                with self.subTest(path=path):
                    old = read_external(ROOT / "benchmarks" / directory / path, 65536)
                    self.assertEqual(actual[path], old)
