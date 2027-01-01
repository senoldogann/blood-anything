"""Authored manifest inputs; no original source/dependency execution."""
import json
import hashlib
import unittest

from blood_anything.pnpm_metadata import (plan_metadata, impacted_metadata, PlannerError)
from blood_anything.pnpm_metadata import _parse_yaml as parse_yaml, _glob_pattern as glob_regex, _selected as selected
from fixture import fixture, reseal

def canonical(x):return (json.dumps(x,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()
def digest(x):return hashlib.sha256(x).hexdigest()
def build(pin,sha,files):return json.loads(plan_metadata(pin,sha,files))
def impacted(old,new):
    a=canonical(old);b=canonical(new)
    return impacted_metadata(a,digest(a),b,digest(b))

class PlannerTests(unittest.TestCase):
    def plan(self,**kwargs):
        pin,files=fixture(**kwargs)
        return build(pin,digest(pin),files)
    def test_bounded_globstar_zero_or_more_segments_and_dot_rule(self):
        pats=tuple(glob_regex(x) for x in ("packages/**","!packages/private/**"))
        self.assertTrue(selected("packages",pats))
        self.assertTrue(selected("packages/a/b",pats))
        self.assertFalse(selected("packages/.hidden",pats))
        self.assertFalse(selected("packages/private/deep",pats))
        self.assertFalse(selected("packages/private",pats))
        self.assertTrue(selected(".",pats))
        self.assertFalse(selected("packages/node_modules/a",pats))

    def test_workspace_match_root_and_excluded_nested(self):
        p=self.plan()
        self.assertEqual(p["stats"]["workspace_packages"],3)
        self.assertEqual(p["stats"]["nonworkspace_manifests"],1)
        self.assertEqual([x["path"] for x in p["projects"]],[".","packages/a","packages/b"])
        self.assertEqual(p["stats"]["lock_importers"],3)
        self.assertTrue(p["metadata_importer_set_matches"])
        self.assertFalse(p["dependency_completeness_verified"])
        self.assertFalse(p["whole_project_complete"])
    def test_multidoc_boot_lock_not_project_importer(self):
        p=self.plan()
        self.assertEqual(p["stats"]["boot_packages"],1)
        self.assertEqual(p["stats"]["lock_packages"],2)
        self.assertEqual(p["stats"]["lock_snapshots"],2)
        self.assertEqual(p["stats"]["external_snapshot_edges"],1)
    def test_separate_lockfiles_mode_explicitly_blocks_and_boot_reference_is_checked(self):
        p=self.plan(separate_lock=True,missing_boot_snapshot=True)
        self.assertEqual(p["workspace_mode"],"separate-lockfiles-unreviewed")
        self.assertIn("missing-boot-snapshot",[r["code"] for r in p["blockers"]])
        self.assertIsNone(p["boot_graph"]["entrypoints"][0]["to"])
        good=self.plan()
        self.assertEqual(good["workspace_mode"],"shared-lockfile")
        self.assertEqual(good["boot_graph"]["entrypoints"][0]["to"],"pnpm@12.26.0")

    def test_workspace_lock_alias_and_catalog_resolutions(self):
        p=self.plan();edge={(r["from"],r["name"]):r for r in p["declarations"]}
        self.assertEqual(edge[("packages/a","alias")]["to"],"packages/b")
        self.assertEqual(edge[("packages/a","alias")]["kind"],"workspace-link")
        self.assertEqual(edge[("packages/a","dep")]["lock_ref"],"dep@1.2.3")
        self.assertEqual(edge[("packages/b","renamed")]["lock_ref"],"leaf@2.0.0")
        self.assertEqual(p["stats"]["workspace_links"],2)
    def test_catalog_override_exact_expansion_without_catalog_lock_row(self):
        p=self.plan(override_catalog=True)
        self.assertNotIn("unresolved-catalog",[x["code"] for x in p["blockers"]])
        row=next(x for x in p["declarations"] if x["name"]=="dep")
        self.assertEqual(row["effective"],"1.2.3")
        self.assertEqual(row["override"],{"declared":"catalog:","effective":"1.2.3","lock":"1.2.3"})

    def test_selector_override_evidence_not_self_attested(self):
        p=self.plan(selector_override=True)
        row=next(x for x in p["declarations"] if x["name"]=="dep")
        self.assertEqual(row["selector_override_candidates"],[{"selector":"dep@^1","configured":"catalog:","lock":"1.2.3","configured_catalog_value":"1.2.3"}])
        self.assertIn("unresolved-catalog",[x["code"] for x in p["blockers"]])
        self.assertIsNone(row["override"])
        self.assertEqual(row["kind"],"external-observed-review")
        self.assertEqual(row["observed_lock_ref"],"dep@1.2.3")
        self.assertIsNone(row["lock_ref"])
        self.assertEqual(p["stats"]["external_observed_review_declarations"],1)

    def test_literal_direct_override_expands_catalog_without_requiring_unused_lock_catalog(self):
        p=self.plan(override_literal=True)
        self.assertNotIn("unresolved-catalog",[x["code"] for x in p["blockers"]])
        row=next(x for x in p["declarations"] if x["name"]=="dep")
        self.assertEqual(row["override"],{"declared":"1.2.3","effective":"1.2.3","lock":"1.2.3"})

    def test_export_condition_order_is_explicit_and_unseen_commit_invalidates_all(self):
        pin,files=fixture();p=build(pin,digest(pin),files)
        a=next(x for x in p["projects"] if x["path"]=="packages/a")
        e=next(x for x in a["exports"] if x["name"]=="./utils")
        self.assertEqual(e["ordered_value"],["object",[["default",["scalar","./browser.js"]],["node",["scalar","./node.js"]]]])
        cap=json.loads(pin);cap["commit"]="c"*40;cap["tree"]="d"*40;raw=canonical(cap)
        new=build(raw,digest(raw),files)
        self.assertEqual(impacted(p,new),(".", "packages/a","packages/b"))

    def test_alias_exact_package_and_version_and_catalog_resolution_pin(self):
        pin,files=fixture()
        files["pnpm-lock.yaml"]=files["pnpm-lock.yaml"].replace(b"version: 'leaf@2.0.0'",b"version: 'dep@1.2.3'").replace(b"dep: {specifier: 1.2.3, version: 1.2.3}\npatchedDependencies",b"dep: {specifier: 1.2.3, version: 9.9.9}\npatchedDependencies")
        pin=reseal(pin,files);p=build(pin,digest(pin),files)
        codes={b["code"] for b in p["blockers"]}
        self.assertIn("external-package-identity-mismatch",codes)
        self.assertIn("catalog-resolution-mismatch",codes)
        renamed=next(x for x in p["declarations"] if x["name"]=="renamed")
        self.assertIsNone(renamed["lock_ref"])

    def test_malformed_boot_scalars_refuse_typed_error(self):
        pin,files=fixture()
        files["pnpm-lock.yaml"]=files["pnpm-lock.yaml"].replace(b"specifier: 12.26.0, version: 12.26.0",b"specifier: [], version: {}")
        pin=reseal(pin,files)
        with self.assertRaises(PlannerError):build(pin,digest(pin),files)

    def test_external_host_constraints_retained_as_data(self):
        pin,files=fixture()
        files["pnpm-lock.yaml"]=files["pnpm-lock.yaml"].replace(b"leaf@2.0.0: {resolution: {integrity: sha512-leaf}}",b"leaf@2.0.0: {resolution: {integrity: sha512-leaf}, cpu: [arm64], os: [darwin], engines: {node: '>=18'}, hasBin: true}")
        pin=reseal(pin,files);p=build(pin,digest(pin),files)
        leaf=next(x for x in p["external_graph"]["package_keys"] if x["key"]=="leaf@2.0.0")
        self.assertEqual(leaf["host_constraints"],{"cpu":["arm64"],"os":["darwin"],"engines":{"node":">=18"},"hasBin":"true"})
        self.assertEqual(p["stats"]["project_host_constraints"],{"cpu":1,"os":1,"libc":0,"engines":1,"hasBin":1})

    def test_retains_file_peer_and_script_host_blockers(self):
        p=self.plan();codes={x["code"] for x in p["blockers"]}
        self.assertTrue({"source-discovery-not-verified","file-dependency","unresolved-peer","script-host-review","patch-input-not-reviewed","configuration-hook-review"}<=codes)
        self.assertEqual(p["stats"]["workspace_file_links"],0)
        self.assertEqual(p["stats"]["export_entries"],2)
    def test_wrong_lock_link_target_refused_not_guessed(self):
        p=self.plan(wrong_link=True)
        self.assertIn("workspace-link-mismatch",[x["code"] for x in p["blockers"]])
        row=next(x for x in p["declarations"] if x["name"]=="alias")
        self.assertIsNone(row["to"])
    def test_manifest_corruption_duplicate_yaml_and_untrusted_pin_refuse(self):
        pin,files=fixture()
        with self.assertRaises(PlannerError):build(pin,"0"*64,files)
        files["package.json"]+=b" "
        with self.assertRaises(PlannerError):build(pin,digest(pin),files)
        for bad in (b"a: 1\na: 2\n",b"a: &x [b,c]\nb: *x\n",b"a: !!python/object/new:thing []\n"):
            with self.subTest(bad=bad):
                with self.assertRaises(PlannerError):parse_yaml(bad)
    def test_lock_mismatch_unknown_snapshot_and_unknown_glob_never_pass(self):
        p=self.plan(extra_importer=True,missing_snapshot=True)
        self.assertFalse(p["metadata_importer_set_matches"])
        codes={x["code"] for x in p["blockers"]}
        self.assertIn("lock-importer-extra",codes);self.assertIn("missing-external-snapshot",codes)
        with self.assertRaises(PlannerError):self.plan(unsafe_glob=True)
    def test_exact_hashes_and_conservative_invalidation(self):
        pin,files=fixture();p=build(pin,digest(pin),files)
        reversed_map=dict(reversed(list(files.items())))
        self.assertEqual(canonical(p),canonical(build(pin,digest(pin),reversed_map)))
        files["packages/b/package.json"]+=b"\n"
        newpin=reseal(pin,files);q=build(newpin,digest(newpin),files)
        self.assertEqual(impacted(p,q),(".", "packages/a","packages/b"))
        files["pnpm-lock.yaml"]+=b"\n";newpin=reseal(newpin,files);new=build(newpin,digest(newpin),files)
        self.assertEqual(impacted(q,new),(".", "packages/a","packages/b"))
    def test_plan_is_immutable_bytes_and_does_not_authorize_execution(self):
        pin,files=fixture();raw=plan_metadata(pin,digest(pin),files)
        self.assertIs(type(raw),bytes)
        p=json.loads(raw)
        self.assertEqual(p["schema"],"pnpm-metadata-planner-v1")
        self.assertFalse(p["dependency_completeness_verified"])
        self.assertFalse(p["whole_project_complete"])
        self.assertFalse(p["source_executed"])
        self.assertFalse(p["target_executed"])
        forged=dict(p);forged["whole_project_complete"]=True
        forged_raw=canonical(forged)
        with self.assertRaises(PlannerError):
            impacted_metadata(raw,digest(raw),forged_raw,digest(forged_raw))
        with self.assertRaises(PlannerError):
            impacted_metadata(raw,"0"*64,raw,digest(raw))

    def test_yaml_preflight_caps_and_malformed_capture_types(self):
        with self.assertRaises(PlannerError):parse_yaml(b"k: "+b"["*65+b"1"+b"]"*65+b"\n")
        with self.assertRaises(PlannerError):parse_yaml(b"---\na: x\n---\nb: x\n---\nc: x\n")
        pin,files=fixture()
        for change in (None,[],{"extra":b"x"}):
            with self.assertRaises(PlannerError):plan_metadata(pin,digest(pin),change)
        p=json.loads(pin);p["files"][0]["size"]=True;raw=canonical(p)
        with self.assertRaises(PlannerError):plan_metadata(raw,digest(raw),files)

if __name__=="__main__":unittest.main()
