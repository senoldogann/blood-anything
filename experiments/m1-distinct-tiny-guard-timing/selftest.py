"""Pure gates for the experiment harness; no compiler/source process."""
import importlib.util
import hashlib
import json
import stat
from contextlib import ExitStack, contextmanager
from types import SimpleNamespace
from unittest import mock
from pathlib import Path
import sys
import unittest


def load_measure():
    spec = importlib.util.spec_from_file_location("m1_measure", Path(__file__).with_name("measure.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_pure(m, original, snippet, driver, proof_record, own_driver):
    class Tests(unittest.TestCase):
        def test_fixed_source_variants_and_proof(self):
            cli,timed=m.source_variants(original,snippet,driver)
            self.assertEqual(cli["A"],original)
            left=original.index(b"priv fn m1_distinct(")
            right=original.index(b"priv fn m1_filter_present(")
            self.assertEqual(cli["C"][:left],original[:left])
            self.assertEqual(cli["C"][left+len(snippet):],original[right:])
            self.assertEqual(proof_record["candidate_materialized"],2593)
            self.assertEqual(proof_record["candidate_abstract_work"],21208)
            self.assertEqual(proof_record["bitmap_u64_words"],157)
            self.assertEqual((proof_record["linear_cutoff"],proof_record["linear_max_comparisons"]),(8,28))
            self.assertEqual(set(timed),{"A","C"})
            for args in ((original + b"\n",snippet,driver),
                         (original,snippet+b"\n",driver),
                         (original,snippet,driver+b"\n")):
                with self.assertRaises(m.Gate):
                    m.source_variants(*args)

        def test_exact_cell_inventory_distinct_oracle_and_holdouts(self):
            leaves=("E","S16","S17","B32","R32","Q64","D64","L64","H64","O64","M64","C64")
            self.assertEqual(tuple(name for mode,name in m.cells() if mode=="distinct"),leaves)
            self.assertEqual(tuple(name for mode,name in m.cells() if mode=="tiny-distinct"),("N1","N4","N7","N8","N9","N10"))
            self.assertEqual(len(set(m.cells())),26)
            self.assertEqual(2*len(m.cells())+6,58)
            self.assertEqual(len(m.holdouts()),49)
            self.assertEqual(len(set(m.holdouts())),49)
            self.assertEqual(len(m.correctness_cells()),75)
            self.assertEqual(len(set(m.correctness_cells())),75)
            self.assertEqual(64*len(m.correctness_cells()),4800)
            counts=(0,16,17,32,32,1,2,64,64,48,48,64)
            for name,count in zip(leaves,counts):
                a0,b0,a1,b1,g0,g1=m.cell_vectors(("distinct",name))
                self.assertEqual((b0,b1),((),()))
                self.assertEqual(a1,a0[::-1])
                self.assertEqual((len(g0),len(g1)),(count,count))
            for cell in m.correctness_cells():
                a0,b0,a1,b1,g0,g1=m.cell_vectors(cell)
                for vector in (a0,b0,a1,b1,g0,g1):
                    self.assertLessEqual(len(vector),64)
                    self.assertTrue(all(0<=x<=9999 for x in vector))
                if cell[0]!="root":
                    # Independent first-position predicate, not bitmap or
                    # the implementation's hash-set-based distinct oracle.
                    self.assertEqual(g0,tuple(x for i,x in enumerate(a0) if x not in a0[:i]))
                    self.assertEqual(g1,tuple(x for i,x in enumerate(a1) if x not in a1[:i]))
                self.assertLessEqual(len(m.driver_args(cell,0,64)),329)
            self.assertTrue(m.noncontrol(("root","T")))
            self.assertTrue(m.noncontrol(("root","Q")))
            self.assertTrue(m.noncontrol(("distinct","Q64")))
            self.assertFalse(m.noncontrol(("root","E")))
            self.assertFalse(m.noncontrol(("distinct","E")))
            self.assertTrue(m.noncontrol(("tiny-distinct","N1")))

        def test_fixed_tiny_guard_preserves_exact_linear_body_and_old_bitmap(self):
            old = original[original.index(b"priv fn m1_distinct("):original.index(b"priv fn m1_filter_present(")]
            exact_loop = b"    for x in values {\n        if !out.contains(x) { out.push(x) }\n    }\n"
            self.assertEqual(old.count(exact_loop),1)
            guard = b"    if values.len() <= 8u64 {\n"
            self.assertEqual(snippet.count(guard),1)
            guard_body = b"".join(b"    "+line for line in exact_loop.splitlines(keepends=True))
            self.assertIn(guard+guard_body+b"        return out\n    }\n",snippet)
            self.assertLess(snippet.index(guard),snippet.index(b"    let seen: [u64; 157]"))
            self.assertEqual(snippet.count(b"Vec.with_capacity<i32>(values.len())"),1)
            self.assertEqual(snippet.count(b"let seen: [u64; 157] = [0u64; 157]"),1)
            self.assertEqual(snippet.count(b"if x < 0i32 || x > 9999i32"),1)
            self.assertIn(b"if tiny { 10i32 }",driver)
            self.assertEqual(driver.count(b"if tiny { 10i32 }"),2)

        def test_adjacent_transition_vectors_have_fixed_order_gold_and_floors(self):
            expected={
                "N7":((63,64,0,63,9999,64,128),(63,64,0,9999,128),(128,64,9999,63,0)),
                "N8":((63,64,0,63,9999,64,128,0),(63,64,0,9999,128),(0,128,64,9999,63)),
                "N9":((63,64,0,63,9999,64,128,0,1),(63,64,0,9999,128,1),(1,0,128,64,9999,63)),
                "N10":((63,64,0,63,9999,64,128,0,1,9999),(63,64,0,9999,128,1),(9999,1,0,128,64,63)),
            }
            for name,(v,g0,g1) in expected.items():
                cell=("tiny-distinct",name)
                self.assertIn(name,m.tiny_vectors())
                self.assertEqual(m.cell_vectors(cell),(v,(),v[::-1],(),g0,g1))
                self.assertTrue(m.noncontrol(cell))
                self.assertEqual(m.driver_args(cell,1000,512000)[:3],("1","1000","512000"))
                p,cp=self.synthetic_pilot()
                p[cell]["C"]["elapsed_ns"]=15624
                with self.assertRaisesRegex(m.Gate,"pilot-no-timer-budget-fit"):
                    m.choose_schedule(p,cp)

        def test_transition_ownership_and_root_correctness_inventory(self):
            self.assertTrue(callable(getattr(m,"transition_rows",None)))
            rows=m.transition_rows()
            self.assertEqual(len(rows),32)
            self.assertEqual(len({(n,pattern,direction) for n,pattern,direction,*_ in rows}),32)
            for n,pattern,direction,v,a,b,leaf,root in rows:
                self.assertIn(n,(7,8,9,10))
                self.assertIn(pattern,("equal-high","alternating","unique-high","fixed"))
                self.assertIn(direction,("forward","reverse"))
                self.assertEqual(n,len(v))
                self.assertEqual(v,a+b)
                self.assertEqual((len(a),len(b)),(n//2,n-n//2))
                self.assertEqual(leaf,tuple(x for i,x in enumerate(v) if x not in v[:i]))
                self.assertEqual(root,tuple(x for x in leaf if (x in a)!=(x in b)))
                if pattern=="equal-high": self.assertEqual(v,(9999,)*n)
                if pattern=="alternating": self.assertEqual(set(v),{0,9999})
                if pattern=="unique-high": self.assertEqual(set(v),set(range(10000-n,10000)))
            for n in (7,8,9,10):
                for pattern in ("equal-high","alternating","unique-high","fixed"):
                    pair=[r for r in rows if r[:2]==(n,pattern)]
                    self.assertEqual(pair[0][3][::-1],pair[1][3])
            # Both arms have the same direct pure probes/gold, with explicit
            # separate A-compatible signed tiny private-domain checks.
            cli,_=m.source_variants(original,snippet,driver)
            a,c=(m.ownership_source(arm,source,own_driver) for arm,source in cli.items())
            for source in (a,c):
                self.assertEqual(source.count(b"let result = m1_probe_case("),10)
                self.assertEqual(source.count(b"let result = m1_c2_transition("),32)
                self.assertIn(b"let private_tiny: Vec<i32> = [-1i32, 10000i32, -1i32]",source)
                self.assertIn(b"let tiny_gold: Vec<i32> = [-1i32, 10000i32]",source)
                self.assertIn(b"if tiny_result != tiny_gold",source)
            self.assertIn(b"let low: Vec<i32> = [0i32, 1i32, 2i32, 3i32, 4i32, 5i32, 6i32, 7i32, -1i32]",c)
            self.assertIn(b"let high: Vec<i32> = [0i32, 1i32, 2i32, 3i32, 4i32, 5i32, 6i32, 7i32, 10000i32]",c)
            self.assertNotIn(b"let invalid_high = try",a)
            self.assertIn(b"let invalid_high = try",c)

        def test_bounded_numeric_metrics_and_cpu_parser(self):
            cell=("root","O")
            fields=[b"M1BENCH",b"0",b"200",b"2000",
                    str(m.expected_checksum(cell,2000)).encode(),b"1000000",
                    b"8",b"128",b"4",b"1",b"64",b"2",b"2",b"80",b"3",b"none",b"4096"]
            wire=b"\t".join(fields)+b"\n"
            got=m.decode_metrics(wire,cell,200,2000,2_000_000)
            self.assertEqual(got["elapsed_ns"],1000000)
            self.assertEqual(got["single0"],[1,64,2])
            self.assertEqual(got["single1"],[2,80,3])
            self.assertIsNone(got["rss_bytes"])
            malformed=[wire+b"\n",wire.replace(b"\n",b"\r\n"),wire[:-1],
                       wire.replace(b"M1BENCH",b"PRIVATE_SENTINEL"),
                       wire.replace(b"\t1000000\t",b"\t18446744073709551616\t"),
                       wire.replace(b"\t1000000\t",b"\t5000000001\t"),
                       wire.replace(b"\t1000000\t",b"\t01\t"),
                       wire.replace(b"\t1000000\t",b"\t1.0\t"),
                       wire.replace(b"\tnone\t",b"\t0\t"),
                       wire.replace(fields[4],b"0",1)]
            for raw in malformed:
                with self.assertRaises(m.Gate):
                    m.decode_metrics(raw,cell,200,2000,2_000_000)
            self.assertEqual(m.decode_time(b"0.10\t0.02\t4096\n",200_000_000),
                             {"user_centiseconds":10,"sys_centiseconds":2,"max_rss_kib":4096})
            for raw in (b"NaN\t0.00\t4096\n", b"0.01\t0.01\t0\n",
                        b"1.99\t2.99\t4096\n", b"0.01\t0.01\t4096\nextra"):
                with self.assertRaises(m.Gate):
                    m.decode_time(raw,200_000_000)

        def synthetic_pilot(self, main=125000,tiny=31250,wall=2_000_000):
            pilots={cell:{arm:{"elapsed_ns":tiny if cell[0]=="tiny-distinct" else main,
                               "parent_wall_ns":wall} for arm in ("A","C")} for cell in m.cells()}
            cp={name:{arm:{"parent_wall_ns":1000000} for arm in ("A","C")}
                for name in ("T","O","M")}
            return pilots,cp

        def test_preregistered_schedule_exact_counts_and_tiny_floor(self):
            p,cp=self.synthetic_pilot()
            schedule=m.choose_schedule(p,cp)
            self.assertEqual((schedule["main_iterations"],schedule["tiny_iterations"]),(64000,256000))
            p["root","Q"]["A"]["elapsed_ns"]=124999
            p["tiny-distinct","N1"]["C"]["elapsed_ns"]=31249
            schedule=m.choose_schedule(p,cp)
            self.assertEqual((schedule["main_iterations"],schedule["tiny_iterations"]),(128000,512000))
            swapped={cell:{"A":r["C"],"C":r["A"]} for cell,r in p.items()}
            self.assertEqual(m.choose_schedule(p,cp),m.choose_schedule(swapped,cp))
            p["tiny-distinct","N1"]["C"]["elapsed_ns"]=15624
            with self.assertRaises(m.Gate):
                m.choose_schedule(p,cp)
            p,cp=self.synthetic_pilot(main=62500)
            self.assertEqual(m.choose_schedule(p,cp)["main_iterations"],128000)
            p["distinct","Q64"]["A"]["elapsed_ns"]=62499
            self.assertEqual(m.choose_schedule(p,cp)["main_iterations"],160000)
            p["distinct","Q64"]["A"]["elapsed_ns"]=49999
            self.assertEqual(m.choose_schedule(p,cp)["main_iterations"],192000)
            p["distinct","Q64"]["A"]["elapsed_ns"]=41666
            with self.assertRaises(m.Gate):
                m.choose_schedule(p,cp)
            p,cp=self.synthetic_pilot(wall=1_000_000_000)
            with self.assertRaises(m.Gate):
                m.choose_schedule(p,cp)
            p,cp=self.synthetic_pilot()
            del p["root","T"]
            with self.assertRaises(m.Gate):
                m.choose_schedule(p,cp)
            keys=m.expected_sample_keys()
            self.assertEqual(len(keys),600)
            self.assertEqual(len(set(keys)),600)
            self.assertEqual(sum(mode=="tiny-distinct" for mode,*_ in keys),144)
            self.assertEqual(sum(mode=="startup" for mode,*_ in keys),72)
            self.assertEqual(m.MAX_CALLS,148108000)

        def test_final_capacity_grid_is_smallest_fresh_timer_fit_and_preserves_budget(self):
            self.assertEqual(m.MEASURE_ITERATIONS,(64000,128000,160000,192000))
            self.assertEqual(m.TINY_ITERATIONS,(256000,512000))
            self.assertEqual((m.MIN_NS,m.PILOT_TARGET_NS,m.MEASURE_BUDGET_NS,m.PROJECTED_BUDGET_NS),
                             (2_000_000,4_000_000,300_000_000_000,240_000_000_000))
            for elapsed,n in ((125000,64000),(124999,128000),(62500,128000),
                              (62499,160000),(50000,160000),(49999,192000),(41667,192000)):
                p,cp=self.synthetic_pilot(main=elapsed,tiny=15625,wall=1_000_000)
                chosen=m.choose_schedule(p,cp)
                self.assertEqual((chosen["main_iterations"],chosen["tiny_iterations"]),(n,512000))
                swapped={cell:{"A":r["C"],"C":r["A"]} for cell,r in p.items()}
                self.assertEqual(chosen,m.choose_schedule(swapped,cp))
            p,cp=self.synthetic_pilot(main=41666,tiny=15625,wall=1_000_000)
            with self.assertRaisesRegex(m.Gate,"pilot-no-timer-budget-fit"):
                m.choose_schedule(p,cp)
            p,cp=self.synthetic_pilot(main=50000,tiny=15625,wall=5_000_000)
            with self.assertRaisesRegex(m.Gate,"pilot-no-timer-budget-fit"):
                m.choose_schedule(p,cp)

        def test_benchmark_iteration_allowlist_does_not_widen_vector_transport(self):
            for mode,name,n in (("root","E",64000),("distinct","L64",128000),
                                ("root","T",160000),("distinct","S16",192000),
                                ("tiny-distinct","N1",256000),("tiny-distinct","N8",512000)):
                argv=m.driver_args((mode,name),1000,n)
                self.assertEqual(argv[:3],(str(m.MODE[mode]),"1000",str(n)))
            for cell,warm,n in ((("root","E"),1000,256000),(("tiny-distinct","N1"),1000,64000),
                                 (("root","E"),0,"64"),(("root","E"),False,64),
                                 (("distinct","L64"),1000,512000),(("tiny-distinct","N8"),200,512000),
                                 (("root","T"),200,160000),(("distinct","S16"),0,192000),
                                 (("tiny-distinct","N8"),1000,160000),(("tiny-distinct","N10"),1000,192000)):
                with self.assertRaises(m.Gate):
                    m.driver_args(cell,warm,n)
            self.assertEqual(len(set(m.driver_invalid_args())),len(m.driver_invalid_args()))
            self.assertIn(("0","0","0064")+("0",)*6,m.driver_invalid_args())
            adjacent=m.transition_invalid_args()
            self.assertEqual(len(adjacent),4)
            self.assertEqual(len(set(adjacent)|set(m.driver_invalid_args())),28)
            for args in adjacent:
                self.assertEqual(args[:2],("1","1000"))
                self.assertIn(args[2],("256000","512000"))
            capacity=m.capacity_invalid_args()
            self.assertEqual(len(capacity),8)
            self.assertEqual(len(set(capacity)|set(adjacent)|set(m.driver_invalid_args())),36)
            self.assertIn(b'if token == "160000" { return .Some(160000i32) }',driver)
            self.assertIn(b'if token == "192000" { return .Some(192000i32) }',driver)
            for value in (64000,128000,160000,192000,256000,512000):
                with self.assertRaises(m.Gate):
                    m.argv_vec((value,))

        def complete_rows(self):
            p,cp=self.synthetic_pilot()
            schedule=m.choose_schedule(p,cp)
            rows=[]
            for key in m.expected_sample_keys():
                mode,name,pair,ord,arm=key
                if mode=="startup":
                    metrics={"parent_wall_ns":600000}
                else:
                    n=schedule["tiny_iterations"] if mode=="tiny-distinct" else schedule["main_iterations"]
                    elapsed=2500000
                    if arm=="C" and mode=="distinct" and name in ("L64","O64"):
                        elapsed=2000000
                    metrics={"parent_wall_ns":5_000_000,"elapsed_ns":elapsed,"iterations":n,
                             "warmup":1000,"checksum":m.expected_checksum((mode,name),n),
                             "heap_allocs":n,"heap_bytes":n*4,"buffer_copies":0,"max_rss_kib":1,
                             "rss_bytes":1024,"peak_rss_bytes":1024,
                             "user_centiseconds":0,"sys_centiseconds":0,"single0":[1,4,0],
                             "single1":[1,4,0]}
                rows.append({"key":key,"metrics":metrics})
            return schedule,rows

        def test_exact_complete_rows_and_primary_floor(self):
            schedule,rows=self.complete_rows()
            self.assertEqual(len(m.summary(rows,schedule)),29)
            for mutate in ("missing","duplicate","reordered","iteration","warmup","checksum","floor","nonfinite","wall"):
                broken=[{"key":r["key"],"metrics":dict(r["metrics"])} for r in rows]
                if mutate=="missing": broken.pop()
                elif mutate=="duplicate": broken[-1]=broken[0]
                elif mutate=="reordered": broken[:2]=broken[:2][::-1]
                else:
                    row=next(r for r in broken if r["key"][:2]==("root","Q"))
                    key={"iteration":"iterations","warmup":"warmup","checksum":"checksum",
                         "floor":"elapsed_ns","nonfinite":"heap_bytes","wall":"parent_wall_ns"}[mutate]
                    row["metrics"][key]={"iteration":128000,"warmup":200,"checksum":1,
                                          "floor":1999999,"nonfinite":float("nan"),"wall":7_000_000_001}[mutate]
                with self.assertRaises(m.Gate,msg=mutate):
                    m.summary(broken,schedule)

            for name in ("N7","N8","N9","N10"):
                broken=[{"key":r["key"],"metrics":dict(r["metrics"])} for r in rows]
                next(r for r in broken if r["key"][:2]==("tiny-distinct",name))["metrics"]["elapsed_ns"]=1999999
                with self.assertRaises(m.Gate,msg=name):
                    m.summary(broken,schedule)

        def test_candidate_gate_no_cherry_pick_allocation_or_regression(self):
            schedule,rows=self.complete_rows()
            complete=m.candidate_gate(rows,schedule)
            self.assertTrue(complete["eligible_for_replication"])
            self.assertFalse(complete["production_accepted"])
            self.assertTrue(complete["replication_required"])
            for report in m.summary(rows,schedule):
                if report.get("control") is True:
                    self.assertNotIn("paired_median_A_over_C",report)
            startup_ok=[{"key":r["key"],"metrics":dict(r["metrics"])} for r in rows]
            for r in startup_ok:
                if r["key"][0]=="startup" and r["key"][-1]=="C":
                    r["metrics"]["parent_wall_ns"]=650000
            self.assertTrue(m.candidate_gate(startup_ok,schedule)["eligible_for_replication"])
            boundary=[{"key":r["key"],"metrics":dict(r["metrics"])} for r in rows]
            for r in boundary:
                mode,name,_,_,arm=r["key"]
                if (mode,name)==("root","Q"):
                    r["metrics"]["elapsed_ns"]=2375000 if arm=="A" else 2500000
                if mode=="startup":
                    r["metrics"]["parent_wall_ns"]=900000 if arm=="A" else 1000000
                if mode=="distinct" and name in ("L64","O64"):
                    r["metrics"]["elapsed_ns"]=2300000 if arm=="A" else 2000000
            self.assertTrue(m.candidate_gate(boundary,schedule)["eligible_for_replication"])
            for r in boundary:
                if r["key"][:2]==("root","Q") and r["key"][-1]=="C":
                    r["metrics"]["elapsed_ns"]+=1
            self.assertFalse(m.candidate_gate(boundary,schedule)["eligible_for_replication"])
            for mutation in ("heap","single","copy","root-q","leaf-q","tiny","N7","N8","N9","N10","startup","large-wins"):
                altered=[{"key":r["key"],"metrics":dict(r["metrics"])} for r in rows]
                for r in altered:
                    mode,name,pair,ordinal,arm=r["key"]
                    if arm!="C": continue
                    if mutation=="heap" and (mode,name,pair)==("root","E",0):
                        r["metrics"]["heap_bytes"]+=1
                    if mutation=="single" and (mode,name,pair)==("distinct","O64",0):
                        r["metrics"]["single1"]=[1,5,0]
                    if mutation=="copy" and (mode,name,pair)==("tiny-distinct","N4",0):
                        r["metrics"]["buffer_copies"]=1
                    if mutation=="root-q" and (mode,name)==("root","Q"):
                        r["metrics"]["elapsed_ns"]=2700000
                    if mutation=="leaf-q" and (mode,name)==("distinct","Q64"):
                        r["metrics"]["elapsed_ns"]=2700000
                    if mutation=="tiny" and (mode,name)==("tiny-distinct","N8"):
                        r["metrics"]["elapsed_ns"]=2700000
                    if mutation in ("N7","N8","N9","N10") and (mode,name)==("tiny-distinct",mutation):
                        r["metrics"]["elapsed_ns"]=2700000
                    if mutation=="startup" and (mode,name)==("startup","M"):
                        r["metrics"]["parent_wall_ns"]=700000
                    if mutation=="large-wins" and (mode,name)==("distinct","O64"):
                        r["metrics"]["elapsed_ns"]=2500000
                self.assertFalse(m.candidate_gate(altered,schedule)["eligible_for_replication"],mutation)

        def test_executable_identity_gate_refuses_equal_mutated_or_missing_artifacts(self):
            expected = {arm+"-"+suffix: (m.digest((arm+"-"+suffix).encode()), 100)
                        for arm in ("A","C") for suffix in ("cli","ownership","kernel")}
            m.validate_artifacts(expected, dict(expected))
            changed=dict(expected)
            changed["A-kernel"]=(m.digest(b"mutated"),100)
            with self.assertRaisesRegex(m.Gate,"artifact-changed"):
                m.validate_artifacts(expected,changed)
            equal=dict(expected)
            equal["C-cli"]=(equal["A-cli"][0],101)
            with self.assertRaisesRegex(m.Gate,"identical-arm-binaries"):
                m.validate_artifacts(equal,equal)
            missing=dict(expected)
            del missing["C-ownership"]
            with self.assertRaisesRegex(m.Gate,"artifact-inventory"):
                m.validate_artifacts(expected,missing)

        def test_fixed_event_scope(self):
            env={"GITHUB_ACTIONS":"true","GITHUB_REPOSITORY":"senoldogann/blood-anything",
                 "GITHUB_EVENT_NAME":"push","GITHUB_REF":"refs/heads/experiment/m1-distinct-tiny-guard-timing-20270101-a",
                 "GITHUB_SHA":"6"*40,"GITHUB_RUN_ID":"53123456789","GITHUB_RUN_ATTEMPT":"1",
                 "GITHUB_EVENT_PATH":"/owned-runner-event/event.json"}
            event={"created":True,"deleted":False,"before":"0"*40,"after":env["GITHUB_SHA"],
                   "ref":env["GITHUB_REF"],"repository":{"full_name":env["GITHUB_REPOSITORY"]}}
            raw=json.dumps(event).encode("ascii")
            with mock.patch.object(m,"read_regular",return_value=raw):
                identity=m.guard_event(env)
                self.assertEqual(identity,{"event":"push","repository":env["GITHUB_REPOSITORY"],
                     "ref":env["GITHUB_REF"],"created":True,"deleted":False,"before":"0"*40,
                     "after":env["GITHUB_SHA"],"run_id":"53123456789","run_attempt":1})
                for key in env:
                    altered=dict(env, **{key:"PRIVATE_SENTINEL"})
                    with self.assertRaises(m.Gate):
                        m.guard_event(altered)
                with self.assertRaises(m.Gate):
                    m.guard_event(dict(env,GITHUB_REF="refs/heads/experiment/m1-bitset-20270101"))
                for old in ("a","b"):
                    for old_prefix in ("m1-distinct-stack","m1-distinct-tiny-guard"):
                        with self.assertRaises(m.Gate):
                            m.guard_event(dict(env,GITHUB_REF="refs/heads/experiment/"+old_prefix+"-20270101-"+old))
                for bad_attempt in ("0","2","01"):
                    with self.assertRaises(m.Gate):
                        m.guard_event(dict(env,GITHUB_RUN_ATTEMPT=bad_attempt))
            replica_ref="refs/heads/experiment/m1-distinct-tiny-guard-timing-20270101-b"
            replica_env=dict(env,GITHUB_REF=replica_ref)
            replica_event=dict(event,ref=replica_ref)
            with mock.patch.object(m,"read_regular",return_value=json.dumps(replica_event).encode("ascii")):
                self.assertEqual(m.guard_event(replica_env)["ref"],replica_ref)
                with self.assertRaises(m.Gate):
                    m.guard_event(env)
            forged=[dict(event,created=False),dict(event,created=1),dict(event,deleted=True),
                    dict(event,deleted=0),dict(event,before="1"*40),dict(event,after="7"*40),
                    dict(event,ref="refs/heads/main"),dict(event,repository={"full_name":"another/repo"})]
            for bad in [json.dumps(e).encode("ascii") for e in forged]+[
                    raw.replace(b'"created": true',b'"created": false, "created": true',1),
                    raw.replace(b'"full_name":',b'"full_name": "other/repo", "full_name":',1),
                    b'[]',b'{}',b'{"created":NaN}']:
                with mock.patch.object(m,"read_regular",return_value=bad):
                    with self.assertRaises(m.Gate):
                        m.guard_event(env)

        @contextmanager
        def fake_checkout(self):
            # Synthetic filesystem and Git observations only. A clean status
            # stays clean even after a tracked payload is replaced.
            root=Path("/owned-synthetic-checkout")
            files={"core.py":b"alpha\n","pkg/dep.py":b"bravo\n"}
            dirs={"","pkg",".git"}
            special={}
            def blob(data):
                return hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()
            expected={name:(blob(data),len(data)) for name,data in files.items()}
            rows=b"".join(f"100644 blob {sha} {size:7d}\t{name}\0".encode()
                          for name,(sha,size) in sorted(expected.items()))
            manifest=b"".join(f"100644 {sha} {size} {name}\n".encode()
                             for name,(sha,size) in sorted(expected.items()))
            tree_record=[rows]
            index=b"".join(f"100644 {sha} 0\t{name}\0".encode()
                           for name,(sha,_) in sorted(expected.items()))
            def rel(path):
                return "" if Path(path)==root else Path(path).relative_to(root).as_posix()
            def info(name):
                if name in special:
                    mode=special[name]
                elif name in dirs:
                    mode=stat.S_IFDIR|0o700
                elif name in files:
                    mode=stat.S_IFREG|0o644
                else:
                    raise FileNotFoundError(name)
                return SimpleNamespace(st_mode=mode,st_dev=1,st_ino=10+sum(name.encode()),
                     st_size=len(files.get(name,b"")),st_mtime_ns=1,st_ctime_ns=1)
            def children(path):
                name=rel(path)
                return iter(root/p for p in sorted((set(files)|dirs|set(special))-{""})
                            if Path(p).parent.as_posix()==(name or "."))
            def git(command,**kwargs):
                if "rev-parse" in command:
                    raw=(m.BASE_TREE if "HEAD^{tree}" in command else m.BASE_COMMIT).encode()+b"\n"
                elif "status" in command:
                    raw=b""
                elif "ls-files" in command:
                    raw=index
                elif "ls-tree" in command:
                    raw=tree_record[0]
                else:
                    raise AssertionError("unexpected synthetic Git command")
                return SimpleNamespace(returncode=0,stdout=raw,stderr=b"")
            descriptors={}
            def open_fake(path,flags):
                name=rel(path)
                info(name)
                fd=len(descriptors)+100
                descriptors[fd]=[name,0]
                return fd
            def read_fake(fd,count):
                name,offset=descriptors[fd]
                data=files[name][offset:offset+count]
                descriptors[fd][1]+=len(data)
                return data
            def close_fake(fd):
                del descriptors[fd]
            with ExitStack() as stack:
                def patch(obj,name,value,**kwargs):
                    stack.enter_context(mock.patch.object(obj,name,value,**kwargs))
                patch(m,"BASE_FILES",len(files))
                patch(m,"BASE_BYTES",sum(map(len,files.values())),create=True)
                patch(m,"BASE_MANIFEST_PIN",hashlib.sha256(manifest).hexdigest(),create=True)
                patch(m.subprocess,"run",git)
                patch(Path,"is_file",lambda path:rel(path) in files)
                patch(Path,"is_symlink",lambda path:rel(path) in special and stat.S_ISLNK(special[rel(path)]))
                patch(Path,"lstat",lambda path:info(rel(path)))
                patch(Path,"iterdir",children)
                patch(m.os,"open",open_fake)
                patch(m.os,"read",read_fake)
                patch(m.os,"close",close_fake)
                patch(m.os,"fstat",lambda fd:info(descriptors[fd][0]))
                yield root,files,dirs,special,tree_record
                self.assertEqual(descriptors,{})

        def test_clean_index_cannot_hide_mutated_tracked_bytes(self):
            with self.fake_checkout() as (root,files,dirs,special,tree):
                m.verify_base(root)
                # Same size and mocked unchanged index/status/metadata.
                files["pkg/dep.py"]=b"wrong\n"
                with self.assertRaises(m.Gate):
                    m.verify_base(root)

        def test_base_inventory_rejects_noncanonical_extra_or_missing_paths(self):
            with self.fake_checkout() as (root,files,dirs,special,tree):
                m.verify_base(root)
                files["ignored.pyc"]=b"unexpected"
                with self.assertRaises(m.Gate):
                    m.verify_base(root)
                del files["ignored.pyc"]
                dirs.add("empty-extra")
                with self.assertRaises(m.Gate):
                    m.verify_base(root)
                dirs.remove("empty-extra")
                dirs.remove(".git")
                with self.assertRaises(m.Gate):
                    m.verify_base(root)
                dirs.add(".git")
                special["pkg/dep.py"]=stat.S_IFLNK|0o777
                with self.assertRaises(m.Gate):
                    m.verify_base(root)
                special.clear()
                special["pkg/dep.py"]=stat.S_IFREG|0o755
                with self.assertRaises(m.Gate):
                    m.verify_base(root)
                special.clear()
                del files["pkg/dep.py"]
                with self.assertRaises(m.Gate):
                    m.verify_base(root)

        def test_base_tree_listing_bound_to_exact_manifest(self):
            with self.fake_checkout() as (root,files,dirs,special,tree):
                m.verify_base(root)
                raw=tree[0]
                rows=raw.split(b"\0")
                sha=rows[0].split()[2]
                for altered in (raw.replace(sha,b"1"*40,1),
                                raw.replace(b"100644 blob",b"120000 blob",1),
                                raw.replace(b"core.py",b"../outside",1),
                                rows[0]+b"\0"+rows[0]+b"\0",
                                raw.replace(b"blob",b"tree",1)):
                    tree[0]=altered
                    with self.assertRaises(m.Gate):
                        m.verify_base(root)

    return unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))


if __name__ == "__main__":
    try:
        if len(sys.argv)!=2:
            raise ValueError("base checkout required")
        m=load_measure()
        base=Path(sys.argv[1]).resolve(strict=True)
        m.guard_checkout_path(base,Path(__file__))
        f5,emit,_,_,_,proof=m.load_base(base)
        original=emit(f5.PLAN,f5.DOMAIN).encode("ascii")
        root=Path(__file__).resolve().parent
        result=run_pure(m,original,m.read_regular(root/"candidate_helpers.blood",4000),
                        m.read_regular(root/"driver.blood",10000),proof,f5.ownership_driver())
        sys.exit(0 if result.wasSuccessful() else 1)
    except Exception:
        # Fixed category so unexpected host text is never published.
        print("pure-harness-setup-failed",file=sys.stderr)
        sys.exit(1)
