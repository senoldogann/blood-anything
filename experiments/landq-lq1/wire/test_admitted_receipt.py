import copy
import unittest
from codec import FrameLimits, Rule, Codec, TransportRefusal
from domain import SourceAdmission, Guard, Clause, PredictedSourceError
from run_admitted import run, verify_reviewed_spans, load_evidence
from run_static import ref

class Receipt(unittest.TestCase):
    def test_receipt_separates_static_predicate_and_source_runtime(self):
        r=run()
        self.assertEqual(r["admitted_inputs"],34)
        self.assertEqual(r["typed_frames_sha256"],"4c88373fd63578da04359a19080d25326efadc293f57dadd5ab58b67f795924e")
        self.assertEqual(len(r["reviewed_spans"]),2)
        self.assertFalse(r["source_executed"])
        self.assertFalse(r["target_executed"])
        self.assertEqual(r["observed_source_errors"],0)

    def test_method_hash_and_bytes_are_independently_bound(self):
        layout,sources,_=load_evidence()
        bad=copy.deepcopy(layout); next(x for x in bad["diagnostics"] if x.get("scope","").endswith("SettlePolicy.__post_init__"))["span"]["sha256"]="0"*64
        with self.assertRaises(TransportRefusal): verify_reviewed_spans(bad,sources)
        bad_sources={k:v+b" " for k,v in sources.items()}
        # Outside the reviewed constructor bytes is not itself a constructor mutation;
        # flip a byte in the class range instead.
        name="landq.core.model.SettlePolicy"
        d=layout["definitions"][name]; p=d["path"]; pos=d["span"]["start"]
        bad_sources[p]=sources[p][:pos]+b" "+sources[p][pos+1:]
        with self.assertRaises(TransportRefusal): verify_reviewed_spans(layout,bad_sources)

    def test_generic_guard_not_sensitive_to_field_name_or_order(self):
        d={"trade.Range":{"kind":"record","name":"trade.Range","span":{"sha256":"1"*64},"deferred_methods":["__post_init__"],
                          "fields":[{"name":"ceiling","type":{"kind":"int"}},{"name":"floor","type":{"kind":"int"}}]}}
        g={"trade.Range":Guard("1"*64,"2"*64,"trade.BadRange",(Clause((("floor","ceiling"),),"floor <= ceiling"),))}
        gate=SourceAdmission(d,ref("trade.Range"),g)
        self.assertEqual(gate.admit(["r","trade.Range",10,2]),["r","trade.Range",10,2])
        with self.assertRaises(PredictedSourceError): gate.admit(["r","trade.Range",2,10])
        inline={**d["trade.Range"]}
        with self.assertRaises(TransportRefusal): SourceAdmission(d,inline,g)

    def test_exponential_rule_graph_refused_before_hashing(self):
        r=Rule()
        for _ in range(20): r=Rule(positions=(r,r))
        with self.assertRaisesRegex(TransportRefusal,"oversized rule"): Codec({},{"kind":"int"},root_rule=r)
