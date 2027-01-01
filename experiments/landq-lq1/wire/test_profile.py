"""Static profile regression tests; not differential source/target tests."""
import unittest
from codec import Codec,TransportRefusal,Rule
from lq_profile import bounds, R, S, M, actions_proof
from test_wire import field, record, ref, INT, BOOL, TEXT, col
C=M+"Change"
D={C:record(C,field("number",INT),field("head",TEXT),field("branch",TEXT),
           field("base",TEXT),field("fork",BOOL),field("first",BOOL),field("files",col("frozenset",TEXT)))}
D[S+"Land"]=record(S+"Land",field("members",col("tuple",ref(C))))
def change(number=1, files=(), **kw):
    d=dict(number=number,head="abc",branch="a",base="main",fork=False,first=False,files=["s",*files]); d.update(kw)
    return ["r",C,*d.values()]
class Profile(unittest.TestCase):
    def test_change_never_projects_to_number(self):
        c=Codec(D,ref(C),bounds=bounds())
        for field,v in [("head","xyz"),("branch","b"),("base","upstream"),
                        ("fork",True),("first",True),("files",["s","b"])]:
            self.assertFalse(c.equal(change(),change(**{field:v}) if field!="files" else change(files=["b"])))
        for v in [change(-1),change(files=["x"*65]),change(files=["a","b","c","d","e"])]:
            with self.assertRaises(TransportRefusal): c.encode(v)
    def test_aggregate_member_bound_and_duplicate_numbers(self):
        c=Codec(D,ref(S+"Land"),bounds=bounds())
        def make_batch(items): return ["r",S+"Land",["t",*items]]
        both=make_batch([change(4),change(4,branch="two")])
        self.assertEqual(c.decode(c.encode(both)),both)
        with self.assertRaises(TransportRefusal): c.encode(make_batch([]))
        with self.assertRaises(TransportRefusal): c.encode(make_batch([change()]*13))
        with self.assertRaisesRegex(TransportRefusal,"aggregate child bytes"):
            c.encode(make_batch([change(head="x"*128,branch="y"*128)]*10))
    def test_derived_ceiling_fits_all_output_variants(self):
        proof=actions_proof()
        self.assertEqual(len(proof),15)
        self.assertLessEqual(max(e['bytes'] for e in proof.values()),4096)
        self.assertLessEqual(max(e['cells'] for e in proof.values()),256)
        c=Codec(D,ref(S+"Land"),bounds=bounds())
        x=["r",S+"Land",["t",*([change()]*12)]]
        self.assertLessEqual(len(c.encode(x)),proof["Land"]["bytes"])
