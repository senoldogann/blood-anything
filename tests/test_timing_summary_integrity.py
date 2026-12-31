"""Current data-only timing verification; keep the prior archived scripts intact."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1] / "benchmarks" / "nano-roman"
CURRENT = ROOT / "verify_timing_summary.py"
VARIANTS = (("manual", ROOT), ("automatic", ROOT / "automatic"))
HISTORICAL = {
    "manual": ("0bdb4f74d7464de9e1a5c1e208641487136019f4b50d1cf326debb9cc28191b6",
               "364ab308c0c5ce93d81e7d88b760d3f69536907b456f2cc12e6adb319a541374"),
    "automatic": ("0e4bd5474fa4c307d5faa3d0bd04440bcf80243717fb67fcc297dae993e90d82",
                  "fbd48789f8cc6f687aae646d2f4a0fe8895b143b63010365afb7dad06dcca0f7"),
}
OPTIMIZED_ERROR = b"Python optimization (-O/-OO) is unsupported for timing verification"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def invoke(script, args, cwd, optimize=0):
    command=[sys.executable,"-I","-S","-B"]
    if optimize:
        command.append("-"+"O"*optimize)
    command.extend([str(script),*map(str,args)])
    return subprocess.run(command,cwd=cwd,input=b"",env={"PATH":"","LC_ALL":"C"},
                          capture_output=True,check=False,timeout=30)


def dump_rows(path,rows):
    path.write_text("".join(json.dumps(row,sort_keys=True,separators=(",",":"))+"\n" for row in rows),encoding="ascii")


def mutate(rows,case):
    observed=next(row for row in rows if row.get("kind")=="pair" and row.get("timed"))
    if case=="stdout": observed["target"]["stdout_sha256"]="0"*64
    elif case=="stderr": observed["source"]["stderr_sha256"]="0"*64
    elif case=="exit": observed["source"]["exit_code"]=99
    elif case=="status": observed["target"]["status"]="failed"
    elif case=="order": observed["order"]="BA" if observed["order"]=="AB" else "AB"
    elif case=="count": rows.remove(observed)
    elif case=="complete": rows[-1]["all_observations_verified"]=False
    else: raise AssertionError(case)


class TimingSummaryIntegrityTests(unittest.TestCase):
    def assert_rejected(self,result,optimized=0):
        self.assertNotEqual(result.returncode,0,"tampered or unsupported verification unexpectedly succeeded")
        if optimized:
            self.assertIn(OPTIMIZED_ERROR,result.stderr)
        if result.stdout:
            try: report=json.loads(result.stdout)
            except ValueError: report={}
            self.assertIsNot(report.get("all_expected_bytes_and_exit_matched"),True)

    def test_public_summary_refuses_tampered_fresh_observations_even_under_optimization(self):
        for name,variant in VARIANTS:
            with self.subTest(variant=name), tempfile.TemporaryDirectory() as work:
                fresh=Path(work)
                original=variant/"paired-session-0.jsonl"
                raw=original.read_bytes()
                original_sha=sha(raw)
                copied=fresh/original.name
                copied.write_bytes(raw)
                errors=fresh/"paired-session-0.stderr"
                errors.write_bytes(b"")
                args=[name,"0","--results-dir",fresh]
                # Preserve exact valid normal output of the historical verifier.
                prior=invoke(variant/"summarize_roman_timing.py",args[1:],fresh)
                self.assertEqual(prior.returncode,0,prior.stderr)
                valid=invoke(CURRENT,args,fresh)
                self.assertEqual(valid.returncode,0,valid.stderr)
                self.assertEqual(valid.stdout,prior.stdout)
                summary=json.loads(valid.stdout)
                self.assertEqual(summary["status"],"verified paired observations")
                self.assertIs(summary["all_expected_bytes_and_exit_matched"],True)
                self.assertEqual(summary["pooled"]["pairs"],360)
                for optimized in (1,2):
                    # Even intact input cannot enter an optimized verifier.
                    self.assert_rejected(invoke(CURRENT,args,fresh,optimized),optimized)
                for case in ("stdout","stderr","exit","status","order","count","complete","stderr-file"):
                    copied.write_bytes(raw)
                    errors.write_bytes(b"")
                    if case=="stderr-file":
                        errors.write_bytes(b"unexpected evidence diagnostic\n")
                    else:
                        rows=[json.loads(line) for line in raw.splitlines()]
                        mutate(rows,case)
                        dump_rows(copied,rows)
                        self.assertNotEqual(sha(copied.read_bytes()),original_sha)
                    for optimized in (0,1,2):
                        with self.subTest(case=case,optimized=optimized):
                            self.assert_rejected(invoke(CURRENT,args,fresh,optimized),optimized)
                self.assertEqual(sha(original.read_bytes()),original_sha)

    def test_domain_and_historical_verifier_identity(self):
        with tempfile.TemporaryDirectory() as work:
            fresh=Path(work)
            canonical=fresh/"canonical"
            canonical.mkdir()
            (canonical/"roman-gold-96.jsonl").write_bytes(b"not the pinned canonical gold\n")
            args=["automatic","0","--canonical-dir",canonical]
            for optimized in (0,1,2):
                self.assert_rejected(invoke(CURRENT,args,fresh,optimized),optimized)
            for args in (["manual"],["automatic","0","0"],["manual","0","--canonical-dir",canonical]):
                self.assert_rejected(invoke(CURRENT,args,fresh))
            # A copied wrapper can resolve only its fixed historical script.
            # This harmless fake would write a marker if a path/hash check were bypassed.
            replica=fresh/"replica"
            replica.mkdir()
            wrapper=replica/CURRENT.name
            shutil.copy2(CURRENT,wrapper)
            marker=fresh/"must-not-be-created"
            legacy=replica/"summarize_roman_timing.py"
            legacy.write_text(f"from pathlib import Path\nPath({str(marker)!r}).write_text('executed')\n")
            self.assert_rejected(invoke(wrapper,["manual","0"],fresh))
            self.assertFalse(marker.exists())
            if os.name=="posix":
                legacy.unlink()
                legacy.symlink_to(ROOT/legacy.name)
                self.assert_rejected(invoke(wrapper,["manual","0"],fresh))
                self.assertFalse(marker.exists())

    def test_frozen_metadata_scripts_and_raw_evidence_unchanged(self):
        self.assertEqual(sha((ROOT/"roman-gold-96.jsonl").read_bytes()),"46808e2aae204fb8f6247a24fb0e9ae0fa5cd6e3c82c0bbde26578520b21f3bd")
        for name,variant in VARIANTS:
            script_sha,metadata_sha=HISTORICAL[name]
            metadata_raw=(variant/"metadata.json").read_bytes()
            self.assertEqual(sha(metadata_raw),metadata_sha)
            timing=json.loads(metadata_raw)["timing"]
            self.assertEqual(sha((variant/"summarize_roman_timing.py").read_bytes()),script_sha)
            self.assertEqual(timing["published_summary_verifier_sha256"],script_sha)
            for file,key in (("time_roman_cli.py","published_driver_sha256"),("run_sealed_timing.py","published_launcher_sha256")):
                self.assertEqual(sha((variant/file).read_bytes()),timing[key])
            summary_raw=(variant/"paired-summary-three-sessions.json").read_bytes()
            self.assertEqual(sha(summary_raw),timing["summary_sha256"])
            for session in json.loads(summary_raw)["sessions"]:
                number=session["session"]
                self.assertEqual(sha((variant/f"paired-session-{number}.jsonl").read_bytes()),session["raw_sha256"])
                self.assertEqual((variant/f"paired-session-{number}.stderr").read_bytes(),b"")
