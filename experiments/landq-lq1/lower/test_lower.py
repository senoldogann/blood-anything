"""Static body lowering tests. No captured source modules are imported or run."""
import json
from pathlib import Path
import sys
import unittest

HOME = Path(__file__).resolve().parents[1]
for folder in ("flow", "schema", "wire", "lower"):
    sys.path.insert(0, str(HOME / folder))
from capture import inputs
from flow_plan import plan
from extract import extract_schema
from run_static import SIGNATURES, tag_fixture, bounds
from codec import Codec
from domain import admission_for, PredictedSourceError
from lowering import LoweringRefusal, lower_program, interpret

ROOTS = [
    "landq.core.settle.window_after",
    "landq.core.bisect.halves_outcome",
    "landq.core.bisect.keep_other_verdict",
]

def built(modules, roots, layout=None, **options):
    if layout is None:
        layout = extract_schema({"src/" + mod.replace(".", "/") + ".py": raw
                                 for mod, raw in modules.items()})
    return lower_program(modules, layout, plan(modules, roots), **options), layout

class LowerTests(unittest.TestCase):
    def test_three_actual_roots_against_frozen_static_expectations(self):
        layout = json.loads((HOME / "schema/layout.json").read_bytes())
        parameter_bounds={}
        result_bounds={}
        for q in ROOTS:
            i, ir, o, orule = SIGNATURES[q.rsplit(".",1)[-1]]
            if ir.positions:
                # The profile is external to the function body and positional.
                parameter_bounds[q] = {
                    idx:rule.integer for idx,rule in enumerate(ir.positions) if rule.integer is not None
                }
            if orule.integer:
                result_bounds[q] = orule.integer
        field_bounds={path:rule.integer for path,rule in bounds().items() if rule.integer is not None}
        program, _ = built(inputs(), ROOTS, layout,
                           parameter_bounds=parameter_bounds,field_bounds=field_bounds,
                           result_bounds=result_bounds)
        defs = layout["definitions"]
        expected = json.loads((HOME / "fixtures/expectations.json").read_bytes())
        qualified={q.rsplit(".",1)[-1]:q for q in ROOTS}
        counts = dict.fromkeys(qualified, 0)
        for t in expected["tests"]:
            for o in t["observations"]:
                name = o["root"]
                if name not in counts:
                    continue
                it, ir, ot, rr = SIGNATURES[name]
                ci = Codec(defs, it, root_rule=ir, bounds=bounds())
                co = Codec(defs, ot, root_rule=rr, bounds=bounds())
                inp = admission_for(defs,it,ir).admit(tag_fixture(it,o["arguments"],defs))
                self.assertEqual(ci.decode(ci.encode(inp)),inp)
                got = interpret(program, qualified[name], inp)
                want = tag_fixture(ot, o["expected"], defs)
                self.assertTrue(co.equal(got, want), f"{name}, upstream line {o['line']}")
                counts[name] += 1
        self.assertEqual(counts, {"window_after":6,"halves_outcome":4,"keep_other_verdict":3})
        self.assertEqual(program["roots"], sorted(ROOTS))

    def test_same_lowerer_changes_behavior_when_new_source_changes(self):
        def probe(raw):
            p, _ = built({"case": raw}, ["case.f"])
            return interpret(p, "case.f", ["t", -7])
        self.assertEqual(probe(b"def f(x: int) -> int:\n return min(10, x // 2)\n"), -4)
        self.assertEqual(probe(b"def f(x: int) -> int:\n return min(10, x // 3)\n"), -3)

    def test_new_nominal_names_and_keyword_order_not_special_cased(self):
        raw = b"""from dataclasses import dataclass
@dataclass(frozen=True)
class Out:
    value: int
    good: bool
def f(x: int, b: bool) -> Out:
    return Out(good=b, value=x)
"""
        program, _ = built({"case": raw}, ["case.f"])
        self.assertEqual(interpret(program, "case.f", ["t",7,True]), ["r","case.Out",7,True])

    def test_no_fallthrough_or_reachable_unsupported_operation(self):
        for raw in (
            b"def f(a: bool) -> bool:\n if a: return True\n",
            b"def f(a: bool) -> bool:\n return a if a else False\n",
            b"def f(a: bool) -> bool:\n return a\n print('effect')\n",
            b"def f(a: bool) -> int:\n return a\n",
            b"def f(a: int) -> int:\n return 1 // a\n",
            b"def f(a: int) -> int:\n return a // 0\n",
            b"def f(min: int) -> int:\n return min(1,2)\n",
            b"def f(a: int) -> bool:\n return a and True\n",
        ):
            with self.subTest(raw=raw):
                with self.assertRaises(LoweringRefusal):
                    built({"case": raw}, ["case.f"])

    def test_source_layout_binding_and_flow_binding(self):
        raw = b"def f(a: bool) -> bool:\n return a\n"
        modules={"case":raw}
        layout=extract_schema({"src/case.py":raw})
        report=plan(modules, ["case.f"])
        changed={"case":raw.replace(b"return a",b"return not a")}
        with self.assertRaises(LoweringRefusal):
            lower_program(changed, layout, report)
        changed_layout=extract_schema({"src/case.py":changed["case"]})
        with self.assertRaises(LoweringRefusal):
            lower_program(changed, changed_layout, report)

    def test_quarantined_module_cannot_admit_scalar_root(self):
        shadow=b"""from dataclasses import dataclass
@dataclass(frozen=True)
class Shadow:
    int: int = 7
    value: int = 2
def f(x: bool) -> bool:
    return x
"""
        modules={"bad":shadow}
        layout=extract_schema({"src/bad.py":shadow})
        report=plan(modules,["bad.f"])
        self.assertTrue(layout["modules"][0]["eager_initialization_quarantined"])
        self.assertEqual(report["blockers"],[])
        with self.assertRaisesRegex(LoweringRefusal,"quarantin"):
            lower_program(modules,layout,report)

    def test_import_of_quarantined_module_cannot_admit_scalar_root(self):
        bad=b"""from dataclasses import dataclass
@dataclass(frozen=True)
class Shadow:
    int: int = 7
    value: int = 2
"""
        good=b"from bad import Shadow\ndef f(x: bool) -> bool:\n return x\n"
        modules={"bad":bad,"good":good}
        layout=extract_schema({f"src/{k}.py":v for k,v in modules.items()})
        report=plan(modules,["good.f"])
        self.assertIn("bad",report["body_modules"])
        self.assertEqual(report["blockers"],[])
        with self.assertRaisesRegex(LoweringRefusal,"quarantin"):
            lower_program(modules,layout,report)

    def test_strict_input_kind(self):
        p, _ = built({"case":b"def f(b: bool) -> bool:\n return not b\n"}, ["case.f"])
        for bad in (["t",1],["t"],["l",True],["t",True,False]):
            with self.assertRaises(LoweringRefusal):
                interpret(p,"case.f",bad)

    def test_integer_result_range_refused_until_proved_by_declared_domain(self):
        source={"case":b"def f(x: int) -> int:\n return x + x\n"}
        with self.assertRaises(LoweringRefusal):
            built(source, ["case.f"])
        p, _ = built(source, ["case.f"], parameter_bounds={"case.f":{0:(0,10)}},
                     result_bounds={"case.f":(0,20)})
        self.assertEqual(interpret(p,"case.f",["t",10]),20)
        with self.assertRaises(LoweringRefusal):
            interpret(p,"case.f",["t",11])

    def test_bad_constructor_values_are_predicted_not_executed(self):
        layout=json.loads((HOME / "schema/layout.json").read_bytes())
        it,ir,_,_=SIGNATURES["window_after"]
        adm=admission_for(layout["definitions"],it,ir)
        p=["t",15,15,["r","landq.core.settle.Retry"],
           ["r","landq.core.model.WindowPolicy",7,6,2]]
        with self.assertRaises(PredictedSourceError):
            adm.admit(p)

if __name__ == "__main__":
    unittest.main()
