"""Public behavior tests. They import our codec, not upstream landq."""
import unittest
from codec import Codec, Rule, TransportRefusal, SourceError, FrameLimits

INT = {"kind": "int"}
BOOL = {"kind": "bool"}
TEXT = {"kind": "str"}
NONE = {"kind": "none"}
R = "pkg.Item"
E = "pkg.Mode"
def ref(s): return {"kind":"ref","name":s}
def col(k,t): return {"kind":k,"item":t}
def field(s,t): return {"name":s,"type":t,"span":[1,1],"default":None}
def record(s,*fields): return {"kind":"record","name":s,"fields":list(fields)}
def union(*xs): return {"kind":"union","items":list(xs)}
DEFS = {R: record(R, field("id",INT),field("name",TEXT),field("files",col("frozenset",TEXT))),
        E: {"kind":"enum","name":E,"members":[{"name":"RED","value":{"kind":"str","value":"red"}}]},
        "pkg.Empty":record("pkg.Empty"), "pkg.Out":{"kind":"alias","name":"pkg.Out","target":union(ref(R),ref("pkg.Empty"))}}
def item(n=4,name="hi",files=None):
    return ["r",R,n,name,["s",*(["b","a"] if files is None else files)]]
class Wire(unittest.TestCase):
    def test_exact_int_and_bool_and_signed_bounds(self):
        for t,bad in ((INT,True),(BOOL,0),(INT,2**31),(INT,-2**31-1),(INT,2.0)):
            with self.subTest(t=t,bad=bad), self.assertRaises(TransportRefusal):
                Codec(DEFS,t).encode(bad)
        self.assertEqual(Codec(DEFS,INT).decode(Codec(DEFS,INT).encode(-2**31)), -2**31)

    def test_closed_records_keep_all_fields_and_set_canonicalization(self):
        c=Codec(DEFS,ref(R))
        self.assertTrue(c.equal(item(),item(files=["a","b"])))
        self.assertFalse(c.equal(item(),item(name="different")))
        self.assertEqual(c.decode(c.encode(item())),item(files=["a","b"]))
        for bad in (["r",R,2,"hi"],item()+[False],["r","other",2,"hi",["s"]],item(files=["a","a"])):
            with self.subTest(bad=bad), self.assertRaises(TransportRefusal): c.encode(bad)

    def test_enum_optional_alias_and_unknown_variants(self):
        outer=Codec(DEFS,union(ref(E),NONE))
        self.assertIsNone(outer.decode(outer.encode(None)))
        self.assertEqual(outer.decode(outer.encode(["e",E,"RED"])),["e",E,"RED"])
        for bad in ("red",["e","other","RED"],["e",E,"red"]):
            with self.assertRaises(TransportRefusal): outer.encode(bad)
        c=Codec(DEFS,ref("pkg.Out"))
        self.assertFalse(c.equal(item(),["r","pkg.Empty"]))
        with self.assertRaises(TransportRefusal): c.encode(["r", "pkg.Unseen"])

    def test_collection_order_duplicates_and_kind(self):
        c=Codec(DEFS,col("sequence",TEXT))
        self.assertFalse(c.equal(["t","same"],["l","same"]))
        self.assertFalse(c.equal(["l","x","y"],["l","y","x"]))
        self.assertEqual(c.decode(c.encode(["l","x","x"])), ["l","x","x"])
        fixed=Codec(DEFS,{"kind":"tuple-fixed","items":[BOOL,INT]})
        for v in (["l",True,1],["t",1,True],["t",True]):
            with self.assertRaises(TransportRefusal): fixed.encode(v)
        self.assertEqual(fixed.decode(fixed.encode(["t",False,7])),["t",False,7])

    def test_map_pair_transport_rejects_duplicate_keys(self):
        c=Codec(DEFS,{"kind":"mapping","key":TEXT,"value":col("tuple",INT)})
        a=["m",["b",["t",8]],["a",["t",1,1]]]
        self.assertEqual(c.decode(c.encode(a)),["m",["a",["t",1,1]],["b",["t",8]]])
        for bad in (["m",["a",["t",1]],["a",["t",2]]],["m",["a",3]],{"a":[1]}):
            with self.assertRaises(TransportRefusal): c.encode(bad)

    def test_exact_bounds_include_header_escapes_and_newline(self):
        c=Codec(DEFS,TEXT)
        raw=c.encode('"\\')
        self.assertEqual(Codec(DEFS,TEXT,limits=FrameLimits(bytes=len(raw))).encode('"\\'),raw)
        with self.assertRaisesRegex(TransportRefusal,"bytes"):
            Codec(DEFS,TEXT,limits=FrameLimits(bytes=len(raw)-1)).encode('"\\')
        with self.assertRaisesRegex(TransportRefusal,"cells"):
            Codec(DEFS,ref(R),limits=FrameLimits(cells=5)).encode(item())
        self.assertEqual(Codec(DEFS,ref(R),limits=FrameLimits(cells=6)).encode(item()),Codec(DEFS,ref(R)).encode(item()))

    def test_field_and_inner_relational_guards(self):
        b={(R,"files"):Rule(count=(0,2),inner=Rule(text=4),content_bytes=6),
           (R,"id"):Rule(integer=(1,3))}
        c=Codec(DEFS,ref(R),bounds=b)
        self.assertEqual(c.decode(c.encode(item(2,files=["a","b"]))),item(2,files=["a","b"]))
        for bad in (item(4),item(2,files=["ab","b"]),item(2,files=["abcde"]),item(2,files=["a","b","c"])):
            with self.assertRaises(TransportRefusal): c.encode(bad)

    def test_decode_refuses_noncanonical_cross_schema_and_source_error_distinct(self):
        c=Codec(DEFS,ref(R))
        good=c.encode(item())
        self.assertEqual(c.decode(good),item(files=["a","b"]))
        for bad in (good.rstrip(), good.replace(b'"hi"', b'  "hi"'),good+b'\n',Codec(DEFS,ref(E)).encode(["e",E,"RED"]),b"{}"):
            with self.assertRaises(TransportRefusal): c.decode(bad)
        self.assertNotIsInstance(SourceError("pkg.PolicyError","invalid policy"),TransportRefusal)
        with self.assertRaises(TransportRefusal): c.encode(SourceError("pkg.PolicyError","invalid policy"))

    def test_cycles_and_ambiguous_union_or_unsafe_key_fail_closed(self):
        cyclic={"x":{"kind":"alias","name":"x","target":ref("x")}}
        for defs,root in ((cyclic,ref("x")),(DEFS,union(col("tuple",INT),col("tuple",TEXT))),
                          (DEFS,{"kind":"mapping","key":union(INT,BOOL),"value":TEXT})):
            with self.assertRaises(TransportRefusal): Codec(defs,root)

    def test_no_dynamic_execution_and_ascii_text_only(self):
        class Trap(list):
            def __iter__(self): raise AssertionError("ran user code")
        for t,bad in ((col("tuple",INT),Trap()),(TEXT,"a\nb"),(TEXT,"ş")):
            with self.assertRaises(TransportRefusal): Codec(DEFS,t).encode(bad)
