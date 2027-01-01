"""Full, typed static expectation checks. No supplied landq program runs."""
import json
from pathlib import Path
import sys
import unittest
HERE=Path(__file__).resolve().parents[1]
for directory in ("wire","schema","flow","lower","lower_decide"):
    sys.path.insert(0,str(HERE/directory))
from codec import Codec
from capture import inputs
from flow_plan import plan
from extract import extract_schema
from run_static import SIGNATURES, tag_fixture,bounds
from rich_lower import rich_program, rich_interpret, RichRefusal
ROOT="landq.core.settle."
ROOTS=[ROOT+"decide",ROOT+"blame_split"]

def corpus():
    return json.loads((HERE/"schema/layout.json").read_bytes()),json.loads((HERE/"fixtures/expectations.json").read_bytes())

def build(mods,layout,roots=ROOTS):
    return rich_program(mods,layout,plan(mods,roots), collection_bounds=bounds())

def encode_inout(defs,name,arguments,expectation):
    it,ir,ot,orr=SIGNATURES[name]
    c=Codec(defs,it,root_rule=ir,bounds=bounds()); o=Codec(defs,ot,root_rule=orr,bounds=bounds())
    return c.decode(c.encode(tag_fixture(it,arguments,defs))),o,o.encode(tag_fixture(ot,expectation,defs))

class RichChecks(unittest.TestCase):
    def test_exact_pinned_21_invocations_comparing_all_fields_as_bytes(self):
        layout,tests=corpus(); p=build(inputs(),layout); counts={"decide":0,"blame_split":0}
        for t in tests["tests"]:
            if not t["selected"]: continue
            for row in t["observations"]:
                name=row["root"]
                if name not in counts: continue
                args,codec,want=encode_inout(layout["definitions"],name,row["arguments"],row["expected"])
                with self.subTest(root=name,line=row["line"],occurrence=row["occurrence"]):
                    self.assertEqual(codec.encode(rich_interpret(p,ROOT+name,args)),want)
                counts[name]+=1
        self.assertEqual(counts,{"decide":18,"blame_split":3})
    def test_full_value_equality_duplicate_id_members_and_stable_partition(self):
        layout,tests=corpus()
        ch={"tag":"Change","number":7,"head":"a","branch":"x","base":"main","fork":False,"first":False,"files":["p"]}
        nonsuspect={**ch,"head":"b","fork":True,"files":["q"]}
        more={**ch,"head":"z"}
        args,codec,want=encode_inout(layout["definitions"],"blame_split",[[ch,nonsuspect,more],["p"]], [[nonsuspect,ch,more],1])
        self.assertEqual(codec.encode(rich_interpret(build(inputs(),layout),ROOT+"blame_split",args)),want)
    def test_real_mutation_changes_result_when_ast_changes(self):
        layout,tests=corpus(); mods=inputs(); mod=ROOT[:-1]
        mods[mod]=mods[mod].replace(b"len(members) // 2",b"len(members) // 3")
        files={"src/"+(m.replace(".","/")+("/__init__" if m in {"landq","landq.core"} else ""))+".py":src for m,src in mods.items()}
        alt=extract_schema(files); p=build(mods,alt,[ROOT+"blame_split"])
        ch={"tag":"Change","number":9,"head":"H","branch":"B","base":"main","fork":False,"first":False,"files":[]}
        args,codec,want=encode_inout(alt["definitions"],"blame_split",[[ch]*2,[]],[[ch]*2,0])
        self.assertEqual(codec.encode(rich_interpret(p,ROOT+"blame_split",args)),want)
    def test_source_pins_must_match_supplied_plan(self):
        layout,_=corpus(); mods=inputs(); f=plan(mods,ROOTS)
        mods[ROOT[:-1]]=mods[ROOT[:-1]].replace(b"len(outside) >= 2", b"len(outside) >= 3")
        with self.assertRaises((RichRefusal,ValueError)): rich_program(mods,layout,f)
    def test_unguarded_access_and_unsafe_concat_refused_not_runtime_scrapes(self):
        for body in ["return xs[0]", "return (*xs,*xs)"]:
            ty="int" if "xs[0]" in body else "tuple[int,...]"
            src=f"def f(xs: tuple[int,...]) -> {ty}:\n return PLACEHOLDER\n".replace("return PLACEHOLDER",body).encode()
            mods={"p":src}; layout=extract_schema({"src/p.py":src})
            with self.assertRaises((RichRefusal,ValueError)): build(mods,layout,["p.f"])
    def test_unbounded_union_is_not_a_proof_for_a_bounded_frame(self):
        layout,_=corpus(); mods=inputs()
        with self.assertRaisesRegex(RichRefusal,"union"):
            rich_program(mods,layout,plan(mods,ROOTS))
    def test_real_significance_of_first_test_and_distinct_outside_ids(self):
        layout,_=corpus(); p=build(inputs(),layout); defs=layout["definitions"]
        c={"tag":"Change","number":1,"head":"a","branch":"x","base":"main","fork":False,"first":False,"files":[]}
        result={"tag":"BatchResult","members":[c,c],"green":False,"infra":False,"failed_tests":["z","a","z"],"named_files":[]}
        f={"tag":"QueueFacts","main":"unknown","pre_red":[],"lone_failures":{"a":[2,3],"z":[1,4,5]},"infra_retries":0}
        pol={"tag":"SettlePolicy","max_infra_retries":0}
        for tests, expected in [(["z","a","z"],{"tag":"SuspectMain","test":"z","changes":[1,4,5]}),
                                (["a","z","a"],{"tag":"SuspectMain","test":"a","changes":[1,2,3]})]:
            args,codec,want=encode_inout(defs,"decide",[{**result,"failed_tests":tests},f,pol],expected)
            self.assertEqual(codec.encode(rich_interpret(p,ROOT+"decide",args)),want)
    def test_prepared_observer_is_reusable_and_not_a_stateful_execution(self):
        from rich_lower import prepare
        layout,tests=corpus(); defs=layout["definitions"]; p=build(inputs(),layout)
        runner=prepare(p,ROOT+"decide")
        cases=[o for t in tests["tests"] for o in t["observations"] if o["root"]=="decide"][:3]
        for o in cases+list(reversed(cases)):
            a,c,w=encode_inout(defs,"decide",o["arguments"],o["expected"])
            self.assertEqual(c.encode(runner(a)),w)
    def test_lazy_any_generator_never_checks_tail_after_first_true(self):
        from rich_lower import RichVM
        src=b"def has(xs: tuple[int,...]) -> bool:\n return any(x == 1 for x in xs)"
        mods={"p":src}; layout=extract_schema({"src/p.py":src}); p=build(mods,layout,["p.has"])
        class TraceVM(RichVM):
            def value(self,e):
                if e["op"]=="arg" and e["name"]=="x": seen.append(self.env["x"])
                return super().value(e)
        seen=[]; vm=TraceVM({"xs":["t",0,1,7,9]},p)
        self.assertEqual(vm.body(p["functions"]["p.has"]["body"]),(True,True)); self.assertEqual(seen,[0,1])
    def test_length_proof_cannot_cross_a_rebound_comprehension_binder(self):
        src=b"def f(xs: tuple[int,...], nested: tuple[tuple[int,...],...]) -> tuple[int,...]:\n if len(xs)>0:\n  return tuple(xs[0] for xs in nested)\n return xs"
        mods={"p":src}; layout=extract_schema({"src/p.py":src})
        with self.assertRaises((RichRefusal,ValueError)): build(mods,layout,["p.f"])
    def test_whole_function_local_shadow_refuses_read_before_binding(self):
        src=b"from enum import Enum\nclass E(Enum):\n A='a'\ndef f(b: bool) -> bool:\n if b:\n  E=1\n return E.A is E.A"
        mods={"p":src}; layout=extract_schema({"src/p.py":src})
        with self.assertRaises((RichRefusal,ValueError)): build(mods,layout,["p.f"])
    def test_unhashable_set_comprehension_cannot_return_a_valid_length(self):
        src=b"def f(xs: tuple[int,...]) -> bool:\n return not {[y for y in xs] for x in xs}"
        mods={"p":src}; layout=extract_schema({"src/p.py":src})
        with self.assertRaises((RichRefusal,ValueError)): build(mods,layout,["p.f"])
    def test_receipt_binds_static_fixtures_layout_and_each_admitted_domain(self):
        import hashlib
        from capture_rich import run
        _,raw=run(); r=json.loads(raw)
        digest=lambda p: hashlib.sha256((HERE/p).read_bytes()).hexdigest()
        self.assertEqual(r.get("fixture_sha256"),digest("fixtures/expectations.json"))
        self.assertEqual(r.get("layout_sha256"),digest("schema/layout.json"))
        self.assertEqual(r.get("fixture_provenance_sha256"),digest("fixtures/provenance.json"))
        for row in r["rows"]:
            for key in ("admission_id","input_domain_id","output_domain_id"):
                self.assertRegex(row.get(key,""),r"^[0-9a-f]{64}$")
            self.assertEqual(row["ir_output_sha256"],row["expected_sha256"])
    def test_dead_effect_rejected_and_no_bare_dynamic_method(self):
        for body in ["return xs.get(0,0)", "return xs[0]\\n    xs.clear()"]:
            b=("def probe(xs: tuple[int,...]) -> int:\n    "+body.replace("\\n","\n")+"\n").encode()
            mods={"p":b}; layout=extract_schema({"src/p.py":b})
            with self.assertRaises((RichRefusal,ValueError)): build(mods,layout,["p.probe"])

if __name__=="__main__": unittest.main()
