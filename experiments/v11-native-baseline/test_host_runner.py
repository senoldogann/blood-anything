"""Synthetic runner-record and selection tests; no source or native execution."""
import json
from pathlib import Path
import tempfile
import socket
import time
from types import SimpleNamespace
from unittest.mock import patch
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import host_runner


def smoke():
    return {"route":"query-v2","requested_engine":"native","release":True,"listing":False,
            "picked":1,"executed":1,"cached":0,"passed":1,"failed":0,"skipped":0,
            "refused":0,"omitted":0,"ok":True,"exit_code":0,"exclusions":[],"refusals":[],
            "choices":[{"name":"migrant.baseline generated root smoke","engine":"native","cached":False,
                        "cases":1,"refusal":"","observation":{"engine":"native","stop":"Complete",
                            "ran":1,"budget_reached":False,"stdout":"","stderr":""}}]}


class HostRunnerRecordTests(unittest.TestCase):
    def setUp(self):
        self.case={"argv":["1","2"],"warm_value":5,"warm_checksum":10,"checksum":100}
        self.identity={"fixture":"sum_squares.ts","gold_index":2,"mode":"driver",
                       "phase":"measured","ordinal":1,"artifact_sha256":"a"*64}
        self.raw={"stdout_hex":b"V11_BASELINE 5 10 100 100 1000 0 0 0 2 3 4\n".hex(),
                  "stderr_hex":"","exit_code":0,"error":None,"outer_wall_ns":2000,
                  "child_peak_rss_kib":1234,"child_user_cpu_s":0.001,"child_system_cpu_s":0.002}

    def response(self,**changes):
        base={"identity":self.identity,"status":"completed","raw":dict(self.raw),"failure":None}
        base.update(changes)
        return json.dumps(base,separators=(",",":")).encode()

    def test_listed_smoke_identity_is_exact_one_expected_test(self):
        listed={"listing":True,"ok":True,"listed":1,
                "choices":[{"name":"migrant.baseline generated root smoke"}]}
        self.assertEqual(host_runner.validate_list(listed),"migrant.baseline generated root smoke")
        for altered in ({**listed,"listed":0},{**listed,"listed":True},
                        {**listed,"choices":[{"name":"unexpected"}]},
                        {**listed,"choices":listed["choices"]*2}):
            with self.assertRaises(ValueError):host_runner.validate_list(altered)

    def test_strict_native_smoke_is_actual_one_native_not_cached_or_skipped(self):
        host_runner.validate_smoke(smoke(),"migrant.baseline generated root smoke")
        for key,bad in (("cached",1),("executed",0),("passed",True),("skipped",1),
                        ("requested_engine","vm"),("release",False),("picked",2)):
            obj=smoke(); obj[key]=bad
            with self.subTest(key=key),self.assertRaises(ValueError):host_runner.validate_smoke(obj,"migrant.baseline generated root smoke")
        for field,bad in (("engine","vm"),("ran",0),("stop","Failed"),("budget_reached",True)):
            obj=smoke();obj["choices"][0]["observation"][field]=bad
            with self.subTest(field=field),self.assertRaises(ValueError):host_runner.validate_smoke(obj,"migrant.baseline generated root smoke")

    def test_parent_revalidates_exact_identity_streams_and_driver_envelope(self):
        sample=host_runner.decode_monitor(self.response(),self.identity,self.case)
        self.assertEqual(sample["driver"]["call_allocs"],2)
        for key,bad in (("outer_wall_ns",True),("child_peak_rss_kib",0),("child_user_cpu_s",float("nan")),
                        ("stdout_hex","abc"),("exit_code",True),("error","timeout"),("stderr_hex","78")):
            raw={**self.raw,key:bad}
            with self.subTest(key=key),self.assertRaises(ValueError):
                host_runner.decode_monitor(self.response(raw=raw),self.identity,self.case)
        with self.assertRaises(ValueError):
            host_runner.decode_monitor(self.response(identity={**self.identity,"ordinal":2}),self.identity,self.case)
        too_long=self.response()+b" "*300000
        with self.assertRaises(ValueError):host_runner.decode_monitor(too_long,self.identity,self.case)
        duplicate=self.response().replace(b'"status":"completed"',b'"status":"completed","status":"completed"')
        with self.assertRaises(ValueError):host_runner.decode_monitor(duplicate,self.identity,self.case)

    def test_failed_monitor_raw_record_is_exposed_but_cannot_be_a_sample(self):
        raw={**self.raw,"stdout_hex":"","error":"timeout after 5 seconds","exit_code":None}
        message=self.response(status="failed",raw=raw,failure="sample-failed")
        with self.assertRaises(host_runner.SampleRejected) as caught:
            host_runner.decode_monitor(message,self.identity,self.case)
        self.assertEqual(caught.exception.raw,raw)
        # A completed peer with impossible elapsed still retains raw before failure.
        raw={**self.raw,"stdout_hex":b"V11_BASELINE 5 10 100 100 5000000001 0 0 0 2 3 4\n".hex()}
        with self.assertRaises(host_runner.SampleRejected) as caught:
            host_runner.decode_monitor(self.response(raw=raw),self.identity,self.case)
        self.assertEqual(caught.exception.raw,raw)

    def test_ledger_retains_attempt_no_duplicate_or_untrusted_public_failure_payload(self):
        with tempfile.TemporaryDirectory() as work:
            path=Path(work)/"raw.jsonl"
            lines=[]
            ledger=host_runner.Ledger(path,public_sink=lines.append)
            try:
                raw={"stdout_hex":b"/private/host/path".hex(),"stderr_hex":"","exit_code":1,"error":"private path"}
                ledger.record("fixture/driver/1",raw,public_exact=False)
                with self.assertRaises(ValueError):ledger.record("fixture/driver/1",raw,public_exact=False)
            finally:ledger.close()
            private=json.loads(path.read_text())
            self.assertEqual(private["record"],raw)
            self.assertEqual(len(lines),1)
            self.assertNotIn(raw["stdout_hex"],lines[0])
            self.assertNotIn("private path",lines[0])
            self.assertEqual(json.loads(lines[0])["id"],"fixture/driver/1")

    def test_monitor_failure_and_malformed_frame_never_publish_raw(self):
        class Process:
            pid=None
            def start(self): pass
        context=SimpleNamespace(Process=lambda **kw:Process())
        secret="PRIVATE_SENTINEL"
        safe={**self.raw,"stdout_hex":"","error":"timeout after 5 seconds","exit_code":None}
        malformed={**safe,"outer_wall_ns":secret}
        for raw in (safe,malformed,{**safe,"child_user_cpu_s":secret},
                    {**safe,"stderr_hex":secret.encode().hex()}):
            with self.subTest(raw=raw),tempfile.TemporaryDirectory() as work:
                root=Path(work); lines=[]
                ledger=host_runner.Ledger(root/"raw.jsonl",public_sink=lines.append)
                try:
                    frame=self.response(status="failed",raw=raw,failure="sample-failed")
                    with patch.object(host_runner,"checked_binary"),patch.object(
                        host_runner.multiprocessing,"get_context",return_value=context),patch.object(
                        host_runner,"read_monitor_frame",return_value=frame):
                        with self.assertRaises(ValueError) as caught:
                            host_runner.sample_monitor(root,root/"bin",root,root,self.identity,self.case,ledger,"failed")
                finally:ledger.close()
                self.assertEqual(len(lines),1)
                public=json.loads(lines[0])
                self.assertFalse(public["public_exact"])
                self.assertNotIn("record",public)
                self.assertNotIn(secret,lines[0])
                self.assertNotIn(secret.encode().hex(),lines[0])
                self.assertEqual(public["raw_retention"],"ephemeral-runner-job")
                self.assertIn(public["status"],("failed","malformed"))
                private=json.loads((root/"raw.jsonl").read_text())["record"]
                self.assertEqual(public["record_sha256"],host_runner.sha(host_runner.json_bytes(private)))
                if type(raw["outer_wall_ns"]) is not int or type(raw["child_user_cpu_s"]) not in (int,float):
                    self.assertNotIsInstance(caught.exception,host_runner.SampleRejected)
                    self.assertEqual(private["status"],"malformed")
                else:
                    self.assertIsInstance(caught.exception,host_runner.SampleRejected)
                    self.assertEqual(private["actual"],raw)

    def test_compiler_diagnostic_only_counts_status_and_digest_no_unexpected_text(self):
        raw={"stdout_hex":b"warning needless_clone at /home/runner/private/main.blood:7 PRIVATE_SENTINEL\n".hex(),
             "stderr_hex":b"PRIVATE_SENTINEL".hex(),"exit_code":1,"error":"PRIVATE_SENTINEL"}
        detail=host_runner.diagnostic_public(raw)
        self.assertEqual(set(detail),{"runner_error","stdout_sha256","stdout_bytes","stderr_sha256","stderr_bytes"})
        line=json.dumps(detail)
        self.assertNotIn("PRIVATE_SENTINEL",line)
        self.assertNotIn(raw["stdout_hex"],line)
        self.assertTrue(detail["runner_error"])
        self.assertEqual(detail["stdout_sha256"],host_runner.sha(bytes.fromhex(raw["stdout_hex"])))
        self.assertEqual(detail["stderr_bytes"],len(b"PRIVATE_SENTINEL"))
        with tempfile.TemporaryDirectory() as work:
            lines=[];ledger=host_runner.Ledger(Path(work)/"raw.jsonl",public_sink=lines.append)
            try:
                with self.assertRaises(ValueError):
                    ledger.record("tool/forged-detail",raw,public_exact=False,
                        public_detail={**detail,"unexpected":"PRIVATE_SENTINEL"})
                ledger.record("tool/failed",raw,public_exact=False,public_detail=detail,public_status="failed")
            finally:ledger.close()
            self.assertEqual(len(lines),1)
            self.assertNotIn("PRIVATE_SENTINEL",lines[0])
            self.assertNotIn(b"PRIVATE_SENTINEL".hex(),lines[0])

    def test_source_and_native_only_publish_exact_expected_authored_wire(self):
        expected=host_runner.wire(5)
        raw=b"PRIVATE_SENTINEL"
        for actual,code,should_pass in ((expected,0,True),(raw,0,False),(b"",0,False),
                                     (host_runner.wire(4),0,False),(expected,1,False)):
            obs=SimpleNamespace(stdout=actual,stderr=b"",exit_code=code,error=None)
            run=lambda *a,**kw:obs
            fixture={"file":"sum_squares.ts","function":"sumSquares","rows":[(["1","2"],5)],
                     "maximum":1000,"max_vector_length":64}
            with self.subTest(actual=actual,code=code),tempfile.TemporaryDirectory() as work:
                root=Path(work); lines=[]
                ledger=host_runner.Ledger(root/"raw.jsonl",public_sink=lines.append)
                try:
                    fn=lambda:host_runner.source_case(run,"unused-node",fixture,b"authored",["1","2"],
                                                       expected,root,{},ledger,"source")
                    if should_pass:fn()
                    else:
                        with self.assertRaises(ValueError):fn()
                    if not should_pass:
                        with self.assertRaises(ValueError):
                            host_runner.native_correctness(run,root/"never-launched", "a"*64,fixture,root,{},ledger)
                finally:ledger.close()
                for line in lines:
                    public=json.loads(line)
                    self.assertIs(public["public_exact"],should_pass)
                    self.assertEqual("record" in public,should_pass)
                    if not should_pass:
                        self.assertNotIn(raw.hex(),line)
                        if actual:self.assertNotIn(actual.hex(),line)

    def test_fixed_native_positive_control_includes_all_exact_invalid_wires(self):
        fixture={"file":"sum_squares.ts","function":"sumSquares","rows":[(["1","2"],5)],
                 "maximum":1000,"max_vector_length":64}
        with tempfile.TemporaryDirectory() as work:
            root=Path(work);lines=[];ledger=host_runner.Ledger(root/"raw.jsonl",public_sink=lines.append)
            def run(args,*unused,**kw):
                if args[1:]==["1","2"]:
                    return SimpleNamespace(stdout=host_runner.wire(5),stderr=b"",exit_code=0,error=None)
                return SimpleNamespace(stdout=b"",stderr=b"outside declared integer transport\n",
                                       exit_code=126,error=None)
            try:
                with patch.object(host_runner,"checked_binary"):
                    self.assertEqual(host_runner.native_correctness(run,root/"unused","a"*64,fixture,root,{},ledger),13)
            finally:ledger.close()
            self.assertEqual(len(lines),14)
            self.assertTrue(all(json.loads(line)["public_exact"] is True for line in lines))
            self.assertEqual(json.loads(lines[0])["record"]["stdout_hex"],host_runner.wire(5).hex())
            self.assertTrue(all(json.loads(line)["record"]["exit_code"]==126 for line in lines[1:]))

    def test_mutant_requires_fixed_independent_witness_not_arbitrary_difference(self):
        witnesses=(("sum_squares.ts",["1"],1,2),("rolling.ts",["1","2"],4,3),
                   ("count.ts",["1","2"],2,0),("scalar.ts",["1","2"],4,6))
        for filename,args,original,mutant in witnesses:
            fixture={"file":filename,"function":"fixture"}
            for output,should_pass in ((host_runner.wire(mutant),True),(b"",False),
                                       (b"PRIVATE_SENTINEL",False),(host_runner.wire(7),False),
                                       (host_runner.wire(original),False)):
                with self.subTest(filename=filename,output=output),tempfile.TemporaryDirectory() as work:
                    lines=[]; root=Path(work)
                    ledger=host_runner.Ledger(root/"raw.jsonl",public_sink=lines.append)
                    obs=SimpleNamespace(stdout=output,stderr=b"",exit_code=0,error=None)
                    try:
                        invoke=lambda:host_runner.source_case(lambda *a,**kw:obs,"unused",fixture,b"mutated",args,
                            host_runner.wire(original),root,{},ledger,"mutant",mutant=True)
                        if should_pass:invoke()
                        else:
                            with self.assertRaises(ValueError):invoke()
                    finally:ledger.close()
                    self.assertIs(json.loads(lines[0])["public_exact"],should_pass)

    def test_wrong_gold_requires_exact_source_mismatch_for_all_five_and_no_native_output(self):
        fixture={"file":"sum_squares.ts","function":"sumSquares","rows":[([str(i)],i*i) for i in range(5)],
                 "maximum":1000,"max_vector_length":64}
        raw=b"authored"; main=b"generated"; package=b"package"
        meta={"fixture":fixture["file"],"source_sha256":host_runner.sha(raw),
              "generated_sha256":host_runner.sha(main),"package_sha256":host_runner.sha(package)}
        profile="typescript/bounded-data-function/v1"
        def receipt():
            return {"status":"failed","reason":"at least one source case differs from expected",
                    "profile":profile,"source_executed":True,"target_compiled":False,"native_executed":False,
                    "mismatches":["case-000.source.stdout"],"function":fixture["function"],"result_schema":"i32",
                    "observation":"typescript-typed-function-result/v1","module_initialized":False,
                    "source_sha256":meta["source_sha256"],"source_adapter_version":"6.0.3",
                    "source_runtime_version":"v24.24.0","source_executed_scope":"exact-original-module-valid-domain",
                    "target_source_sha256":meta["generated_sha256"],"target_manifest_sha256":meta["package_sha256"],
                    "runtime_isolation_verified":False,"case_count":5,
                    "cases":[{"id":f"case-{i:03d}","status":"failed" if i==0 else "not_run",
                        "reason":"source differs from expected" if i==0 else "source matched expected; target not run",
                        "mismatches":["source.stdout"] if i==0 else [],"source_executed":True,
                        "native_executed":False} for i in range(5)]}
        def test_run(mutate=None,extra=None):
            with tempfile.TemporaryDirectory() as work:
                root=Path(work); source=root/"source.ts"; source.write_bytes(raw)
                ledger=host_runner.Ledger(root/"raw.jsonl",public_sink=lambda _:None)
                def migrate(src,out,blood,**kw):
                    out.mkdir(); report=receipt()
                    report["cases_manifest_sha256"]=host_runner.file_hash(kw["cases_path"],256*1024)
                    if mutate:mutate(report)
                    (out/"receipt.json").write_bytes(host_runner.json_bytes(report)+b"\n")
                    (out/"main.blood").write_bytes(main);(out/"package.blood").write_bytes(package)
                    if extra:(out/extra).write_bytes(b"unexpected")
                    return 1
                cli=SimpleNamespace(migrate=migrate,BINARY="migrant",_build_target=lambda *a:None,TS_DATA_PROFILE=profile)
                try:host_runner.migration(cli,source,fixture,meta,root,root/"unused-blood",ledger,wrong=True)
                finally:ledger.close()
        test_run()
        for change in (
                lambda r:r.update(reason="unrelated failure"),
                lambda r:r.update(source_executed=False),
                lambda r:r.update(mismatches=["case-000.source.stderr"]),
                lambda r:r["cases"][0].update(mismatches=["source.stderr"]),
                lambda r:r["cases"][0].update(status="not_run"),
                lambda r:r["cases"][1].update(source_executed=False),
                lambda r:r["cases"][1].update(native_executed=True),
                lambda r:r["cases"][1].update(reason="missing source"),
                lambda r:r["cases"].pop(),
                lambda r:r.update(binary_sha256="b"*64)):
            with self.subTest(change=change),self.assertRaises(ValueError):test_run(change)
        with self.assertRaises(ValueError):test_run(extra="other-output")

    def test_summary_refuses_missing_or_duplicate_ordinals(self):
        ids=[{"identity":{**self.identity,"ordinal":n},"driver":{"elapsed_ns":n},"outer_wall_ns":n}
             for n in range(1,8)]
        result=host_runner.exact_group(ids,7)
        self.assertEqual([x["identity"]["ordinal"] for x in result],list(range(1,8)))
        for broken in (ids[:-1],ids[:-1]+[ids[-2]],ids+[ids[-1]]):
            with self.assertRaises(ValueError):host_runner.exact_group(broken,7)

    def test_bounded_monitor_frame_requires_eof_deadline_and_clean_exit(self):
        class Process:
            exitcode=0
            def join(self,timeout): self.wait=timeout
            def is_alive(self): return False
        for frame,limit,want in [(b"abc",8,b"abc"),(b"123456789",8,None)]:
            receiver,sender=socket.socketpair()
            try:
                sender.sendall(frame);sender.close()
                with patch.object(host_runner,"FRAME_LIMIT",limit):
                    if want is None:
                        with self.assertRaises(ValueError):
                            host_runner.read_monitor_frame(receiver,Process(),time.monotonic()+1)
                    else:
                        self.assertEqual(host_runner.read_monitor_frame(receiver,Process(),time.monotonic()+1),want)
            finally:receiver.close();sender.close()
        receiver,sender=socket.socketpair()
        try:
            with self.assertRaises(TimeoutError):
                host_runner.read_monitor_frame(receiver,Process(),time.monotonic()+0.01)
        finally:receiver.close();sender.close()

    def test_target_invalid_cases_are_fixed_admitted_fixture_shape_only(self):
        self.assertEqual(len(host_runner.invalid_args(64,None,1000)),13)
        self.assertEqual(len(host_runner.invalid_args(None,2,9999)),15)
        self.assertIn(["0"]*65,host_runner.invalid_args(64,None,1000))
        self.assertIn(["0","-0"],host_runner.invalid_args(None,2,9999))


if __name__=="__main__":
    unittest.main()
