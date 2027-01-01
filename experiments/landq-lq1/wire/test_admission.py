"""Static constructor-domain tests: wire validity alone cannot admit runtime state."""
import unittest
from codec import Codec, Rule, FrameLimits, TransportRefusal, SourceError
from domain import PredictedSourceError, admission_for, SourceAdmission
from lq_profile import M, S, bounds
from run_static import HERE, load, ref, SIGNATURES, tag_fixture

D=load(HERE/"schema/layout.json")[0]["definitions"]
W=M+"WindowPolicy"; P=M+"SettlePolicy"
def constructor(q,*xs): return ["r",q,*xs]

class Admission(unittest.TestCase):
    def test_typed_frame_is_not_valid_source_state(self):
        codec=Codec(D,ref(W),bounds=bounds())
        gate=admission_for(D,ref(W))
        for bad in (constructor(W,0,1,1),constructor(W,12,10,1)):
            self.assertEqual(codec.decode(codec.encode(bad)),bad)
            with self.assertRaises(PredictedSourceError) as err: gate.admit(bad)
            self.assertIsInstance(err.exception,SourceError)
            self.assertEqual(err.exception.source_type,M+"PolicyError")
            self.assertEqual(err.exception.constructor,W)
            self.assertFalse(err.exception.observed)
        good=constructor(W,1,1,0)
        self.assertEqual(gate.admit(good),good)

    def test_negative_policy_predicted_not_structural_or_wire_error(self):
        for q,bad in ((P,constructor(P,-1)),(W,constructor(W,1,2,-1))):
            with self.assertRaises(PredictedSourceError): admission_for(D,ref(q)).admit(bad)
        self.assertEqual(admission_for(D,ref(P)).admit(constructor(P,0)),constructor(P,0))
        for q,bad in ((P,constructor(P,True)),(P,constructor(P,-2**31-1)),(P,constructor(P,1000001)),
                      (W,constructor(W,0,4097,1)),(W,constructor(W,1,2))):
            with self.assertRaises(TransportRefusal): admission_for(D,ref(q)).admit(bad)

    def test_nested_policy_admission_and_no_mutation_alias(self):
        i,r,_,_=SIGNATURES["window_after"]
        gate=admission_for(D,i,r)
        v=["t",8,8,constructor(S+"Retry"),constructor(W,2,16,2)]
        got=gate.admit(v)
        self.assertEqual(got,v)
        v[-1][2]=0
        self.assertEqual(got[-1],constructor(W,2,16,2))
        with self.assertRaises(PredictedSourceError): gate.admit(v)

    def test_unknown_deferred_methods_or_stale_guard_not_admitted(self):
        src={"kind":"record","name":"pkg.Foo","span":{"sha256":"a"*64},
             "deferred_methods":["__post_init__"],"fields":[{"name":"n","type":{"kind":"int"}}]}
        with self.assertRaises(TransportRefusal): SourceAdmission({"pkg.Foo":src},ref("pkg.Foo"),{})
        stripped={**D,W:{**D[W],"deferred_methods":[]}}
        with self.assertRaises(TransportRefusal): admission_for(stripped,ref(W))
        stale={**D,W:{**D[W],"span":{"sha256":"b"*64}}}
        with self.assertRaises(TransportRefusal): admission_for(stale,ref(W))
        strange={**D,W:{**D[W],"fields":[{**f,"type":{"kind":"bool"}} if f["name"]=="minimum" else f for f in D[W]["fields"]]}}
        with self.assertRaises(TransportRefusal): admission_for(strange,ref(W))

    def test_every_static_fixture_admitted(self):
        d,_=load(HERE/"fixtures/expectations.json")
        gates={root:admission_for(D,i,r) for root,(i,r,_,_) in SIGNATURES.items()}
        count=0
        for t in d["tests"]:
            for o in t.get("observations",[]):
                root=o["root"]; i,r,_,_=SIGNATURES[root]
                got=gates[root].admit(tag_fixture(i,o["arguments"],D))
                expected=Codec(D,i,root_rule=r,bounds=bounds())
                self.assertEqual(expected.encode(got),expected.encode(tag_fixture(i,o["arguments"],D)))
                count+=1
        self.assertEqual(count,34)

class Snapshots(unittest.TestCase):
    def test_caller_rule_and_limits_alias_cannot_change_existing_gate(self):
        lim=FrameLimits(text=3); r=Rule(text=3)
        c=Codec({},{"kind":"str"},root_rule=r,limits=lim)
        domain=c.domain_id
        for x in (lim,r): object.__setattr__(x,"text",10)
        with self.assertRaises(TransportRefusal): c.encode("four")
        self.assertEqual(domain,c.domain_id)

    def test_nested_and_shared_field_rules_detached(self):
        n=Rule(text=2); count=Rule(count=(0,2),inner=n)
        q="pkg.Holder"; defs={q:{"kind":"record","name":q,"fields":[{"name":"tags","type":{"kind":"tuple","item":{"kind":"str"}}}]}}
        boundary={(q,"tags"): count}
        c=Codec(defs,ref(q),bounds=boundary)
        self.assertEqual(c.decode(c.encode(constructor(q,["t","ok"]))),constructor(q,["t","ok"]))
        object.__setattr__(n,"text",5)
        object.__setattr__(count,"count",(0,5))
        boundary[(q,"tags")]=Rule()
        for bad in (["t","long"],["t","a","b","c"]):
            with self.assertRaises(TransportRefusal): c.encode(constructor(q,bad))

if __name__=="__main__": unittest.main()
