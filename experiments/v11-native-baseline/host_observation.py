"""Private in-memory sample collector, not a public arbitrary executable runner.

The reviewed host orchestrator must supply a verified authored-fixture artifact,
a frozen plan row and a fresh owned cwd. Run in a fresh single-purpose Linux
monitor process. No compiler, profiler, parser or other child process may have
run in that monitor first. The parent orchestrator verifies the checkout and
artifact identities before and after the sample, separately from this collector.
"""
from pathlib import Path
import resource
import sys
import time

from verify_record import verify

CAPTURE_LIMIT = 65536


def child_usage() -> tuple[int,float,float]:
    usage=resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_maxrss,usage.ru_utime,usage.ru_stime


def collect(run, artifact: Path, args: tuple[str,...], cwd: Path,
            environment: dict[str,str], *, mode: str, measurement_case: dict, emit_raw) -> dict:
    if sys.platform!="linux" or mode not in ("cli","driver"):
        raise ValueError("unapproved native sample mode or platform")
    if type(args) is not tuple or tuple(measurement_case["argv"])!=args:
        raise ValueError("native sample arguments differ from frozen plan row")
    # Largest reaped child RSS is meaningful for this direct invocation only
    # because the monitor has no earlier child processes. Linux ru_maxrss KiB.
    if child_usage()!=(0,0.0,0.0):
        raise ValueError("native sample monitor is not fresh")
    started=time.monotonic_ns()
    obs=run([str(artifact),*args],cwd,b"",timeout=5,environment=environment)
    outer_wall_ns=time.monotonic_ns()-started
    rss,user_cpu,system_cpu=child_usage()
    if (type(obs.stdout) is not bytes or type(obs.stderr) is not bytes or
            len(obs.stdout)>CAPTURE_LIMIT or len(obs.stderr)>CAPTURE_LIMIT or
            (obs.exit_code is not None and type(obs.exit_code) is not int) or
            (obs.error is not None and type(obs.error) is not str)):
        raise ValueError("invalid bounded process observation")
    raw={"stdout_hex":obs.stdout.hex(),"stderr_hex":obs.stderr.hex(),
         "exit_code":obs.exit_code,"error":obs.error,"outer_wall_ns":outer_wall_ns,
         "child_peak_rss_kib":rss,"child_user_cpu_s":user_cpu,"child_system_cpu_s":system_cpu}
    # Preserve the actual attempt *before* checking validity. Never select only
    # successful or fast samples; the caller must retain failure and stop.
    emit_raw(dict(raw))
    if obs.error is not None or not 1<=outer_wall_ns or rss<=0 or user_cpu<0 or system_cpu<0:
        raise ValueError("native sample unavailable or monitor resource observation incomplete")
    if mode=="driver":
        raw["driver"]=verify(obs.stdout,obs.stderr,obs.exit_code,measurement_case,
                             outer_wall_ns=outer_wall_ns)
    else:
        expected=measurement_case["warm_value"]
        if type(expected) is not int or not 0<=expected<=2147483647:
            raise ValueError("invalid frozen i32 expected result")
        wire=f'{{"schema":"i32","value":{expected}}}\n'.encode("ascii")
        if (obs.stdout,obs.stderr,obs.exit_code)!=(wire,b"",0):
            raise ValueError("native CLI result differs from frozen independent gold")
    return raw
