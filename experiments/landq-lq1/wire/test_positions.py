import unittest
from codec import *
class Positions(unittest.TestCase):
    def test_fixed_tuple_gets_per_position_constraints(self):
        t={"kind":"tuple-fixed","items":[{"kind":"int"},{"kind":"int"}]}
        c=Codec({},t,root_rule=Rule(positions=(Rule(integer=(2,9)),Rule(integer=(1,3)))))
        self.assertEqual(c.decode(c.encode(["t",5,2])),["t",5,2])
        for bad in (["t",1,2],["t",3,6]):
            with self.assertRaises(TransportRefusal): c.encode(bad)
