"""Operations use closed typed values, no user callback or Python object equality."""
import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import collections_ir as c

class Collections(unittest.TestCase):
    def test_set_operations_and_equality_follow_contents_not_order(self):
        a=["s",2,3,1]; b=["s",4,1,3]
        self.assertTrue(c.same(c.setop("union",a,b),["s",1,2,3,4]))
        self.assertTrue(c.same(c.setop("intersect",a,b),["s",1,3]))
        self.assertTrue(c.same(c.setop("difference",a,b),["s",2]))
        self.assertTrue(c.same(["r","q.R",a,["t",1,2]],["r","q.R",["s",3,2,1],["t",1,2]]))
        self.assertFalse(c.same(["t",1],["l",1]))
        self.assertFalse(c.same(["r","q.R",1],["r","q.U",1]))
        self.assertFalse(c.same(True,1))
    def test_map_get_cannot_invoke_a_callback_or_coerce_keys(self):
        self.assertEqual(c.lookup(["m",["b",["s",1]],["a",["s",2]]],"b",["s"]),["s",1])
        self.assertEqual(c.lookup(["m",["b",["s",1]]],"absent",["s"]),["s"])
        with self.assertRaises(c.RichRefusal): c.lookup({"b":1},"b",["s"])
    def test_collection_size_and_duplicate_values_must_not_be_silently_truncated(self):
        with self.assertRaises(c.RichRefusal): c.values(["t",*list(range(33))],("t",))
        with self.assertRaises(c.RichRefusal): c.lookup(["m",["a",1],["a",2]],"a",0)
        self.assertEqual(c.make_set([2,2,1]),["s",1,2])
    def test_out_of_bounds_indices_cannot_be_confused_with_valid_data(self):
        with self.assertRaises(c.RichRefusal): c.index(["t",7],2)
        with self.assertRaises(c.RichRefusal): c.index(["t",7],True)
        self.assertEqual(c.index(["t",7,8],0),7)
if __name__=="__main__": unittest.main()
