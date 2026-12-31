"""Run fresh timing sessions for only this reviewed automatic nano-roman baseline."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess

ROOT = Path(__file__).resolve().parent
SOURCE_SHA = "da906268fffe4ba021989168d87895c9b09b7418f1983e30449bd43ae7e146cf"
TARGET_SHA = "808feb06fb85e88b08727f4005795c8afff3a7e99ac7b39e459bf7103406ebc3"
GOLD_SHA = "46808e2aae204fb8f6247a24fb0e9ae0fa5cd6e3c82c0bbde26578520b21f3bd"
DRIVER_SHA = "5894c65a551f5582ef21a566a91e439517e09fd351f0fa01e766c32352d85b6e"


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


def read_pinned(path, sha, limit=1024 * 1024):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("reviewed material must be a regular file")
        data = stream.read(limit + 1)
    if len(data) > limit or digest(data) != sha:
        raise ValueError(f"{path.name}: reviewed SHA-256 pin mismatch")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native-output", required=True, type=Path,
                        help="output directory of a fresh verified automatic migration")
    parser.add_argument("--canonical-dir", type=Path, default=ROOT.parent)
    parser.add_argument("--output-dir", required=True, type=Path, help="new directory outside the evidence tree")
    parser.add_argument("--session", type=int, choices=range(3), nargs="+", default=[0, 1, 2])
    args = parser.parse_args()
    if len(set(args.session)) != len(args.session):
        raise ValueError("duplicate requested session")
    output = args.output_dir.resolve()
    if output == ROOT or ROOT in output.parents or output.exists():
        raise ValueError("use a new output directory outside this evidence tree")
    source = read_pinned(args.canonical_dir / "app_min.py", SOURCE_SHA)
    read_pinned(args.canonical_dir / "LICENSE", "26d6023aa29464b9dd2d6915d5413c0040e622620422bf5c783f9bbbd15b846e")
    gold = read_pinned(args.canonical_dir / "roman-gold-96.jsonl", GOLD_SHA)
    archived_receipt = read_pinned(args.canonical_dir / "automatic-receipt.json",
                                   "c5c95ad548167be7a90606a7490c4cd2e66a763bd079e493b253c808469890b8")
    archived = json.loads(archived_receipt)
    native = args.native_output
    read_pinned(native / "main.blood", "6cf51e5ea158c1003f297b85acf5750d3ca04ac574e73d007ef6e3f01068a8b4")
    read_pinned(native / "package.blood", "21e3d18b0585c61c61ae0e05d059677c60c79d310cdda09e6bef398e0918ae79")
    binary = read_pinned(native / "migrant", TARGET_SHA)
    # A new receipt must describe the exact archived artifact lineage and case
    # manifest. The executable itself is independently hash-pinned; no input
    # option can substitute arbitrary code or an unreviewed output.
    fd = os.open(native / "receipt.json", os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("fresh receipt must be a regular file")
        receipt_raw = stream.read(1024 * 1024 + 1)
    if len(receipt_raw) > 1024 * 1024:
        raise ValueError("fresh receipt exceeds size limit")
    receipt = json.loads(receipt_raw)
    for key in ("profile", "source_sha256", "cases_manifest_sha256", "target_source_sha256",
                "target_manifest_sha256", "binary_sha256", "case_count", "static_bounds"):
        if receipt.get(key) != archived[key]:
            raise ValueError(f"fresh automatic receipt {key} mismatch")
    if receipt.get("status") != "verified" or not all(receipt.get(key) is True for key in (
        "source_executed", "target_compiled", "native_executed"
    )):
        raise ValueError("fresh automatic artifact has no verified migration receipt")
    records = receipt["cases"]
    if len(records) != 96 or {r["id"] for r in records} != {r["id"] for r in archived["cases"]} or not all(
        r["status"] == "verified" and r["mismatches"] == [] and r["source_executed"] and r["native_executed"] for r in records
    ):
        raise ValueError("fresh automatic case records differ from the frozen verified set")
    driver = read_pinned(ROOT / "time_roman_cli.py", DRIVER_SHA)
    output.mkdir(mode=0o700, exist_ok=False)
    for session in sorted(args.session):
        measure(session, output, source, binary, gold, driver)
    for path, sha in ((args.canonical_dir / "app_min.py", SOURCE_SHA),
                      (args.canonical_dir / "roman-gold-96.jsonl", GOLD_SHA),
                      (native / "migrant", TARGET_SHA)):
        read_pinned(path, sha)
    print("New automatic timing observations only; archived timing data unchanged.")


if __name__ == "__main__":
    main()
