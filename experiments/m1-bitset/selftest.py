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


def run_pure(m, original, snippet, driver, proof_record):
    class Tests(unittest.TestCase):
        def test_fixed_source_variants_and_proof(self):
            cli, timed = m.source_variants(original, snippet, driver)
            self.assertEqual(cli["A"], original)
            self.assertEqual(cli["B"][:1668], original[:1668])
            self.assertEqual(cli["B"][1668 + 1816:], original[2596:])
            self.assertEqual(proof_record["candidate_materialized"], 3617)
            self.assertEqual(proof_record["candidate_abstract_work"], 29400)
            self.assertEqual(len(timed), 2)
            for args in ((original + b"\n", snippet, driver),
                         (original, snippet.replace(b"9999", b"9998", 1), driver),
                         (original, snippet, driver + b"\n")):
                with self.assertRaises(m.Gate):
                    m.source_variants(*args)

        def test_root_derived_leaf_operands_and_literal_boundary_gold(self):
            self.assertEqual(len(set(m.cells())), 16)
            self.assertEqual(m.cell_vectors(("root", "E")), ((),) * 6)
            a,b,a1,b1,g0,g1 = m.cell_vectors(("root", "H"))
            self.assertEqual((len(a),len(b),len(g0)),(32,32,64))
            self.assertEqual((g0,g1),(a+b,a1+b1))
            cases = m.variants("O")
            for i,(left,right) in enumerate(cases):
                ac,bc,ad,bd,g0,g1=m.cell_vectors(("absent","O"))
                first,keys,result=(ac,bc,g0) if i==0 else (ad,bd,g1)
                # Independent positional occurrence oracle, not sorted set
                # result or target code.
                joined=left+right
                expected_union=tuple(x for j,x in enumerate(joined) if x not in joined[:j])
                expected_inter=tuple(x for x in left if x in right)
                self.assertEqual((first,keys,result),
                                 (expected_union,expected_inter,
                                  tuple(x for x in expected_union if x not in expected_inter)))
            for cell in m.cells():
                a0,b0,a1,b1,g0,g1=m.cell_vectors(cell)
                for vector in (a0,b0,a1,b1,g0,g1):
                    self.assertLessEqual(len(vector),64)
                    self.assertTrue(all(0 <= x <= 9999 for x in vector))
                self.assertLessEqual(len(m.driver_args(cell,1000,128000)),329)
                self.assertEqual(m.expected_checksum(cell,128000),
                    64000*(sum((i+1)*x for i,x in enumerate(g0)) + len(g0)*100000000
                         +sum((i+1)*x for i,x in enumerate(g1)) + len(g1)*100000000))
            with self.assertRaises(m.Gate):
                m.driver_args(("root","E"), 1, 123)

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

        def test_preregistered_schedule_and_exact_complete_keys(self):
            pilot={cell:{arm:{"elapsed_ns":141564,"parent_wall_ns":2000000}
                         for arm in ("A","B")} for cell in m.cells()}
            cp={name:{arm:{"parent_wall_ns":1000000} for arm in ("A","B")}
                for name in ("T","O","M")}
            self.assertEqual(m.choose_schedule(pilot,cp)[:2],(64000,20))
            # Both arms use the same global N; one faster row sets the floor.
            pilot["present","O"]["A"]["elapsed_ns"]=124999
            self.assertEqual(m.choose_schedule(pilot,cp)[:2],(128000,20))
            pilot["present","O"]["A"]["elapsed_ns"]=125000
            self.assertEqual(m.choose_schedule(pilot,cp)[:2],(64000,20))
            # Arm order cannot influence selection.
            exchanged={cell:{"A":row["B"],"B":row["A"]} for cell,row in pilot.items()}
            self.assertEqual(m.choose_schedule(pilot,cp),m.choose_schedule(exchanged,cp))
            for cell in pilot:
                if not m.noncontrol(cell):
                    for row in pilot[cell].values():
                        row["elapsed_ns"]=1
            self.assertEqual(m.choose_schedule(pilot,cp)[:2],(64000,20))
            # 128000 projected 4ms boundary; one faster noncontrol row
            # rejects the entire schedule, no dropping it.
            pilot["present","O"]["A"]["elapsed_ns"]=62499
            with self.assertRaises(m.Gate):
                m.choose_schedule(pilot,cp)
            pilot["present","O"]["A"]["elapsed_ns"]=62500
            self.assertEqual(m.choose_schedule(pilot,cp)[:2],(128000,20))
            # Keep all strata, reduce only the predeclared common root pair
            # count when the total both-arm projected wall demands it.
            for wall,pairs in ((10_000_000,16),(12_000_000,12)):
                for cell in pilot:
                    for row in pilot[cell].values():
                        row.update(elapsed_ns=141564,parent_wall_ns=wall)
                self.assertEqual(m.choose_schedule(pilot,cp)[:2],(64000,pairs))
            for cell in pilot:
                for arm in pilot[cell]:
                    pilot[cell][arm].update(elapsed_ns=2000000,parent_wall_ns=1000000000)
            with self.assertRaises(m.Gate):
                m.choose_schedule(pilot,cp)
            del pilot[("root","O")]
            with self.assertRaises(m.Gate):
                m.choose_schedule(pilot,cp)
            self.assertEqual(len(m.exact_keys(20)),488)
            self.assertEqual(len(m.exact_keys(12)),360)
            for i in range(16):
                self.assertEqual([m.pair_order(i,p)[0] for p in range(20)].count("A"),10)
            rows=[{"key":key,"metrics":{}} for key in m.exact_keys(12)]
            self.assertEqual(len(m.transpose_metrics(rows,12)),19)
            rows[-1]=rows[0]
            with self.assertRaises(m.Gate):
                m.transpose_metrics(rows,12)

        def test_benchmark_iteration_allowlist_does_not_widen_vector_transport(self):
            cell=("root","E")
            for warm,n in ((0,64),(200,2000),(1000,64000),(1000,128000)):
                argv=m.driver_args(cell,warm,n)
                self.assertEqual(argv[:3],("0",str(warm),str(n)))
                self.assertEqual(argv[3:],("0",)*6)
            for warm,n in ((1000,4000),(1000,8000),(1000,64001),(200,64000),
                           (0,128000),(0,"64"),(False,64),(1000,128001)):
                with self.assertRaises(m.Gate):
                    m.driver_args(cell,warm,n)
            rejects=m.driver_invalid_args()
            self.assertEqual(len(rejects),20)
            self.assertEqual(len(rejects),len(set(rejects)))
            self.assertIn(("0","0","0064")+("0",)*6,rejects)
            self.assertIn(("0","0000","64")+("0",)*6,rejects)
            for args in rejects:
                self.assertEqual(args[0],"0")
                self.assertEqual(args[3:],("0",)*6)
            # The original vector transport and strict value bound never see
            # these benchmark counts.
            with self.assertRaises(m.Gate):
                m.argv_vec((64000,))
            with self.assertRaises(m.Gate):
                m.argv_vec((128000,))

        def test_control_summaries_do_not_claim_speed_ratios(self):
            rows=[]
            for key in m.exact_keys(12):
                mode,name,_,_=key
                metrics={"parent_wall_ns":3,"elapsed_ns":2,"iterations":64000,
                         "heap_allocs":1,"heap_bytes":2,"buffer_copies":0,"max_rss_kib":1,
                         "user_centiseconds":0,"sys_centiseconds":0,"single0":[1,2,0],
                         "single1":[1,2,0]}
                rows.append({"key":key,"metrics":metrics})
            answer=m.summary(rows,12)
            self.assertEqual(len(answer),19)
            for report in answer:
                if report.get("control") is True:
                    self.assertNotIn("paired_median_A_over_B",report)
                else:
                    self.assertIn("paired_median_A_over_B",report)
        def test_executable_identity_gate_refuses_equal_mutated_or_missing_artifacts(self):
            expected = {arm+"-"+suffix: (m.digest((arm+"-"+suffix).encode()), 100)
                        for arm in ("A","B") for suffix in ("cli","ownership","kernel")}
            m.validate_artifacts(expected, dict(expected))
            changed=dict(expected)
            changed["A-kernel"]=(m.digest(b"mutated"),100)
            with self.assertRaisesRegex(m.Gate,"artifact-changed"):
                m.validate_artifacts(expected,changed)
            equal=dict(expected)
            equal["B-cli"]=(equal["A-cli"][0],101)
            with self.assertRaisesRegex(m.Gate,"identical-arm-binaries"):
                m.validate_artifacts(equal,equal)
            missing=dict(expected)
            del missing["B-ownership"]
            with self.assertRaisesRegex(m.Gate,"artifact-inventory"):
                m.validate_artifacts(expected,missing)

        def test_fixed_event_scope(self):
            env={"GITHUB_ACTIONS":"true","GITHUB_REPOSITORY":"senoldogann/blood-anything",
                 "GITHUB_EVENT_NAME":"push","GITHUB_REF":"refs/heads/experiment/m1-bitset-timing-20270101",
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
                for bad_attempt in ("0","2","01"):
                    with self.assertRaises(m.Gate):
                        m.guard_event(dict(env,GITHUB_RUN_ATTEMPT=bad_attempt))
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
                        m.read_regular(root/"driver.blood",10000),proof)
        sys.exit(0 if result.wasSuccessful() else 1)
    except Exception:
        # Fixed category so unexpected host text is never published.
        print("pure-harness-setup-failed",file=sys.stderr)
        sys.exit(1)
