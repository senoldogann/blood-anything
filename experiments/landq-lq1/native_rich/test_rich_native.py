"""Static source emission checks. No supplied source/Blood process is started."""
from pathlib import Path
import copy
import json
import re
import sys
import unittest
HERE=Path(__file__).resolve().parents[1]
for folder in ("flow","schema","wire","lower","native_schema","native_functions","lower_decide","native_rich"):
    sys.path.insert(0,str(HERE/folder))
from emit_rich import render_bundle,RenderRefusal,semantic_helpers
from capture_rich import built,inputs
from render import function_name

def artifacts():
    abi=json.loads((HERE/"native_schema/abi.json").read_bytes())
    p=json.loads((HERE/"lower_decide/typed.json").read_bytes())
    return abi,p

class NativeRichTests(unittest.TestCase):
    def test_exact_five_bodies_render_all_typed_operations(self):
        abi,p=artifacts(); text,receipt=render_bundle(abi,p,inputs())
        for q in p["functions"]:
            self.assertIn("pub fn "+function_name(q)+"(",text)
        self.assertIn("namespace migrant.logic",text)
        self.assertIn("std.Set",text)
        self.assertIn(".items_view()",text)
        self.assertTrue(".lookup(" in text or ".get_cloned(" in text)
        self.assertIn(".unwrap_or(",text)
        self.assertIn(".Some(",text)
        self.assertIn(".None",text)
        self.assertIn("std.Vec.with_capacity<",text)
        self.assertIn("for ",text)
        self.assertIn("break",text)
        self.assertFalse(receipt["source_executed"])
        self.assertFalse(receipt["blood_executed"])
        self.assertEqual(len(receipt["functions"]),5)
        self.assertEqual(receipt["static_expectations"],21)
    def test_structural_equality_covers_every_field_in_ordered_record_membership(self):
        abi,p=artifacts(); text,_=render_bundle(abi,p,inputs())
        helpers=semantic_helpers(abi,p["definitions"]); helpers.eqhelper({"kind":"ref","name":"landq.core.model.Change"})
        h=helpers.render(); fields=abi["symbols"]["landq.core.model.Change"]["fields"]
        self.assertEqual(len(fields),7)
        for f in fields:
            field=f["target"]
            self.assertIn("a."+field,h); self.assertIn("b."+field,h)
        self.assertIn("a.f_files == b.f_files",h)
        self.assertIn(h,text)
    def test_rich_ir_mutation_and_abi_mutation_fail_closed(self):
        abi,p=artifacts()
        for target in ("ir","abi"):
            a,b=copy.deepcopy(abi),copy.deepcopy(p)
            if target=="ir": b["functions"].pop(next(iter(p["functions"])))
            else: a["symbols"]["landq.core.model.Change"]["fields"][0]["target"]="wrong"
            with self.assertRaises((ValueError,RenderRefusal)): render_bundle(a,b,inputs())
    def test_source_mismatch_fails_closed(self):
        abi,p=artifacts(); s=inputs(); q="landq.core.settle"
        s[q]=s[q].replace(b"len(outside) >= 2",b"len(outside) >= 3")
        with self.assertRaises((ValueError,RenderRefusal)): render_bundle(abi,p,s)
if __name__=="__main__": unittest.main()
