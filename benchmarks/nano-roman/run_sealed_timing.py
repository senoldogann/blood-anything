"""Run fresh timing sessions for only this reviewed manual nano-roman baseline."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess

ROOT = Path(__file__).resolve().parent
SOURCE_SHA = "da906268fffe4ba021989168d87895c9b09b7418f1983e30449bd43ae7e146cf"
TARGET_SHA = "37043630003842a44cbff0dbcf810480c442021d1d110a563dee099b1f142857"
GOLD_SHA = "46808e2aae204fb8f6247a24fb0e9ae0fa5cd6e3c82c0bbde26578520b21f3bd"
DRIVER_SHA = "f5a24b8765eede06c94e3c17c7d443ee39b60fc239b9843fd7faf1b8429a2a82"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def measure(session, output, source, target, gold, driver):
    cmd = [
        "/usr/bin/timeout", "-k", "2s", "120s", "/usr/bin/prlimit", "--as=268435456",
        "--cpu=60", "--fsize=1048576", "--nofile=64", "--core=0", "--", "/usr/bin/unshare",
        "--user", "--map-root-user", "--net", "--", "/usr/bin/bwrap", "--unshare-all",
        "--unshare-user", "--share-net", "--die-with-parent", "--new-session", "--clearenv",
        "--disable-userns", "--assert-userns-disabled", "--cap-drop", "ALL",
        "--ro-bind", "/usr/bin/env", "/env",
        "--ro-bind", "/usr/bin/python3.13", "/usr/bin/python3.13",
        "--ro-bind", "/usr/lib/python3.13", "/usr/lib/python3.13",
        "--ro-bind", "/usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2", "/lib64/ld-linux-x86-64.so.2",
    ]
    for lib in ("libc.so.6", "libm.so.6", "libz.so.1", "libexpat.so.1"):
        cmd += ["--ro-bind", "/usr/lib/x86_64-linux-gnu/" + lib, "/lib/x86_64-linux-gnu/" + lib]
    cmd += ["--dir", "/input"]
    fds = []
    try:
        for data, sha, dest, mode in (
            (source, SOURCE_SHA, "/input/app_min.py", "0444"),
            (target, TARGET_SHA, "/nano-roman", "0555"),
            (gold, GOLD_SHA, "/input/gold.jsonl", "0444"),
            (driver, DRIVER_SHA, "/input/driver.py", "0444"),
        ):
            if digest(data) != sha:
                raise ValueError(f"{dest}: reviewed pin mismatch")
            fd = os.memfd_create(Path(dest).name, os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
            fds.append(fd)
            with os.fdopen(os.dup(fd), "wb") as stream:
                stream.write(data)
            os.lseek(fd, 0, os.SEEK_SET)
            seals = fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL
            fcntl.fcntl(fd, fcntl.F_ADD_SEALS, seals)
            if fcntl.fcntl(fd, fcntl.F_GET_SEALS) & seals != seals:
                raise RuntimeError("failed to seal reviewed input")
            cmd += ["--perms", mode, "--ro-bind-data", str(fd), dest]
        cmd += [
            "--size", "8388608", "--tmpfs", "/tmp", "--remount-ro", "/", "--chdir", "/tmp",
            "--", "/env", "-i", "PATH=/usr/bin", "HOME=/tmp", "LC_ALL=C.UTF-8",
            "/usr/bin/python3.13", "-I", "-S", "-B", "/input/driver.py",
            "--original", "/input/app_min.py", "--original-sha", SOURCE_SHA,
            "--target", "/nano-roman", "--gold", "/input/gold.jsonl", "--cwd", "/tmp",
            "--session", str(session),
        ]
        report = output / f"paired-session-{session}.jsonl"
        errors = output / f"paired-session-{session}.stderr"
        with report.open("xb") as out, errors.open("xb") as err:
            result = subprocess.run(
                cmd, env={"PATH": "/usr/bin", "LC_ALL": "C.UTF-8"},
                stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                pass_fds=tuple(fds), timeout=125, check=False,
            )
        if result.returncode or errors.stat().st_size != 0:
            raise RuntimeError(f"session {session}: failed or unexpected stderr, retain observations")
        rows = [json.loads(line) for line in report.read_bytes().splitlines()]
        if len(rows) != 367 or not all(rows[-1].get(key) is True for key in (
            "artifact_hashes_match", "working_directory_empty", "all_observations_verified"
        )):
            raise RuntimeError(f"session {session}: incomplete observations")
        print(f"session {session}: SHA-256 {digest(report.read_bytes())}")
    finally:
        for fd in fds:
            os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--clang-debs", required=True, type=Path)
    parser.add_argument("--scratch-parent", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path, help="new directory outside the evidence tree")
    parser.add_argument("--session", type=int, choices=range(3), nargs="+", default=[0, 1, 2])
    args = parser.parse_args()
    if len(set(args.session)) != len(args.session):
        raise ValueError("duplicate requested session")
    output = args.output_dir.resolve()
    if output == ROOT or ROOT in output.parents or output.exists():
        raise ValueError("use a new output directory outside this evidence tree")
    replay = runpy.run_path(str(ROOT / "replay.py"), run_name="reviewed_replay")
    inputs = replay["snapshot"](False)
    driver = (ROOT / "time_roman_cli.py").read_bytes()
    if digest(driver) != DRIVER_SHA:
        raise ValueError("timing driver pin mismatch")
    rebuild = runpy.run_path(str(ROOT / "rebuild_and_replay.py"), run_name="reviewed_rebuild")
    binary = rebuild["build"](args.archive, args.clang_debs, args.scratch_parent, inputs)
    if digest(binary) != TARGET_SHA:
        raise ValueError("fresh rebuild differs from observed binary; this frozen timing replay stops")
    # A byte-identical rebuild is the only allowed timing candidate. Archived
    # target-only correctness evidence remains separate from common-worker timing.
    output.mkdir(mode=0o700, exist_ok=False)
    for session in sorted(args.session):
        measure(session, output, inputs["app_min.py"], binary, inputs["roman-gold-96.jsonl"], driver)
    if replay["snapshot"](False) != inputs:
        raise RuntimeError("source/evidence changed during timing")
    print("New timing observations only; archived timing data unchanged.")


if __name__ == "__main__":
    main()
