"""Authored target-only distinct8 regression gates; no original TS execution."""
import hashlib
import os
from pathlib import Path
import tempfile
import time
import unittest

from blood_anything.blood_ts_array_project_distinct8_emit import emit_blood_ts_array_project_distinct8
from blood_anything.process_capture import run_captured
from blood_anything.process_environment import blood_compiler_environment, runtime_environment

import test_blood_ts_array_project_native as baseline
from test_blood_ts_array_project_distinct8_emit import multiple_calls

COMPILER = os.environ.get("BLOOD_ANYTHING_REAL_COMPILER")
F5_SOURCE = (5035,"551d143b7374da61022632e03310cfaf473f7e91a592ec880775ac6f61289adf")
F5_PROBE = (33346,"d80047c0a82685edd213dccb6171bf299d1792ee94a7cc21f45d0f9d46f82923")
MULTI_SOURCE = (3948,"e743926454e105ca60a31b83143d5d3a68a2fc58a226f21743ddbcb6e230fc08")
MULTI_PROBE = (12177,"6576ca4209b02d08301ee3f68e480fbe41c7bc1696c7274347ca618e202d1e92")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def first(values):
    # Independent first-position predicate, not backend bitmap or IR predictor.
    return tuple(x for i,x in enumerate(values) if x not in values[:i])


def xor_gold(a,b):
    return tuple(x for x in first(a+b) if (x in a)!=(x in b))


def transition_rows():
    fixed=(63,64,0,63,9999,64,128,0,1,9999)
    rows=[]
    for n in (7,8,9,10):
        for pattern,v in (("equal-high",(9999,)*n),
                          ("alternating",tuple((0,9999)[i%2] for i in range(n))),
                          ("unique-high",tuple(range(9999,9999-n,-1))),
                          ("fixed",fixed[:n])):
            for direction,values in (("forward",v),("reverse",v[::-1])):
                a,b=values[:n//2],values[n//2:]
                rows.append((n,pattern,direction,values,a,b,first(values),xor_gold(a,b)))
    return tuple(rows)


def root_strata():
    mixed=tuple(300*i+1 for i in range(32))
    mixed_right=tuple(x for pair in zip(mixed[::2],
                      (300*i+99 for i in range(16))) for x in pair)
    strata=(((),()),((9999,0),(9999,)),((9999,)*32,(9999,)*32),
            ((0,9999)*16,(9999,0)*16),
            (tuple(range(32)),tuple(range(32,64))),
            (tuple(range(32)),tuple(range(9999,9967,-1))),
            (tuple(range(32)),tuple(range(16,48))),
            (mixed,mixed_right))
    return tuple(row for a,b in strata for row in ((a,b),(a[::-1],b[::-1])))


def _blood_vec(values):
    return "["+", ".join(f"{v}i32" for v in values)+"]"


TRANSITION_HELPER = b"""priv fn m1_c2_transition(mut values: Vec<i32>, mut left: Vec<i32>, mut right: Vec<i32>,
                           leaf_gold: Vec<i32>, root_gold: Vec<i32>) -> u8 fails { std.NotFound } {
    let v_before = values.clone()
    let l_before = left.clone()
    let r_before = right.clone()
    let leaf = f3(values)?
    let root = f4(left, right)?
    if leaf != leaf_gold || root != root_gold { return 5 }
    if values != v_before || left != l_before || right != r_before { return 5 }
    m1_probe_mark(mut leaf, 3130i32)?
    if root != root_gold { return 5 }
    m1_probe_mark(mut root, 3131i32)?
    if values != v_before || left != l_before || right != r_before { return 5 }
    m1_probe_mark(mut values, 2700i32)?
    m1_probe_mark(mut left, 2701i32)?
    m1_probe_mark(mut right, 2702i32)?
    if !m1_probe_marked(leaf, leaf_gold, 3130i32) { return 5 }
    if !m1_probe_marked(root, root_gold, 3131i32) { return 5 }
    0
}

"""
PRIVATE_TINY_PROBE = b"""        {
            let private_tiny: Vec<i32> = [-1i32, 10000i32, -1i32]
            let tiny_before = private_tiny.clone()
            let tiny_gold: Vec<i32> = [-1i32, 10000i32]
            let tiny_result = m1_distinct(private_tiny)?
            if tiny_result != tiny_gold || private_tiny != tiny_before { return 4 }
            m1_probe_mark(mut tiny_result, 3132i32)?
            if private_tiny != tiny_before { return 4 }
            m1_probe_mark(mut private_tiny, 2703i32)?
            if !m1_probe_marked(tiny_result, tiny_gold, 3132i32) { return 4 }
        }
"""
C_BITMAP_REFUSALS = b"""        {
            let low: Vec<i32> = [0i32, 1i32, 2i32, 3i32, 4i32, 5i32, 6i32, 7i32, -1i32]
            let high: Vec<i32> = [0i32, 1i32, 2i32, 3i32, 4i32, 5i32, 6i32, 7i32, 10000i32]
            let low_before = low.clone()
            let high_before = high.clone()
            let invalid_low = try { let _ = m1_distinct(low)?; false } catch { std.NotFound {} => true }
            let invalid_high = try { let _ = m1_distinct(high)?; false } catch { std.NotFound {} => true }
            if !invalid_low || !invalid_high || low != low_before || high != high_before { return 4 }
        }
"""



def f5_probe_source(source):
    driver=baseline.ownership_driver()
    if ((len(source),digest(source))!=F5_SOURCE or
            not driver.startswith(baseline.GENERATED_HEADER) or
            (len(driver),digest(driver))!=(12646,baseline.DRIVER_PIN) or
            source.count(baseline.GENERATED_MAIN)!=1):
        raise ValueError("unexpected fixed F5 ownership input")
    probe=source[:source.index(baseline.GENERATED_MAIN)]+driver[len(baseline.GENERATED_HEADER):]
    entry=baseline.PROBE_MAIN
    marker=b'        std.sys.Stdio.write_out("m1 ownership observations passed\\n")?'
    if probe.count(entry)!=1 or probe.count(marker)!=1:
        raise ValueError("unexpected fixed F5 ownership markers")
    probe=probe.replace(entry,TRANSITION_HELPER+entry,1)
    extra=b""
    for _,_,_,v,a,b,leaf,root in transition_rows():
        extra+=(
            "        {\n"
            f"            let values: Vec<i32> = {_blood_vec(v)}\n"
            f"            let left: Vec<i32> = {_blood_vec(a)}\n"
            f"            let right: Vec<i32> = {_blood_vec(b)}\n"
            f"            let result = m1_c2_transition(mut values, mut left, mut right, {_blood_vec(leaf)}, {_blood_vec(root)})?\n"
            "            if result != 0u8 { return result }\n"
            "        }\n").encode("ascii")
    probe=probe.replace(marker,extra+PRIVATE_TINY_PROBE+C_BITMAP_REFUSALS+marker,1)
    if (len(probe),digest(probe))!=F5_PROBE:
        raise ValueError("unexpected fixed F5 optimized ownership source")
    return probe


def multi_cases():
    v=(63,64,0,63,9999,64,128,0,1,9999)
    # Both sides of the cutoff on both operands; cross-vector duplicates
    # and same-input calls must not be deduped across concatenation.
    return (
        ((),(),False),
        ((4,2,4),(2,7,2),False),
        (v[:7],v[:8],False),
        (v[:8],v[:9],False),
        (v[:9],v[:10],False),
        (v[:10][::-1],v[:7][::-1],False),
        ((9999,)*9,(0,9999)*4,False),
        (tuple(range(9999,9989,-1)),tuple(range(9)),False),
        (tuple(range(32)),tuple(range(9999,9967,-1)),False),
        ((0,9999)*16,(9999,0)*16,False),
        ((9999,)*32,(9999,)*32,True),
        (v[:9],v[:9],True),
    )


def multi_gold(a,b):
    return first(a)+first(b)


MULTI_HELPER = b"""priv fn m1_multi_case(mut left: Vec<i32>, mut right: Vec<i32>,
                        g0: Vec<i32>, g1: Vec<i32>, whole: Vec<i32>, same: bool)
                        -> u8 fails { std.NotFound } {
    let l_before = left.clone()
    let r_before = right.clone()
    let v0 = f0(left)?
    let v1 = if same { f0(left)? } else { f0(right)? }
    let result = if same { f1(left, left)? } else { f1(left, right)? }
    if v0 != g0 || v1 != g1 || result != whole { return 1 }
    if left != l_before || right != r_before { return 2 }
    m1_probe_mark(mut v0, 3150i32)?
    if v1 != g1 || result != whole { return 3 }
    m1_probe_mark(mut v1, 3151i32)?
    if result != whole { return 3 }
    m1_probe_mark(mut result, 3152i32)?
    if left != l_before || right != r_before { return 2 }
    m1_probe_mark(mut left, 2720i32)?
    m1_probe_mark(mut right, 2721i32)?
    if !m1_probe_marked(v0, g0, 3150i32) { return 3 }
    if !m1_probe_marked(v1, g1, 3151i32) { return 3 }
    if !m1_probe_marked(result, whole, 3152i32) { return 3 }
    0
}

"""


def multi_probe_source(source):
    old=baseline.ownership_driver()
    marker=b"priv fn m1_probe_case("
    if ((len(source),digest(source))!=MULTI_SOURCE or
            source.count(baseline.GENERATED_MAIN)!=1 or
            old.count(marker)!=1 or
            (len(old),digest(old))!=(12646,baseline.DRIVER_PIN)):
        raise ValueError("unexpected fixed multi ownership input")
    probe=source[:source.index(baseline.GENERATED_MAIN)]
    probe+=old[len(baseline.GENERATED_HEADER):old.index(marker)]+MULTI_HELPER
    probe+=baseline.PROBE_MAIN+b"    try {\n"
    for a,b,same in multi_cases():
        g0,g1=first(a),first(b)
        literal="true" if same else "false"
        probe+=(
            "        {\n"
            f"            let left: Vec<i32> = {_blood_vec(a)}\n"
            f"            let right: Vec<i32> = {_blood_vec(b)}\n"
            f"            let result = m1_multi_case(mut left, mut right, {_blood_vec(g0)}, {_blood_vec(g1)}, {_blood_vec(g0+g1)}, {literal})?\n"
            "            if result != 0u8 { return result }\n"
            "        }\n").encode("ascii")
    probe+=b"""        std.sys.Stdio.write_out("m1 multi distinct ownership passed\\n")?
        0
    } catch {
        std.NotFound {} => 127,
        _ => ?,
    }
}
"""
    if (len(probe),digest(probe))!=MULTI_PROBE:
        raise ValueError("unexpected fixed multi optimized ownership source")
    return probe


class Distinct8NativeHarnessTests(unittest.TestCase):
    def test_exact_native_harness_inventory_and_pinned_probes(self):
        f5=emit_blood_ts_array_project_distinct8(baseline.PLAN,baseline.DOMAIN)
        multi=emit_blood_ts_array_project_distinct8(multiple_calls(),baseline.DOMAIN)
        self.assertEqual((len(f5.source.encode()),f5.source_sha256),F5_SOURCE)
        self.assertEqual((len(multi.source.encode()),multi.source_sha256),MULTI_SOURCE)
        self.assertEqual(multi.certificate.expanded_distinct_evaluations,2)
        self.assertEqual((multi.certificate.max_work,multi.certificate.max_materialized_cells),(13607,2012))
        source=f5.source.encode("ascii")
        own=f5_probe_source(source)
        self.assertEqual((len(own),digest(own)),F5_PROBE)
        self.assertEqual(own.count(b"let result = m1_probe_case("),10)
        self.assertEqual(own.count(b"let result = m1_c2_transition("),32)
        msource=multi.source.encode("ascii")
        mprobe=multi_probe_source(msource)
        self.assertEqual((len(mprobe),digest(mprobe)),MULTI_PROBE)
        self.assertEqual(mprobe.count(b"let result = m1_multi_case("),12)
        for raw,probe in ((source,own),(msource,mprobe)):
            self.assertEqual(probe[:raw.index(baseline.GENERATED_MAIN)],raw[:raw.index(baseline.GENERATED_MAIN)])
            self.assertEqual(probe.count(baseline.PROBE_MAIN),1)
            self.assertNotIn(baseline.GENERATED_MAIN,probe)
        self.assertEqual(len(root_strata()),16)
        self.assertEqual(len(transition_rows()),32)
        self.assertEqual(len(multi_cases()),12)
        self.assertEqual(multi_gold((4,2,4),(2,7,2)),(4,2,2,7))
        self.assertEqual(multi_gold(tuple(range(32)),tuple(range(9999,9967,-1)))[:32],tuple(range(32)))
        for n,pattern,direction,v,a,b,leaf,root in transition_rows():
            self.assertEqual(a+b,v)
            self.assertEqual(len(v),n)
            self.assertEqual(leaf,tuple(dict.fromkeys(v)))
            self.assertEqual(root,baseline.gold(a,b)[4])
        for a,b,same in multi_cases():
            self.assertLessEqual(len(a),32)
            self.assertLessEqual(len(b),32)
            if same: self.assertEqual(a,b)
        with self.assertRaises(ValueError):
            f5_probe_source(source+b"\n")
        with self.assertRaises(ValueError):
            multi_probe_source(msource+b"\n")


@unittest.skipUnless(COMPILER,"real Blood compiler unavailable")
class Distinct8NativeTests(unittest.TestCase):
    def remaining(self, cap):
        seconds=int(self.deadline-time.monotonic())
        self.assertGreaterEqual(seconds,1,"distinct8 native gate deadline exhausted")
        return min(cap,seconds)

    def compiler(self,stage,root,*args,quiet=False,timeout=90):
        result=run_captured([str(Path(COMPILER).resolve()),*args],root,b"",
                            self.remaining(timeout),blood_compiler_environment(),65536)
        self.assertTrue(result.error is None and result.exit_code==0 and
                        (not quiet or result.stderr==b""),
                        baseline.observation_diagnostic(stage,result))
        return result

    def observe(self,stage,binary,args,expected):
        result=run_captured([str(binary),*args],binary.parent,b"",
                            self.remaining(5),runtime_environment(),65536)
        self.assertTrue(result.error is None and (result.exit_code,result.stdout,result.stderr)==expected,
                        baseline.observation_diagnostic(stage,result))

    def build(self,root,source,probe=False):
        root.mkdir()
        (root/"main.blood").write_bytes(source)
        (root/"package.blood").write_bytes(baseline.PACKAGE)
        label="probe" if probe else "original"
        self.compiler("check-"+label,root,"check","main.blood","--offline",quiet=True)
        self.compiler("lint-"+label,root,"lint","main.blood",quiet=True)
        binary=root/("migrant.exe" if os.name=="nt" else "migrant")
        self.compiler("build-"+label,root,"build","migrant.main","--release","-o",str(binary),"--offline")
        self.assertTrue(binary.is_file() and not binary.is_symlink())
        return binary,baseline_hash(binary)

    def test_native_distinct8_exact_f5_and_multi_evaluation(self):
        self.deadline=time.monotonic()+240
        f5=emit_blood_ts_array_project_distinct8(baseline.PLAN,baseline.DOMAIN)
        multi=emit_blood_ts_array_project_distinct8(multiple_calls(),baseline.DOMAIN)
        self.assertEqual(multi.certificate.expanded_distinct_evaluations,2)
        sources=(f5.source.encode("ascii"),multi.source.encode("ascii"))
        self.assertEqual((len(sources[0]),digest(sources[0])),F5_SOURCE)
        self.assertEqual((len(sources[1]),digest(sources[1])),MULTI_SOURCE)
        probes=(f5_probe_source(sources[0]),multi_probe_source(sources[1]))
        self.assertEqual(len(baseline.heldout()),33)
        self.assertEqual(len(baseline.MALFORMED),24)
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            version=self.compiler("version",root,"--version",quiet=True,timeout=5)
            self.assertTrue((version.stdout.strip(),version.stderr)==(baseline.VERSION,b""),
                            baseline.observation_diagnostic("version",version))
            artifacts=[]
            for label,source,probe in zip(("f5","multi"),sources,probes,strict=True):
                cli,cli_hash=self.build(root/(label+"-cli"),source)
                native,native_hash=self.build(root/(label+"-ownership"),probe,probe=True)
                artifacts.extend(((cli,cli_hash,source),(native,native_hash,probe)))
                if label=="f5":
                    for a,b in baseline.heldout():
                        self.observe("run-valid",cli,baseline.argv(a,b),(0,baseline.wire(baseline.gold(a,b)[4]),b""))
                    self.observe("run-valid",cli,("0002","0001","0002","0001","0002"),(0,baseline.wire((1,)),b""))
                    self.observe("run-valid",cli,("0000","0000"),(0,baseline.wire(()),b""))
                    for a,b in root_strata():
                        self.observe("run-valid",cli,baseline.argv(a,b),(0,baseline.wire(xor_gold(a,b)),b""))
                    for _,_,_,_,a,b,_,expected in transition_rows():
                        self.observe("run-valid",cli,baseline.argv(a,b),(0,baseline.wire(expected),b""))
                    self.observe("run-ownership",native,(),(0,b"m1 ownership observations passed\n",b""))
                else:
                    for a,b,_ in multi_cases():
                        self.observe("run-valid",cli,baseline.argv(a,b),(0,baseline.wire(multi_gold(a,b)),b""))
                    self.observe("run-valid",cli,("0002","0001","0002","0001","0002"),(0,baseline.wire((1,2,2)),b""))
                    self.observe("run-valid",cli,("0000","0000"),(0,baseline.wire(()),b""))
                    self.observe("run-ownership",native,(),(0,b"m1 multi distinct ownership passed\n",b""))
                for args in baseline.MALFORMED:
                    self.observe("run-invalid",cli,args,(126,b"",b"outside declared array-project transport\n"))
            for binary,expected_hash,source in artifacts:
                self.assertEqual(baseline_hash(binary),expected_hash)
                self.assertEqual((binary.parent/"main.blood").read_bytes(),source)
                self.assertEqual((binary.parent/"package.blood").read_bytes(),baseline.PACKAGE)


def baseline_hash(path):
    # Known generated binary in our own private temporary package.
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


if __name__=="__main__":
    unittest.main()
