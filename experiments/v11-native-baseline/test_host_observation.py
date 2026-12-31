"""In-memory baseline observation tests (authored synthetic results only)."""
from dataclasses import dataclass
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import host_observation


@dataclass
class Fake:
    stdout: bytes
    stderr: bytes
    exit_code: int | None
    error: str | None = None


class InMemoryObservationTests(unittest.TestCase):
    def setUp(self):
        self.case={"argv":["1","2"],"warm_value":5,"warm_checksum":10,"checksum":100}
        self.good=b"V11_BASELINE 5 10 100 100 1000 0 0 0 2 3 4\n"
        self.artifact=Path("/owned/verified")
        self.cwd=Path("/owned/fresh")
        self.env={"PATH":"","LC_ALL":"C"}
        self.raw=[]
        self.calls=[]

    def capture(self,obs,mode="driver"):
        def runner(argv,cwd,stdin=b"",**kw):
            self.calls.append((argv,cwd,stdin,kw))
            return obs
        with patch.object(host_observation.time,"monotonic_ns",side_effect=[1000,3000]), patch.object(
                host_observation,"child_usage",side_effect=[(0,0.0,0.0),(1234,0.001,0.002)]):
            return host_observation.collect(runner,self.artifact,("1","2"),self.cwd,self.env,
                                            mode=mode,measurement_case=self.case,emit_raw=self.raw.append)

    def test_driver_verifies_actual_streams_and_recorded_parent_wall(self):
        result=self.capture(Fake(self.good,b"",0))
        self.assertEqual(self.calls,[([str(self.artifact),"1","2"],self.cwd,b"",
                                      {"timeout":5,"environment":self.env})])
        self.assertEqual(result["driver"]["elapsed_ns"],1000)
        self.assertEqual(result["outer_wall_ns"],2000)
        self.assertEqual(result["child_peak_rss_kib"],1234)
        self.assertEqual(len(self.raw),1)
        self.assertEqual(self.raw[0]["stdout_hex"],self.good.hex())

    def test_impossible_driver_telemetry_and_runner_unavailable_preserve_raw_before_reject(self):
        for obs in (Fake(self.good.replace(b" 1000 ",b" 5000000001 "),b"",0),
                    Fake(b"",b"",None,"timeout after 5 seconds")):
            with self.subTest(obs=obs):
                self.raw.clear()
                with self.assertRaises(ValueError):self.capture(obs)
                self.assertEqual(len(self.raw),1)
                self.assertEqual(self.raw[0]["stdout_hex"],obs.stdout.hex())
                self.assertEqual(self.raw[0]["error"],obs.error)

    def test_exact_cli_completed_process_uses_independent_expected_wire(self):
        result=self.capture(Fake(b'{"schema":"i32","value":5}\n',b"",0),mode="cli")
        self.assertNotIn("driver",result)
        self.raw.clear()
        with self.assertRaises(ValueError):
            self.capture(Fake(b'{"schema":"i32","value":4}\n',b"",0),mode="cli")
        self.assertEqual(len(self.raw),1)

    def test_uncommitted_argument_sample_never_launches_child(self):
        with patch.object(host_observation,"child_usage",return_value=(0,0.0,0.0)):
            with self.assertRaises(ValueError):
                host_observation.collect(lambda *a,**kw:self.fail("must not launch"),self.artifact,
                                         ("999",),self.cwd,self.env,mode="driver",
                                         measurement_case=self.case,emit_raw=self.raw.append)
        self.assertEqual(self.raw,[])

    def test_nonfresh_monitor_never_launches_child(self):
        with patch.object(host_observation,"child_usage",return_value=(1234,0.1,0.2)):
            with self.assertRaises(ValueError):
                host_observation.collect(lambda *a,**kw:self.fail("must not launch"),self.artifact,
                                         ("1",),self.cwd,self.env,mode="driver",
                                         measurement_case=self.case,emit_raw=self.raw.append)
        self.assertEqual(self.raw,[])


if __name__=="__main__":
    unittest.main()
