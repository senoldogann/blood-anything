"""Static adapter and independent frame verifier. No generated target execution."""
import copy
import unittest
from adapter import generate, parse_output, blood_string, load_inputs, TransportRefusal, PredictedSourceError, DEFINITIONS, ABI

def ex(i,root,args): return {"id":i,"root":root,"arguments":args}
ONE=[ex("case:1","keep_other_verdict",[False,9,9])]
class AdapterTests(unittest.TestCase):
    def test_driver_invokes_real_root_not_embedded_gold_and_serializes_actual_result(self):
        ser,drv,plan=generate(DEFINITIONS,ABI,ONE)
        self.assertIn("migrant.logic.py_keep_other_verdict_14c421470117",drv)
        self.assertIn("migrant.wire.emit_",drv)
        self.assertIn("result",drv)
        self.assertEqual(drv.count("std.sys.Stdio.write_out"),1)
        self.assertIn("std.sys.Env.arg(0)",drv)
        self.assertNotIn("std.sys.Host",drv)
        self.assertIn("needs { std.sys.Stdio, std.sys.Env }",drv)
        self.assertEqual(plan["cases"][0]["id"],"case:1")
        self.assertNotIn("expected",str(plan))
        self.assertIn('if value { "true" } else { "false" }',ser)

    def test_complete_real_shape_but_no_gold_access_and_escapes(self):
        cases=load_inputs()
        self.assertEqual(len(cases),49)
        ser,drv,plan=generate(DEFINITIONS,ABI,cases)
        self.assertEqual(len(plan["cases"]),49)
        self.assertIn("std.Map.with_capacity",drv)
        self.assertIn("std.Set.with_capacity",drv)
        self.assertIn("std.Vec.with_capacity",drv)
        self.assertIn("std.text.push_quoted",ser)
        self.assertIn("pieces.sort()",ser)
        self.assertIn("landq.core.model.Change",ser)
        self.assertEqual(blood_string('a$var"\\'), '"a$$var\\"\\\\"')
        self.assertEqual(blood_string('${malicious}'), '"$$'+'{malicious}"')

    def test_verify_output_exact_case_order_contents_and_stderr(self):
        _,_,p=generate(DEFINITIONS,ABI,ONE)
        h=p["cases"][0]["output_schema"]
        good=('case:1\t["LQ1","'+h+'",false]\n').encode()
        # The adapter returns an observed frame, not an opinion about its expected result.
        self.assertEqual(parse_output(DEFINITIONS,ONE,good,0,b""),{"case:1":good.split(b"\t",1)[1]})
        for bad in [good.replace(b"false",b"0"),good.replace(b"false",b" false"),good+good,good[:-1],good.replace(b"case:1",b"wrong:1"),b"noise\n"+good,good.replace(b"LQ1",b"LQ2")]:
            with self.assertRaises(TransportRefusal): parse_output(DEFINITIONS,ONE,bad,0,b"")
        for code,stderr in ((1,b""),(0,b"unexpected"),(True,b"")):
            with self.assertRaises(TransportRefusal): parse_output(DEFINITIONS,ONE,good,code,stderr)

    def test_malformed_source_inputs_never_generate_native_code(self):
        for cases in ([], ONE+ONE,[{**ONE[0],"expected":True}],[ex("bad\t","keep_other_verdict",[False,9,9])],
                      [ex("ok","keep_other_verdict",[False,True,9])],[ex("ok","unknown",[])],
                      [ex("ok","window_after",[1,1,{"tag":"Retry"},{"tag":"WindowPolicy","minimum":0,"maximum":2,"grow":0}])]):
            with self.assertRaises((TransportRefusal,PredictedSourceError)): generate(DEFINITIONS,ABI,cases)
        stale=copy.deepcopy(ABI); stale["symbols"]["landq.core.model.Change"]["fields"][0]["source"]="broken"
        with self.assertRaises(TransportRefusal): generate(DEFINITIONS,stale,load_inputs())
