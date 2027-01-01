"""Stdlib-only dependency guard tests, no parser behavior mocked."""
import importlib.metadata
import hashlib
import json
import subprocess
import sys
import types
from pathlib import Path
import unittest
from unittest.mock import patch

from blood_anything import pnpm_metadata as m

class ParserGuardTests(unittest.TestCase):
    def test_import_never_loads_optional_yaml(self):
        proc=subprocess.run([sys.executable,"-B","-c","import sys;from blood_anything import pnpm_metadata;assert 'yaml' not in sys.modules"],
                             capture_output=True,text=True,timeout=10)
        self.assertEqual(proc.returncode,0,proc.stderr)
    def test_distribution_outside_isolated_venv_is_refused(self):
        fake=types.SimpleNamespace(version="6.0.5",files=["yaml/__init__.py"],locate_file=lambda _:Path(__file__).resolve())
        with patch.object(m.sys,"prefix",str(Path(m.__file__).parent)),patch.object(m.sys,"base_prefix",str(Path.cwd())), \
             patch.object(m.sysconfig,"get_path",return_value=str(Path(m.__file__).parent)), \
             patch.object(m.importlib.metadata,"distribution",return_value=fake):
            with self.assertRaisesRegex(m.PlannerError,"distribution origin"):
                m._installed_yaml_path()

    @patch.object(m.platform,"machine",return_value="arm64")
    @patch.object(m.importlib.metadata,"version")
    def test_unsupported_platform_refuses_before_dependency_lookup(self,version,machine):
        with self.assertRaisesRegex(m.PlannerError,"CPython 3.12 on Linux x86_64"):
            m._yaml_runtime()
        version.assert_not_called()

    @patch.object(m.importlib.metadata,"version",side_effect=importlib.metadata.PackageNotFoundError("PyYAML"))
    @patch.object(m.importlib,"import_module")
    def test_missing_dependency_refuses_before_import(self,mod,version):
        with self.assertRaisesRegex(m.PlannerError,"PyYAML 6.0.5"):
            m._yaml_runtime()
        mod.assert_not_called()
    @patch.object(m.importlib.metadata,"version",return_value="6.0.3")
    @patch.object(m.importlib,"import_module")
    def test_outdated_dependency_refuses_before_import(self,mod,version):
        with self.assertRaisesRegex(m.PlannerError,"PyYAML 6.0.5"):
            m._yaml_runtime()
        mod.assert_not_called()
    @patch.object(m.importlib.metadata,"version",return_value="6.0.5")
    @patch.object(m.importlib,"import_module")
    def test_shadow_yaml_module_rejected_before_import(self,mod,version):
        expected=Path(m.__file__).resolve()
        shadow=Path(__file__).resolve()
        spec=types.SimpleNamespace(origin=str(shadow),submodule_search_locations=[str(shadow.parent)],
             loader=m.importlib.machinery.SourceFileLoader("yaml",str(shadow)))
        with patch.object(m,"_installed_yaml_path",return_value=expected,create=True), \
             patch.object(m.importlib.util,"find_spec",return_value=spec):
            with self.assertRaisesRegex(m.PlannerError,"trusted optional YAML import origin"):
                m._yaml_runtime()
        mod.assert_not_called()

    @patch.object(m.importlib.metadata,"version",return_value="6.0.5")
    @patch.object(m.importlib,"import_module")
    def test_matching_spec_origin_cannot_hide_different_loader_path(self,mod,version):
        expected=Path(m.__file__).resolve();shadow=Path(__file__).resolve()
        spec=types.SimpleNamespace(origin=str(expected),submodule_search_locations=[str(expected.parent)],
            loader=m.importlib.machinery.SourceFileLoader("yaml",str(shadow)))
        with patch.object(m,"_installed_yaml_path",return_value=expected), \
             patch.object(m.importlib.util,"find_spec",return_value=spec):
            with self.assertRaisesRegex(m.PlannerError,"trusted optional YAML import origin"):m._yaml_runtime()
        mod.assert_not_called()

    @patch.object(m.importlib.metadata,"version",return_value="6.0.5")
    @patch.object(m.importlib,"import_module")
    def test_loaded_shadow_rejected_even_with_matching_spec(self,mod,version):
        expected=Path(m.__file__).resolve();shadow=Path(__file__).resolve()
        spec=types.SimpleNamespace(origin=str(expected),submodule_search_locations=[str(expected.parent)],
            loader=m.importlib.machinery.SourceFileLoader("yaml",str(expected)))
        loaded=types.SimpleNamespace(__file__=str(shadow),__path__=[str(shadow.parent)])
        with patch.object(m,"_installed_yaml_path",return_value=expected), \
             patch.object(m.importlib.util,"find_spec",return_value=spec), patch.dict(sys.modules,{"yaml":loaded}):
            with self.assertRaisesRegex(m.PlannerError,"trusted optional YAML import origin"):m._yaml_runtime()
        mod.assert_not_called()

    @patch.object(m.importlib.metadata,"version",return_value="6.0.5")
    @patch.object(m.importlib,"import_module")
    def test_required_libyaml_version_no_fallback(self,mod,version):
        fake=types.SimpleNamespace(__version__="6.0.5",__with_libyaml__=True,
            CBaseLoader=object(),_yaml=types.SimpleNamespace(get_version=lambda:(0,2,5)))
        mod.return_value=fake
        with patch.object(m,"_installed_yaml_path",return_value=Path.cwd()/"yaml/__init__.py",create=True), \
             patch.object(m,"_verify_yaml_import_origin",create=True):
            with self.assertRaisesRegex(m.PlannerError,"libyaml 0.2.6"):
                m._yaml_runtime()
    @patch.object(m.importlib.metadata,"version",return_value="6.0.3")
    @patch.object(m.importlib,"import_module")
    def test_public_planning_refuses_without_invoking_outdated_parser(self,mod,version):
        from fixture import fixture
        pin,files=fixture()
        with self.assertRaisesRegex(m.PlannerError,"PyYAML 6.0.5"):
            m.plan_metadata(pin,hashlib.sha256(pin).hexdigest(),files)
        mod.assert_not_called()

    def test_incremental_plan_output_cap_and_exact_encoding(self):
        val={"repeat":["escape\n",'"',None]*8};expected=(json.dumps(val,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()
        with patch.object(m,"MAX_PLAN_BYTES",len(expected),create=True):
            self.assertEqual(m._bounded_plan_bytes(val),expected)
        with patch.object(m,"MAX_PLAN_BYTES",len(expected)-1,create=True):
            with self.assertRaisesRegex(m.PlannerError,"plan byte budget"):
                m._bounded_plan_bytes(val)

    def _plan(self, *, edge=True):
        return {"schema":"pnpm-metadata-planner-v1","capture_sha256":"a"*64,
            "capture_scope":"reviewed-manifest-path-inventory","workspace_mode":"shared-lockfile",
            "metadata_importer_set_matches":True,"dependency_completeness_verified":False,
            "whole_project_complete":False,"source_executed":False,"target_executed":False,
            "projects":[{"path":path,"name":name,"version":"1.0.0","manifest_sha256":ch*64,
                         "importer_sha256":"1"*64,"exports":[],"scripts_sha256":"2"*64}
                        for path,name,ch in ((".","root","a"),("a","a","b"),("unrelated","unrelated","f"))],
            "workspace_edges":[[".","a"]] if edge else [],
            "declarations":[{"from":".","kind":"workspace-link","to":"a","name":"a","section":"dependencies",
                             "specifier":"workspace:*","effective":"workspace:*","lock_version":"link:a"}] if edge else [],
            "stats":{"workspace_packages":3,"workspace_edges_unique":int(edge),"declarations":int(edge),"nonworkspace_manifests":0,
                     "lock_packages":0,"lock_snapshots":0,"external_snapshot_edges":0,
                     "boot_packages":0,"boot_snapshots":0,"boot_snapshot_edges":0},
            "workspace_sha256":"c"*64,"lock_sha256":"d"*64,"nonworkspace_manifests":[],
            "source":{"repo":"example/fixture","commit":"a"*40,"tree":"b"*40,"license":"authored"},
            "configuration_paths":[],"excluded_prefixes":[],
            "external_graph":{"package_keys":[],"snapshots":[],"edges":[]},
            "boot_graph":{"package_keys":[],"snapshots":[],"edges":[],"entrypoints":[]},
            "override_records":[],"blockers":[]}
    def _impact(self,old,new):
        def enc(v):return (json.dumps(v,ensure_ascii=True,sort_keys=True,separators=(",",":"))+"\n").encode()
        def sha(b):return hashlib.sha256(b).hexdigest()
        a,b=enc(old),enc(new)
        return m.impacted_metadata(a,sha(a),b,sha(b))
    def test_stdlib_impact_replays_only_sealed_diagnostic_inputs(self):
        plan=self._plan();new=json.loads(json.dumps(plan))
        new["projects"][1]["manifest_sha256"]="e"*64;new["capture_sha256"]="b"*64
        self.assertEqual(self._impact(plan,new),(".","a"))
        new["whole_project_complete"]=True
        with self.assertRaises(m.PlannerError):self._impact(plan,new)
        raw=(json.dumps(plan,ensure_ascii=True,sort_keys=True,separators=(",",":"))+"\n").encode()
        with self.assertRaises(m.PlannerError):m.impacted_metadata(raw,"0"*64,raw,hashlib.sha256(raw).hexdigest())

    def test_capture_only_and_consistent_graph_only_changes_invalidate(self):
        old=self._plan();new=json.loads(json.dumps(old));new["capture_sha256"]="b"*64
        self.assertEqual(self._impact(old,new),(".","a","unrelated"))
        changed=self._plan(edge=False)
        self.assertEqual(self._impact(changed,old),(".","a","unrelated"))
        self.assertEqual(self._impact(old,old),())

    def test_unexplained_derived_row_changes_do_not_take_manifest_fast_path(self):
        old=self._plan()
        new=json.loads(json.dumps(old));new["capture_sha256"]="b"*64;new["projects"][1]["scripts_sha256"]="c"*64
        self.assertEqual(self._impact(old,new),(".","a","unrelated"))
        new=json.loads(json.dumps(old));new["capture_sha256"]="b"*64
        new["projects"][1]["manifest_sha256"]="e"*64;new["projects"][1]["importer_sha256"]="f"*64
        self.assertEqual(self._impact(old,new),(".","a","unrelated"))
        new=self._plan(edge=False);new["projects"].pop(0);new["stats"]["workspace_packages"]=2
        with self.assertRaises(m.PlannerError):self._impact(old,new)

    def test_malformed_identity_and_inconsistent_graph_refused(self):
        old=self._plan()
        for field,value in (("source",False),("lock_sha256",[]),("workspace_sha256","short"),("configuration_paths",[False]),("nonworkspace_manifests",[{"path":"a","sha256":"d"*64}])):
            with self.subTest(field=field):
                new=json.loads(json.dumps(old));new[field]=value
                with self.assertRaises(m.PlannerError):self._impact(old,new)
        new=json.loads(json.dumps(old));new["workspace_edges"]=[]
        with self.assertRaises(m.PlannerError):self._impact(old,new)
        new=json.loads(json.dumps(old));new["declarations"][0]["lock_version"]="link:unrelated"
        with self.assertRaises(m.PlannerError):self._impact(old,new)

    def test_recorded_lock_graph_inconsistent_rows_and_wrong_override_type_refused(self):
        old=self._plan()
        new=json.loads(json.dumps(old))
        new["external_graph"]["edges"]=[{"from":"missing@1","name":"dep","section":"dependencies","reference":"1","to":"absent@1"}]
        new["stats"]["external_snapshot_edges"]=1
        with self.assertRaises(m.PlannerError):self._impact(old,new)
        new=json.loads(json.dumps(old));new["override_records"]=[{"selector":"foo","configured":False,"lock":"1"}]
        with self.assertRaises(m.PlannerError):self._impact(old,new)
        new=json.loads(json.dumps(old));new["boot_graph"]["entrypoints"]=[{"section":"packageManagerDependencies","name":"pnpm","specifier":"12","version":"12","to":"missing"}]
        with self.assertRaises(m.PlannerError):self._impact(old,new)

    def test_cumulative_blocker_materialization_budget_before_plan_output(self):
        with patch.object(m,"MAX_BLOCKER_BYTES",240,create=True):
            rows=m._BlockerAccumulator()
            rows.add("test",".","x"*60)
            before=list(rows.rows)
            with self.assertRaisesRegex(m.PlannerError,"blocker materialization byte budget"):
                rows.add("test",".","x"*180)
            self.assertEqual(rows.rows,before)

    @patch.object(m.importlib.metadata,"version",return_value="6.0.5")
    @patch.object(m.importlib,"import_module")
    def test_missing_c_extension_no_pure_fallback(self,mod,version):
        mod.return_value=types.SimpleNamespace(__version__="6.0.5",__with_libyaml__=False)
        with patch.object(m,"_installed_yaml_path",return_value=Path.cwd()/"yaml/__init__.py",create=True), \
             patch.object(m,"_verify_yaml_import_origin",create=True):
            with self.assertRaisesRegex(m.PlannerError,"libyaml 0.2.6"):
                m._yaml_runtime()

if __name__=="__main__":unittest.main()
