"""Consume static output from sibling fixture and schema owners. Never import fixture code."""
import unittest
from run_static import run
class FixtureWire(unittest.TestCase):
    def test_pinned_static_fixtures_round_trip_as_full_inputs_and_outputs(self):
        r=run()
        self.assertEqual(r["roots"],{'decide':18,'window_after':6,'blame_split':3,'halves_outcome':4,'keep_other_verdict':3})
        self.assertEqual(r['roundtrips'],68)
        self.assertEqual(r['selected_tests'],16)
        self.assertEqual(r['exec_source'],False)
        self.assertEqual(r['exec_target'],False)
        self.assertTrue(all(x['input_bytes']>75 and x['output_bytes']>75 for x in r['observations']))
