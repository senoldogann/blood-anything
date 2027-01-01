import unittest
from codec import *
from test_wire import DEFS,INT,TEXT,BOOL,ref,R,union,col

class Guards(unittest.TestCase):
    def test_domain_hash_separate_from_layout_and_order_independent(self):
        a,b=((R,"id"),Rule(integer=(2,7))),((R,"files"),Rule(count=(0,2)))
        def c(pairs): return Codec(DEFS,ref(R),bounds=dict(pairs))
        self.assertEqual(c([a,b]).domain_id,c([b,a]).domain_id)
        self.assertNotEqual(c([a]).domain_id,c([b]).domain_id)
        self.assertNotEqual(Codec(DEFS,TEXT,limits=FrameLimits(cells=4)).domain_id,Codec(DEFS,TEXT).domain_id)

    def test_wrong_limits_refused_instead_of_python_coercion(self):
        for lim in (FrameLimits(cells=True),FrameLimits(items=2.1),FrameLimits(bytes=5000)):
            with self.assertRaises(TransportRefusal): Codec(DEFS,INT,limits=lim)
        for rule in (Rule(count=(True,1)),Rule(text=-1),Rule(integer=(12,3)),Rule(inner=1)):
            with self.assertRaises(TransportRefusal): Codec(DEFS,INT,root_rule=rule)

    def test_no_unhashable_or_cross_scalar_set_members(self):
        for t in (col("list",INT),col("sequence",BOOL),union(INT,BOOL)):
            with self.assertRaises(TransportRefusal): Codec(DEFS,col("frozenset",t))
        self.assertEqual(Codec(DEFS,col("frozenset",ref(R))).decode(Codec(DEFS,col("frozenset",ref(R))).encode(["s"])),["s"])

    def test_invalid_or_excessive_schema_refused_cleanly(self):
        t=INT
        for _ in range(50): t=col("tuple",t)
        for root in ({"kind":"tuple"},t):
            with self.assertRaises(TransportRefusal): Codec(DEFS,root)
