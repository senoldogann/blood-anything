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

def inline_loop_tails(text):
    """Recognize for-block ends in this generated profile, not a Blood parser."""
    tails=[]
    for token in re.finditer(r"\bfor\b",text):
        start=text.index("{",token.end()); depth=1; end=start+1
        while depth and end<len(text):
            depth += int(text[end]=="{")-int(text[end]=="}"); end+=1
        if depth: raise AssertionError("unbalanced generated for body")
        # A newline or enclosing block delimiter already separates statements.
        # A new expression on the same line must follow an explicit separator.
        at=end
        while at<len(text) and text[at] in " \t": at+=1
        if at==len(text) or text[at] in "})],\n\r": continue
        tails.append((at,text[at]==";"))
    return tails

class NativeRichTests(unittest.TestCase):
    def test_inline_for_statements_have_separator_before_next_expression(self):
        # Pinned 0.0.28 std/vec.blood lines 533, 539, 560, 563 put a semicolon
        # after a for block before the subsequent same-scope statement.
        from hashlib import sha256
        abi,program=artifacts(); text,_=render_bundle(abi,program,inputs())
        tails=inline_loop_tails(text)
        self.assertEqual(len(tails),8)
        bad=[(text[:at].count("\n")+1,text[at:at+22]) for at,valid in tails if not valid]
        self.assertEqual(bad,[],"missing separator before generated expression/loop")
        # This specific F2 corrects exactly eight separator bytes and does
        # not change any operation, shape, ownership or accepted domain.
        old=text
        for at,_ in reversed(tails): old=old[:at]+old[at+1:]
        self.assertEqual(sha256(old.encode()).hexdigest(),"b70d04ec558246aeaeb8a8992c241b3ffe4f8eaada4164f4a75e32d713ed7b3b")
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
