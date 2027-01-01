"""Reproduce the exact real Landq static project-plan evidence without execution."""
from hashlib import sha1, sha256
import json
from pathlib import Path
import stat
import unittest

from blood_anything.project_inventory import inventory_snapshot, read_regular_snapshot
from blood_anything.python_project import PlanError, ScopeRequest, build_plan
from blood_anything.python_project.plan import canonical_bytes

FIXTURE = Path(__file__).parent / "fixtures" / "python_project_plan" / "landq"
REVISION = "50a1921b5702da0e5eadf7767ff9c0642e196942"
TREE = "cdd6aed7da75e57f553c87190f0de3995510a6b0"
TREE_MANIFEST = "4d8dfc03c06e388da5e4f3c07a0cb2fc9fb480adac61c10a68d5950af4c45c11"
INVENTORY = "75e5827ff5dbf1525604a0e8ccb3e7f241a675da0daed43a03e1ed99808c9b21"
GRAPH = "37e3f717137ab70b2b3c044e004191237a82548cfd59063a1339920a6b193fb6"
SNAPSHOT = "44b184d200bdd05aad30d33a237b09cb6d5e0556a3bb92f6e5473d4cb44f6ca7"
SELECTED = "b39fe7c0da7dfd66550f45eec85eb4ff42a5b85aeecc300e6c26e74eb80a8e8a"
WHOLE = "35dcc1477715ff0d4d25f258c0c6dae493b16a8d73aeb20a792e2cf30bd16839"
PROOFS = {
    "proofs/flow.json": "1469943ec0e84907a1b6f4086d694028f0f1c620f9ec4fc4068a6b9fa64c2b8f",
    "proofs/layout.json": "bfa03666245d1f3b0524caf44f8958bf145de8eda572d7f179ee3bd99ecb13c2",
    "proofs/schema-admission.json": "61712724f824ea0ac9cba3bfff646dfb850be6d52062f3fd9316dc7c05fa43e5",
    "proofs/abi.json": "0c2de3ec8171027c0eb29eac7dcbb18cc2eb45db3161553f911e1789fbfbaa8b",
}


def digest(raw: bytes) -> str:
    return sha256(raw).hexdigest()


def read_pinned(path: str, expected: str) -> bytes:
    p = FIXTURE / path
    if not stat.S_ISREG(p.lstat().st_mode):
        raise AssertionError(f"Fixture is not a regular file: {path}")
    raw = p.read_bytes()
    if digest(raw) != expected:
        raise AssertionError(f"Fixture digest mismatch: {path}")
    return raw


class LandqProjectPlanTests(unittest.TestCase):
    def capture(self):
        tree = json.loads(read_pinned("source-tree.json", TREE_MANIFEST))
        self.assertEqual((tree["repository"], tree["commit"], tree["tree"]),
                         ("senoldogann/landq", REVISION, TREE))
        self.assertEqual(len(tree["blobs"]), 32)
        source_rows = {r["path"].removeprefix("src/"): r
                       for r in tree["blobs"] if r["path"].startswith("src/landq/")}
        self.assertEqual(len(source_rows), 14)
        self.assertEqual(sum(r["size"] for r in source_rows.values()), 37545)
        license_row = next(r for r in tree["blobs"] if r["path"] == "LICENSE")
        license_path = FIXTURE / "upstream/LICENSE"
        self.assertTrue(stat.S_ISREG(license_path.lstat().st_mode))
        license_raw = license_path.read_bytes()
        self.assertEqual(len(license_raw), license_row["size"])
        self.assertEqual(sha1(f"blob {len(license_raw)}\0".encode() + license_raw).hexdigest(),
                         license_row["sha"])
        inv_raw = read_pinned("inventory.json", INVENTORY)
        inv = json.loads(inv_raw)
        pins = tuple(sorted((f["path"], f["sha256"], f["bytes"]) for f in inv["files"]))
        self.assertEqual(set(source_rows), {name for name, _, _ in pins})
        captured = read_regular_snapshot(FIXTURE / "upstream/src", pins)
        for name, raw in captured:
            row = source_rows[name]
            self.assertEqual(len(raw), row["size"])
            self.assertEqual(sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest(), row["sha"])
        graph_raw = read_pinned("reviewed-graph.json", GRAPH)
        roots = tuple(json.loads(graph_raw)["roots"])
        generated = inventory_snapshot(captured, pins, roots, revision=REVISION)
        self.assertEqual(generated["snapshot_sha256"], SNAPSHOT)
        self.assertFalse(generated["source_executed"])
        self.assertFalse(generated["translated"])
        self.assertEqual(canonical_bytes(generated), inv_raw)
        proofs = {h: read_pinned(name, h) for name, h in PROOFS.items()}
        return inv_raw, dict(captured), roots, graph_raw, proofs

    def plan(self, capture, mode):
        inv, files, roots, graph, proofs = capture
        return build_plan(inv, files, ScopeRequest(mode, roots, "source-root"), graph,
                          expected_inventory_sha256=INVENTORY,
                          expected_graph_sha256=GRAPH,
                          reviewed_proof_artifacts=proofs,
                          expected_proof_sha256=tuple(sorted(PROOFS.values())))

    def test_exact_source_inventory_and_proof_artifacts(self):
        inv, files, roots, _, proofs = self.capture()
        self.assertEqual(len(files), 14)
        self.assertEqual(len(roots), 5)
        self.assertEqual(len(proofs), 4)
        self.assertEqual(digest(inv), INVENTORY)

    def test_exact_selected_diagnostic_and_blocked_whole_scope(self):
        c = self.capture()
        selected, whole = self.plan(c, "selected"), self.plan(c, "whole")
        self.assertEqual(digest(selected.to_bytes()), SELECTED)
        self.assertEqual(digest(whole.to_bytes()), WHOLE)
        self.assertEqual(selected.status, "static_candidate")
        self.assertEqual(whole.status, "blocked")
        self.assertEqual(selected.coverage.known_selected_nodes, 39)
        self.assertEqual((selected.coverage.passed_static_obligations,
                          selected.coverage.required_obligations), (44, 88))
        self.assertEqual(selected.coverage.reviewed_inventory_unique_blockers, 100)
        self.assertEqual(selected.coverage.outside_scope_inventory_unique_blockers, 171)
        self.assertEqual(selected.coverage.files_outside_selected_closure, 9)
        for p in (selected, whole):
            self.assertFalse(p.runtime_verified)
            self.assertFalse(p.source_executed)
            self.assertFalse(p.target_executed)
            self.assertFalse(p.whole_project_complete)
            self.assertFalse(p.body_graph_completeness_independently_proved)
            self.assertIsNone(p.coverage.selected_closure_total)

    def test_real_inventory_and_proof_mutations_refuse(self):
        c = self.capture()
        inv, files, roots, graph, proofs = c
        with self.assertRaises(PlanError):
            self.plan((inv + b" ", files, roots, graph, proofs), "selected")
        forged = dict(proofs)
        key = next(iter(forged))
        forged[key] += b" "
        with self.assertRaises(PlanError):
            self.plan((inv, files, roots, graph, forged), "selected")


if __name__ == "__main__":
    unittest.main()
