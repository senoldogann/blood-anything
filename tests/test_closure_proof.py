"""Independent inverse checks of exact selected original declarations."""

import copy
from hashlib import sha256
import json
import unittest

from blood_anything.closure_proof import ClosureProofError, verify_python_closure
from blood_anything.data_ir import predict
from blood_anything.python_closure import extract_python_closure
from blood_anything.python_source import UnsupportedSource


ORIGINAL = b'''"""Source declaration example; never imported here."""
from __future__ import print_function
# This module does not exist. Source extraction must never import it.
import missing_example_service

LABELS = [(9, "first"), (4, "second"), (4, "second")]
UNUSED = "not in selected declarations"

def pick(mask):
    return [row for bit, row in zip(format(mask, "b")[::-1], LABELS) if int(bit)]

def messages(mask):
    return [row[1] for row in pick(mask)]

def mutate():
    LABELS[0] = (1, "wrong")

if __name__ == "__main__":
    raise Exception("must not execute the original")
'''
DOMAIN=((0,7),)
ROOT="messages"


def verify(original,extracted,manifest,root=ROOT,domain=DOMAIN):
    return verify_python_closure(original,extracted,manifest,domain,function=root)


class ClosureProofTests(unittest.TestCase):
    def setUp(self):
        self.closure=extract_python_closure(ORIGINAL,ROOT,DOMAIN)
        # Verification also validates the persistable JSON form, independent of
        # primary extractor's Python dataclass identity and tuple ownership.
        self.manifest=json.loads(json.dumps(self.closure.manifest()))

    def test_exact_inverse_inventory_and_selected_result(self):
        program=verify(ORIGINAL,self.closure.source,self.manifest)
        self.assertEqual(program,self.closure.program)
        selected=[s for s in self.manifest["spans"] if s["selected"]]
        self.assertEqual([x["names"] for x in selected],[["LABELS"],["pick"],["messages"]])
        self.assertEqual(b"\n".join(ORIGINAL[s["byte_start"]:s["byte_end"]] for s in selected),
                         self.closure.source)
        self.assertEqual(predict(program,DOMAIN,(7,)),["first","second","second"])

    def test_reject_provenance_fields_and_incomplete_inventories(self):
        # Alter one field at a time; original and candidate remain unchanged.
        def changes():
            for field,value in (("schema_version",True),("module_initialized",True),
                                ("source_executed",True),("source_sha256","0"*64),
                                ("extracted_sha256","f"*64),("extraction_separator","CRLF"),
                                ("root","pick")):
                m=copy.deepcopy(self.manifest);m[field]=value
                yield field,m
            for field,value in (("kind","literal_binding"),("names",[]),("dependencies",[]),
                                ("start_line",1),("end_line",999),("byte_start",True),
                                ("byte_end",-1),("sha256","0"*64),("selected",False),
                                ("reason","not part of fresh selected dependency closure")):
                m=copy.deepcopy(self.manifest)
                span=next(s for s in m["spans"] if s["names"]==["messages"])
                span[field]=value
                yield field,m
            for i,span in enumerate(self.manifest["spans"]):
                m=copy.deepcopy(self.manifest);m["spans"].pop(i)
                yield "omit "+span["kind"],m
            m=copy.deepcopy(self.manifest)
            m["spans"].append(copy.deepcopy(m["spans"][-1]))
            yield "duplicate",m
            m=copy.deepcopy(self.manifest)
            m["spans"][0],m["spans"][1]=m["spans"][1],m["spans"][0]
            yield "reordered",m
        for label,manifest in changes():
            with self.subTest(field=label),self.assertRaises(ClosureProofError):
                verify(ORIGINAL,self.closure.source,manifest)

    def test_changed_candidate_with_its_correct_digest_still_fails(self):
        for changed in (
            self.closure.source.replace(b"first",b"other"),
            self.closure.source+b"\n# additional omitted content\n",
            b'def messages(mask):\n    return ["forged but well typed"]\n',
        ):
            manifest=copy.deepcopy(self.manifest)
            manifest["extracted_sha256"]=sha256(changed).hexdigest()
            with self.subTest(changed=changed),self.assertRaises(ClosureProofError):
                verify(ORIGINAL,changed,manifest)

    def test_recomputed_consistent_manifest_cannot_switch_requested_root(self):
        other=extract_python_closure(ORIGINAL,"pick",DOMAIN)
        with self.assertRaises(ClosureProofError):
            verify(ORIGINAL,other.source,other.manifest(),root=ROOT)

    def test_scope_and_order_are_independently_derived(self):
        original=b'''DATA = [3, 5]
OTHER = [7]
def choose(n):
    old = DATA
    if n: old = [1]
    return [DATA for DATA in DATA], old, [[v for v in OTHER] for OTHER in [old]]
def excluded():
    return OTHER
'''
        c=extract_python_closure(original,"choose",((0,1),))
        p=verify(original,c.source,c.manifest(),root="choose",domain=((0,1),))
        self.assertEqual(predict(p,((0,1),),(0,)),([3,5],[3,5],[[3,5]]))
        self.assertEqual(predict(p,((0,1),),(1,)),([3,5],[1],[[1]]))
        selected=[s.names for s in c.inventory if s.selected]
        self.assertEqual(selected,[("DATA",),("choose",)])
        # A renamed/mutated table and root exercise semantics, not an accepted
        # source digest or whole-project recognizer.
        changed=original.replace(b"DATA",b"VALUES").replace(b"choose",b"inspect").replace(b"3, 5",b"8, 2")
        c2=extract_python_closure(changed,"inspect",((0,1),))
        p2=verify(changed,c2.source,c2.manifest(),root="inspect",domain=((0,1),))
        self.assertEqual(predict(p2,((0,1),),(0,)),([8,2],[8,2],[[8,2]]))

    def test_even_correctly_rehashed_original_context_mutations_not_authorized(self):
        for bad in (
            b"__builtins__ = None\n"+ORIGINAL,
            b"import surprise\n"+ORIGINAL,
            ORIGINAL.replace(b"UNUSED =", b'@unknown\ndef excluded(): return 1\nUNUSED ='),
            ORIGINAL.replace(b"UNUSED =", b'new=1; UNUSED ='),
            ORIGINAL.replace(b"# This module", b"# coding: utf-16\n# This module"),
            ORIGINAL.replace(b"\n",b"\r\n"),
            ORIGINAL.replace(b'mutate():',b'mutate(x=unknown()):'),
        ):
            manifest=copy.deepcopy(self.manifest)
            manifest["source_sha256"]=sha256(bad).hexdigest()
            with self.subTest(original=bad[:100]),self.assertRaises(UnsupportedSource):
                verify(bad,self.closure.source,manifest)

if __name__=="__main__":
    unittest.main()
