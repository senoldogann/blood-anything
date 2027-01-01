"""Pure policy and evidence tests. No compiler, source or target processes."""
import dataclasses
import copy
import json
from pathlib import Path
import tempfile
import unittest

from harness import (HarnessRefusal, StageResult, stages, safe_env, validate_version,
                     run_sequence, cases_and_gold, compare_target, build_lock,
                     verify_lock, output_receipt, ROOT, VERSION)

class Tests(unittest.TestCase):
    def test_exact_49_inputs_and_full_expected_frames(self):
        cases,gold=cases_and_gold()
        self.assertEqual(len(cases),49)
        self.assertEqual(len(gold),49)
        self.assertEqual(set(c["root"] for c in cases),
                         {"decide","blame_split","window_after","halves_outcome","keep_other_verdict"})
        self.assertTrue(all(set(c)=={"id","root","arguments"} for c in cases))
        self.assertEqual(len({c["id"] for c in cases}),49)
        # Only a synthetic stream of authored gold bytes. Not an observed target result.
        stdout=b"".join(c["id"].encode()+b"\t"+gold[c["id"]] for c in cases)
        self.assertEqual(compare_target(cases,gold,StageResult("ok",0,stdout,b""))["matches"],49)

    def test_lost_order_extra_bad_payload_and_nonzero_fail(self):
        cases,gold=cases_and_gold()
        lines=[c["id"].encode()+b"\t"+gold[c["id"]] for c in cases]
        # Corrupt one full record's field while preserving a valid frame/schema.
        wrong=lines.copy()
        wrong[0]=wrong[0].replace(b'"branch-1"',b'"branch-X"',1)
        self.assertNotEqual(wrong[0],lines[0])
        for bad in (b"".join(wrong),b"".join(lines[::-1]),b"".join(lines[:-1]),
                    b"".join(lines+[lines[-1]]),b"".join(lines)+b"extra\n"):
            with self.assertRaises(HarnessRefusal):
                compare_target(cases,gold,StageResult("ok",0,bad,b""))
        for code,err in ((1,b""),(0,b"secret-token")):
            with self.assertRaises(HarnessRefusal):
                compare_target(cases,gold,StageResult("ok",code,b"".join(lines),err))

    def test_command_plan_has_no_shell_or_source_runtime(self):
        prepared=stages(Path("/trusted/blood"),Path("/empty/pkg/target"))
        self.assertEqual([x.name for x in prepared],["version","check","lint","build","target"])
        self.assertEqual(prepared[0].argv,("/trusted/blood","--version"))
        self.assertEqual(prepared[1].argv,("/trusted/blood","check"))
        self.assertEqual(prepared[2].argv,("/trusted/blood","lint"))
        self.assertEqual(prepared[3].argv,
                         ("/trusted/blood","build","--release","migrant.driver.main","-o","/empty/pkg/target"))
        self.assertEqual(prepared[4].argv,("/empty/pkg/target",))

    def test_environment_is_new_and_offline(self):
        env=safe_env(Path("/empty"),Path("/trusted/std-store"))
        self.assertEqual(env["BLOOD_OFFLINE"],"1")
        self.assertEqual(env["BLOOD_TOOLCHAIN_AUTO"],"0")
        self.assertEqual(env["BLOOD_TOOLCHAIN"],VERSION)
        self.assertEqual(env["BLOOD_STD_STORE"],"/trusted/std-store")
        self.assertEqual(env["HOME"],"/empty/home")
        self.assertTrue({"GITHUB_TOKEN","SSH_AUTH_SOCK","HTTP_PROXY","AWS_ACCESS_KEY_ID","OPENAI_API_KEY"}.isdisjoint(env))
        self.assertNotIn(".",env["PATH"].split(":"))

    def test_strict_version(self):
        good=b"blood 0.0.28 (#de7e0ab5, store vintage #b6a0044a)\n"
        validate_version(StageResult("ok",0,good,b""))
        for value in (good.replace(b"0.0.28",b"0.0.29"),good.replace(b"de7e0ab5",b"aaaaaaaa"),
                      good.replace(b"b6a0044a",b"bbbbbbbb"),good+b"extra",b'{}'):
            with self.assertRaises(HarnessRefusal):
                validate_version(StageResult("ok",0,value,b""))

    def test_failure_timeout_and_output_limit_stop_sequence_privately(self):
        plan=stages(Path("/trusted/blood"),Path("/empty/target"))
        version=b"blood 0.0.28 (#de7e0ab5, store vintage #b6a0044a)\n"
        for bad in (StageResult("ok",1,b"private-path",b"secret-token"),
                    StageResult("timeout",None,b"private-path",b""),
                    StageResult("output-limit",None,b"private-path",b""),
                    StageResult("ok",0,b"x"*(1024*1024+1),b"")):
            names=[]
            def run(step):
                names.append(step.name)
                return StageResult("ok",0,version,b"") if step.name=="version" else bad
            receipt=run_sequence(plan,run,lambda _:{"matches":49})
            self.assertEqual(names,["version","check"])
            self.assertFalse(receipt["passed"])
            raw=json.dumps(receipt)
            self.assertNotIn("private-path",raw)
            self.assertNotIn("secret-token",raw)
            self.assertEqual(receipt["target_observations"],0)

    def test_compiler_diagnostic_uses_only_fixed_words_and_reviewed_basename(self):
        plan=stages(Path("/trusted/blood"),Path("/empty/target"))
        version=b"blood 0.0.28 (#de7e0ab5, store vintage #b6a0044a)\n"
        def fake(step):
            if step.name=="version":return StageResult("ok",0,version,b"")
            return StageResult("ok",1,b"",b"/private/secret-token/rich.blood:42:7: error[E0123]: ownership violation secret-token")
        r=run_sequence(plan,fake,lambda _:{"matches":49})
        diagnostic=r["stages"][-1]["diagnostic"]
        self.assertEqual(diagnostic["category"],"ownership")
        self.assertEqual(diagnostic["codes"],["E0123"])
        self.assertEqual(diagnostic["positions"],[{"file":"rich.blood","line":42,"column":7}])
        self.assertNotIn("secret-token",json.dumps(r))
        self.assertNotIn("/private/",json.dumps(r))

    def test_synthetic_sequence_evidence_not_runtime_claim(self):
        plan=stages(Path("/trusted/blood"),Path("/empty/target"))
        version=b"blood 0.0.28 (#de7e0ab5, store vintage #b6a0044a)\n"
        receipt=run_sequence(plan,lambda stage: StageResult("ok",0,version if stage.name=="version" else b"",b""),
                             lambda _:{"matches":49})
        self.assertTrue(receipt["passed"])
        self.assertEqual(receipt["target_observations"],49)
        self.assertEqual(receipt["source_executions"],0)
        self.assertEqual(receipt["performance_samples"],0)
        self.assertEqual(receipt["mode"],"pure-runner-protocol")
        self.assertEqual(len(receipt["stages"]),5)

    def test_lock_requires_reviewed_exact_bytes_and_no_scope_expansion(self):
        files={"layout.blood":b"x","package.blood":b"p"}
        host={"gold":b"z"}
        lock=build_lock(files,host)
        digest=output_receipt(lock)
        verify_lock(lock,digest,files,host)
        for f,h in ((dict(files,extra=b"q"),host),(dict(files,**{"layout.blood":b"y"}),host),
                    (files,{"gold":b"other"})):
            with self.assertRaises(HarnessRefusal):
                verify_lock(lock,digest,f,h)
        with self.assertRaises(HarnessRefusal):
            verify_lock(lock,"0"*64,files,host)

    def test_malformed_inputs_refused_by_host_before_native_generation(self):
        from adapter import prepare,DEFINITIONS
        from codec import TransportRefusal
        from domain import PredictedSourceError
        cases,_=cases_and_gold()
        original=cases[0]
        def mutate(transform):
            c=copy.deepcopy(original)
            transform(c["arguments"])
            return c
        mutants=[
            mutate(lambda a:a[0].update(green=1)),
            mutate(lambda a:a[0].update(members=[])),
            mutate(lambda a:a[0]["members"][0].update(files=["x","x"])),
            mutate(lambda a:a[0]["members"][0].update(head="control\n")),
            mutate(lambda a:a[0]["members"][0].update(number=2**31)),
            mutate(lambda a:a[1].update(lone_failures={"x":[2,2]})),
        ]
        for bad in mutants:
            with self.assertRaises(TransportRefusal):
                prepare(DEFINITIONS,[bad])
        window=copy.deepcopy(next(c for c in cases if c["root"]=="window_after"))
        window["arguments"][3]["minimum"]=17
        with self.assertRaises(PredictedSourceError):
            prepare(DEFINITIONS,[window])
        with self.assertRaises(TransportRefusal):
            prepare(DEFINITIONS,[dict(original,expected={"tag":"Land"})])

    def test_exact_staged_package_rejects_extra_files_and_symlinks(self):
        from bundle import verify_package
        with tempfile.TemporaryDirectory(dir=ROOT/"native_harness") as tmp:
            p=Path(tmp); files={"layout.blood":b"x","package.blood":b"p"}
            for name,data in files.items():(p/name).write_bytes(data)
            verify_package(p,files)
            q=p/"unexpected.blood";q.write_bytes(b"x")
            try:
                with self.assertRaises(HarnessRefusal):verify_package(p,files)
            finally:q.unlink()
            (p/"layout.blood").write_bytes(b"changed")
            with self.assertRaises(HarnessRefusal):verify_package(p,files)
            (p/"layout.blood").unlink()
            (p/"layout.blood").symlink_to(p/"package.blood")
            with self.assertRaises(HarnessRefusal):verify_package(p,files)

if __name__=="__main__":
    unittest.main()
