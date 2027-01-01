"""Static plan assertions; never import, evaluate or run captured upstream source."""
import hashlib
import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from flow_plan import plan

SRC = Path(__file__).resolve().parents[1] / "fixtures" / "upstream" / "src"
S = "landq.core.settle."
B = "landq.core.bisect."
ROOTS = [S+"decide", S+"window_after", B+"halves_outcome", B+"keep_other_verdict", S+"blame_split"]

def real():
    files = sorted(SRC.rglob("*.py"))
    return {".".join(p.relative_to(SRC).with_suffix("").parts).removesuffix(".__init__"): p.read_bytes() for p in files}

def single(body, root="test"):
    return plan({"m":body.encode()}, ["m."+root])

def codes(report):
    return {entry["code"] for entry in report["blockers"]}

class FlowTests(unittest.TestCase):
    def test_exact_pinned_callable_closure(self):
        src = real(); self.assertEqual(len(src), 5); self.assertEqual(sum(map(len,src.values())),13829)
        self.assertEqual(hashlib.sha256(src[S[:-1]]).hexdigest(),"bd699f3352a3a003d5f916437b89e9076d17849cfbec83ae9aae03f11ad15655")
        r = plan(src, ROOTS)
        self.assertEqual(set(r.get("reachable",[])), set(ROOTS)|{S+"main_suspect",S+"red_action",S+"single_red_action"})
        self.assertEqual(r["blockers"], [])
        self.assertEqual(r["edges"][S+"decide"], [S+"red_action"])
        self.assertEqual(set(r["edges"][S+"red_action"]), {S+"blame_split", S+"main_suspect", S+"single_red_action"})
        self.assertIn(S+"named_files", r["excluded_functions"])
        self.assertIn("landq.core.model.Lane.__post_init__", r["excluded_functions"])
        self.assertFalse(r["executable"])
    def test_real_controls_and_full_equality_obligations(self):
        r=plan(real(),ROOTS); facts=r.get("facts",[])
        by=lambda q:{e["op"] for e in facts if e["owner"]==q}
        self.assertTrue({"list-comprehension","short-circuit-or","not-member","bit-and","tuple-spread"}<=by(S+"blame_split"))
        self.assertTrue({"for-in-order","set-comprehension","mapping-get-eager-default","bit-or","subtract"}<=by(S+"main_suspect"))
        self.assertTrue({"match-first","pattern-type","pattern-or","pattern-wildcard"}<=by(S+"window_after"))
        self.assertTrue({"tuple-consume","any-short-circuit","generator-deferred","if-expression","subscript"}<=by(S+"red_action"))
        self.assertEqual([e["target"] for e in facts if e["op"]=="mapping-get-eager-default"],["landq.core.settle.QueueFacts.lone_failures"])
        e=next(e for e in facts if e["op"]=="not-member" and e["owner"]==S+"blame_split")
        a,b,c,d=e["span"]; self.assertEqual(real()[S[:-1]].splitlines()[a-1][b:d], b"change not in suspects")
        self.assertIn("full-structural-equality",e["requires"])
    def test_deterministic_order_and_qualified_resolution(self):
        lib=b"def fun(n):\n    return n\n"; app=b"from lib import fun as f\ndef test(n):\n    return f(n)\n"
        r=plan({"main":app,"lib":lib}, ["main.test"])
        self.assertEqual(r.get("components"), [["lib.fun"],["main.test"]])
        self.assertEqual(r,plan({"lib":lib,"main":app}, ["main.test"]))
    def test_eager_argument_order_vs_conditional_execution(self):
        r=single("def a(): return 1\ndef b(): return 2\ndef add(a,b): return a+b\ndef test(c): return add(a(),b()) if c else b()")
        calls=[(x["target"],x["region"]) for x in r.get("facts",[]) if x["op"]=="call-local" and x["owner"]=="m.test"]
        self.assertEqual([q for q,_ in calls],["m.a","m.b","m.add","m.b"])
        self.assertNotEqual(calls[0][1],calls[3][1])
    def test_scc_recursion_blocks_without_loop_proof(self):
        r=single("def test(): return other()\ndef other(): return test()")
        self.assertIn("recursive-component",codes(r)); self.assertEqual(r["components"],[["m.other","m.test"]])
    def test_invalid_or_untracked_calls_are_not_silently_admitted(self):
        for body,code in [
            ("def test(f): return f(0)","dynamic-call"),
            ("def test(obj): return obj.get(0,1)","unproved-method"),
            ("def test(x): return eval(x)","unresolved-call"),
            ("def test(x): return (lambda: x)()","dynamic-call"),
            ("def test(x): return x.mutate()","unproved-method"),
            ("def test(x):\n    x[0] = 4\n    return x","nonlocal-write"),
            ("def test(x):\n    while x: pass\n    return 0","unsupported-statement"),
            ("def test(x):\n    def inner(): return x\n    return inner()","unsupported-statement"),
            ("def test(): return 1\nrewrite_globals()","module-executable"),
            ("def test(): return 1\ndef test(): return 2","ambiguous-binding"),
            ("def test(x=noisy()): return x","signature-evaluation"),
            ("@arbitrary\ndef test(): return 1","decorated-function"),
            ("def test(x): return [len(x) for len in x]","dynamic-call"),
            ("def test(x):\n    len=7\n    return len(x)","dynamic-call")]:
            with self.subTest(body=body): self.assertIn(code,codes(single(body)))
    def test_excluded_effect_is_visible_but_not_in_function_closure(self):
        r=single("def unused(): return open('a')\ndef test(x): return x")
        self.assertEqual(r.get("blockers"),[]); self.assertIn("m.unused",r["excluded_functions"])
        self.assertIn("unresolved-call",{x["code"] for x in r["excluded_blockers"]})
    def test_failure_on_missing_root_or_relative_star(self):
        self.assertIn("missing-root",codes(single("def other(): return 1")))
        self.assertIn("unsupported-import",codes(single("from somewhere import *\ndef test(): return 1")))
    def test_absolute_spans_match_hash_with_utf8_and_crlf(self):
        src="def pick(): return 1\r\ndef test(): return (8 if 'ç' else pick())\r\n".encode()
        r=plan({"m":src},["m.test"])
        call=next(f for f in r["facts"] if f["op"]=="call-local")
        a,b=call["raw_span"]; self.assertEqual(src[a:b],b"pick()")
        self.assertEqual(call["slice_sha256"],hashlib.sha256(src[a:b]).hexdigest())
    def test_reject_escaped_generators_implicit_hooks_and_decorator_effects(self):
        for body,code in [
           ("def test(items): return (i for i in items)","escaping-generator"),
           ("class Box:\n    def __init__(self): open('x')\ndef test(): return Box()","unproved-record"),
           ("class A:\n    pass\ndef test(x):\n    match x:\n        case A(): return 1","unproved-record"),
           ("def magic(): return 3\n@magic()\ndef ignored(): return 0\ndef test(): return 1","module-definition-evaluation"),
           ("def ignored(x=exec('x')): return x\ndef test(): return 1","module-definition-evaluation"),
           ("from dataclasses import dataclass\n@dataclass(frozen=True)\nclass Box:\n    field: int = exec('x')\ndef test(): return Box()","module-definition-evaluation"),
           ("def test(xs): return [len(x) for x in xs for len in xs]","comprehension-forward-binding"),
           ("def test(xs): return tuple(x for x in xs for x in xs)","comprehension-rebinding"),
           ("def key(): return 1\ndef test(): return key(1)","invalid-local-arguments"),
           ("def test(x): return x.__class__","unsupported-field")]:
            with self.subTest(body=body): self.assertIn(code,codes(single(body)))
    def test_argument_binding_accepts_keywords_and_rejects_duplicate_or_missing(self):
        for signature,call,valid in [
            ("p, /, q, *, k","1,2,k=3", True), ("p, /, q","p=1,q=2",False),
            ("x, y","1,x=2",False), ("x,y","x=1",False), ("x","2,y=3",False)]:
            r=single(f"def callee({signature}): return 1\ndef test(): return callee({call})")
            self.assertEqual("invalid-local-arguments" not in codes(r),valid)
    def test_shadowed_std_module_is_not_trusted(self):
        r=plan({"collections.abc":b"class Mapping: pass","m":b"from collections.abc import Mapping\ndef test(m:Mapping): return m.get('key',0)"},["m.test"])
        self.assertIn("shadowed-stdlib",codes(r))
    def test_dangling_alias_import_and_package_are_blocking(self):
        for modules,code in [
           ({"m":b"Alias=Left|Right\ndef test(): return 1"}, "unresolved-alias"),
           ({"m":b"from z import Missing\ndef test(): return 1","z":b"def exists(): return 1"}, "unresolved-import"),
           ({"m":b"from re import no_such_method\ndef test(): return 1"}, "unresolved-import"),
           ({"m":b"from pkg.sub import helper\ndef test(): return helper()","pkg.sub":b"def helper(): return 2"}, "missing-package-initializer"),
           ({"m":b"Alias=Late\nclass Late: pass\ndef test(): return 1"}, "unresolved-alias")]:
            with self.subTest(case=code): self.assertIn(code,codes(plan(modules,["m.test"])))
    def test_structure_limits_reject_without_partial_plan(self):
        from flow_plan import FlowResourceLimit
        for src in [b" "*262145, ("def test(x): return "+"+".join(["x"]*120)).encode()]:
            with self.assertRaises(FlowResourceLimit): plan({"m":src},["m.test"])
    def test_scc_partition_and_order_against_all_four_node_graphs_without_self_edges(self):
        from flow_plan import components
        vertices=tuple("abcd")
        pairs=[(u,v) for u in vertices for v in vertices if u!=v]
        for mask in range(1<<len(pairs)):
            graph={u:[] for u in vertices}
            for i,(u,v) in enumerate(pairs):
                if mask & (1<<i): graph[u].append(v)
            actual=components(graph)
            rank={v:i for i,comp in enumerate(actual) for v in comp}
            reach={u:set([u]+graph[u]) for u in vertices}
            for mid in vertices:
                for u in vertices:
                    if mid in reach[u]: reach[u]|=reach[mid]
            for u in vertices:
                for v in vertices:
                    self.assertEqual(rank[u]==rank[v],v in reach[u] and u in reach[v])
                    if v in reach[u]: self.assertLessEqual(rank[v],rank[u])
    def test_long_dependency_chain_is_stack_independent(self):
        from flow_plan import components
        names=[f"f{i:04}" for i in range(2500)]
        graph={v:[names[i+1]] if i+1<len(names) else [] for i,v in enumerate(names)}
        self.assertEqual(components(graph),[[v] for v in reversed(names)])
    def test_deterministic_for_multiple_roots(self):
        src=real(); self.assertEqual(json.dumps(plan(src,ROOTS),sort_keys=True),json.dumps(plan(dict(reversed(list(src.items()))),list(reversed(ROOTS))),sort_keys=True))

if __name__=="__main__": unittest.main()
