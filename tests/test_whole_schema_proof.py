"""Independent inverse whole-original source inventory and static proof tests."""

import copy
from hashlib import sha256
import unittest

from blood_anything.python_whole_schema import parse_whole_schema
from blood_anything.python_source import UnsupportedSource
from blood_anything.whole_schema_proof import verify_whole_schema

ORIGINAL=b'''"""Only authored synthetic source."""
from __future__ import print_function
import sys
import argparse
id_text = __version__ = "synthetic"
STATE = [("north", 0), ("south", 1)]

def options():
    p = argparse.ArgumentParser()
    p.add_argument("index", type=int)
    p.add_argument("-a", "--activate", action="store_true")
    return p.parse_args()

def update(i):
    label, old = STATE[i]
    STATE[i] = (label, 1)

def display(i):
    print(STATE[i][0])
    return STATE[i][1]

def dead():
    return 1 + 1

def main():
    args = options()
    if args.activate:
        update(args.index)
    status = display(args.index)
    sys.exit(status)

if __name__ == "__main__":
    main()
'''
DOMAINS=((0,1),)

class WholeProofTests(unittest.TestCase):
    def setUp(self):
        self.plan=parse_whole_schema(ORIGINAL,DOMAINS)
        self.manifest=self.plan.manifest()

    def verify(self,raw=ORIGINAL,projection=None,manifest=None):
        return verify_whole_schema(raw,self.plan.module.analysis_projection if projection is None else projection,
                                 self.manifest if manifest is None else manifest,DOMAINS)

    def test_exact_independent_reproof_and_full_inventory(self):
        self.assertEqual(self.verify(),(self.plan.program,self.plan.schema))
        self.assertEqual(b"".join(ORIGINAL[s["byte_start"]:s["byte_end"]] for s in self.manifest["spans"]),ORIGINAL)
        self.assertEqual([s["names"] for s in self.manifest["spans"] if s["kind"]=="function" and not s["selected"]],
                         [["dead"]])

    def test_future_directive_name_may_be_a_lexical_parameter(self):
        raw=ORIGINAL.replace(b"def update(i):\n    label, old = STATE[i]\n    STATE[i] = (label, 1)",
                             b"def update(print_function):\n    label, old = STATE[print_function]\n    STATE[print_function] = (label, 1)")
        plan=parse_whole_schema(raw,DOMAINS)
        self.assertEqual((plan.program,plan.schema),(self.plan.program,self.plan.schema))
        self.assertEqual(verify_whole_schema(raw,plan.module.analysis_projection,plan.manifest(),DOMAINS),
                         (plan.program,plan.schema))

    def test_forged_changed_source_and_projection_provenance(self):
        for field,value in (("execution_snapshot","analysis_projection"),("source_executed",True),
                            ("schema_version",True),("root","display"),("owner","another"),
                            ("parser_blueprint","display"),("source_sha256","0"*64),
                            ("analysis_projection_sha256","f"*64)):
            manifest=copy.deepcopy(self.manifest);manifest[field]=value
            with self.subTest(field=field),self.assertRaises(UnsupportedSource):
                self.verify(manifest=manifest)
        for index in range(len(self.manifest["spans"])):
            manifest=copy.deepcopy(self.manifest);manifest["spans"].pop(index)
            with self.subTest(missing=index),self.assertRaises(UnsupportedSource):
                self.verify(manifest=manifest)
        for field,value in (("selected",True),("dependencies",["STATE"]),("byte_start",True),
                            ("sha256","0"*64),("reason","reachable CLI dependency")):
            manifest=copy.deepcopy(self.manifest)
            row=next(s for s in manifest["spans"] if s["names"]==["dead"])
            row[field]=value
            with self.subTest(field=field),self.assertRaises(UnsupportedSource):
                self.verify(manifest=manifest)
        altered=self.plan.module.analysis_projection.replace(b"north",b"other")
        manifest=copy.deepcopy(self.manifest);manifest["analysis_projection_sha256"]=sha256(altered).hexdigest()
        with self.assertRaises(UnsupportedSource):
            self.verify(projection=altered,manifest=manifest)

    def test_even_unreachable_body_must_compile_without_diagnostics(self):
        old=b"return 1 + 1"
        for replacement in (b"return 1 is 1", b"break", b"continue", b"await 0", b"assert (1,2)"):
            # Preserve the physical line and every other declaration byte.
            # A perfectly rehashed omitted span still cannot authorize a
            # whole-original module that fails or warns while compiling.
            width=max(len(old),len(replacement))
            baseline=ORIGINAL.replace(old,old.ljust(width))
            plan=parse_whole_schema(baseline,DOMAINS)
            changed=baseline.replace(old.ljust(width),replacement.ljust(width))
            manifest=copy.deepcopy(plan.manifest())
            manifest["source_sha256"]=sha256(changed).hexdigest()
            row=next(s for s in manifest["spans"] if s["names"]==["dead"])
            row["sha256"]=sha256(changed[row["byte_start"]:row["byte_end"]]).hexdigest()
            with self.subTest(replacement=replacement),self.assertRaisesRegex(UnsupportedSource,"compile|syntax|diagnostic"):
                verify_whole_schema(changed,plan.module.analysis_projection,manifest,DOMAINS)

if __name__=="__main__": unittest.main()
