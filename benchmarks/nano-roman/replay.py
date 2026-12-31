"""Replay the exact, reviewed manual nano-roman benchmark; no general runner."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import selectors
import signal
import stat
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
PINS = {
    "app_min.py": "da906268fffe4ba021989168d87895c9b09b7418f1983e30449bd43ae7e146cf",
    "LICENSE": "26d6023aa29464b9dd2d6915d5413c0040e622620422bf5c783f9bbbd15b846e",
    "target/main.blood": "8c7173daaeb13038eeaa08a6e1f78ce4740434840aa63eaba23fd0013a9ca73f",
    "target/package.blood": "b192f3ef621cb1b66c28ca37585eb5fb5e13320cb6366f103e230f800c4c9b08",
    "target/nano-roman": "37043630003842a44cbff0dbcf810480c442021d1d110a563dee099b1f142857",
    "roman-gold-96.jsonl": "46808e2aae204fb8f6247a24fb0e9ae0fa5cd6e3c82c0bbde26578520b21f3bd",
}


def snapshot(include_frozen_binary=True):
    observed = {}
    for name, digest in PINS.items():
        if name == 'target/nano-roman' and not include_frozen_binary:
            continue
        fd = os.open(ROOT / name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError(f"{name}: expected regular file")
            data = stream.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024 or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"{name}: reviewed SHA-256 pin mismatch")
        observed[name] = data
    return observed


def run(data, mode, argv, preflight=False):
    """Fixed trusted input/profile only. Fail if extra namespace setup fails."""
    fd = os.memfd_create("verified-benchmark-input", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
    p = None
    try:
        offset = 0
        while offset < len(data):
            offset += os.write(fd, data[offset:])
        os.lseek(fd, 0, os.SEEK_SET)
        fcntl.fcntl(
            fd, fcntl.F_ADD_SEALS,
            fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL,
        )
        cmd = [
            "/usr/bin/timeout", "-k", "0.2s", "3s",
            "/usr/bin/prlimit", "--as=268435456", "--cpu=2", "--fsize=1048576",
            "--nofile=64", "--core=0", "--",
            "/usr/bin/unshare", "--user", "--map-root-user", "--net", "--",
            "/usr/bin/bwrap", "--unshare-all", "--unshare-user", "--share-net",
            "--die-with-parent", "--new-session", "--clearenv", "--disable-userns",
            "--assert-userns-disabled", "--cap-drop", "ALL",
        ]
        mounts = [
            ("/usr/bin/env", "/env"),
            ("/usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2", "/lib64/ld-linux-x86-64.so.2"),
            ("/usr/lib/x86_64-linux-gnu/libc.so.6", "/lib/x86_64-linux-gnu/libc.so.6"),
        ]
        if mode == "source":
            mounts.extend([
                ("/usr/bin/python3.13", "/usr/bin/python3.13"),
                ("/usr/lib/python3.13", "/usr/lib/python3.13"),
            ])
            mounts.extend(
                ("/usr/lib/x86_64-linux-gnu/" + lib, "/lib/x86_64-linux-gnu/" + lib)
                for lib in ("libm.so.6", "libz.so.1", "libexpat.so.1")
            )
        elif mode != "target":
            raise ValueError("unknown worker mode")
        for src, dst in mounts:
            cmd.extend(("--ro-bind", src, dst))
        if mode == "source":
            cmd.extend(("--dir", "/input", "--ro-bind-data", str(fd), "/input/app_min.py"))
        else:
            cmd.extend(("--perms", "0555", "--ro-bind-data", str(fd), "/nano-roman"))
        cmd.extend((
            "--size", "8388608", "--tmpfs", "/tmp", "--remount-ro", "/", "--chdir", "/tmp",
            "--", "/env", "-i", "PATH=/usr/bin", "HOME=/tmp", "LC_ALL=C.UTF-8",
        ))
        if mode == "source":
            cmd.extend(("/usr/bin/python3.13", "-I", "-S", "-B"))
            cmd.extend(argv if preflight else ["/input/app_min.py", *argv])
        else:
            cmd.extend(("/nano-roman", *argv))
        p = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            pass_fds=(fd,), close_fds=True, start_new_session=True,
            env={"PATH": "/usr/bin", "LC_ALL": "C.UTF-8"},
        )
        os.close(fd)
        fd = None
        with selectors.DefaultSelector() as selector:
            buffers = {}
            for stream in (p.stdout, p.stderr):
                selector.register(stream, selectors.EVENT_READ)
                buffers[stream] = bytearray()
            end = time.monotonic() + 4.0
            cap = 4096
            while selector.get_map():
                remaining = end - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError("harness deadline exceeded")
                for key, _ in selector.select(remaining):
                    stream = key.fileobj
                    chunk = os.read(stream.fileno(), min(1024, cap + 1 - len(buffers[stream])))
                    if chunk:
                        buffers[stream].extend(chunk)
                        if len(buffers[stream]) > cap:
                            raise RuntimeError("output exceeds 4096-byte capture cap")
                    else:
                        selector.unregister(stream)
            rc = p.wait(timeout=max(0.001, end - time.monotonic()))
            return rc, bytes(buffers[p.stdout]), bytes(buffers[p.stderr])
    finally:
        if fd is not None:
            os.close(fd)
        if p is not None:
            if p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                p.wait(timeout=2)
            p.stdout.close()
            p.stderr.close()


def channels(result):
    return {"exit": result[0], "stdout_hex": result[1].hex(), "stderr_hex": result[2].hex()}


def observe(data, binary, *, include_frozen_binary):
    source = data["app_min.py"]
    cases = [json.loads(line) for line in data["roman-gold-96.jsonl"].splitlines()]
    if len(cases) != 96 or len({c["id"] for c in cases}) != 96 or len({tuple(c["argv"]) for c in cases}) != 96:
        raise ValueError("incorrect frozen oracle")
    for case in cases:
        args = case["argv"]
        if len(args) > 4 or any(len(a) > 64 or any(not 32 <= ord(ch) <= 126 for ch in a) for a in args):
            raise ValueError("out-of-domain oracle case")
        joined = " ".join(args)
        if len(joined) > 128 or (joined.isdigit() and int(joined) > 999999):
            raise ValueError("out-of-domain oracle case")
    probe = (
        "import os; assert set(os.environ)=={'PATH','HOME','LC_ALL'}; "
        "assert not os.access('/input/app_min.py',os.W_OK); "
        "assert os.path.getsize('/input/app_min.py')==580; "
        "assert all(not os.path.exists(p) for p in "
        "('/workspace','/root','/home','/usr/bin/blood','/usr/bin/sh','/usr/bin/ssh')); "
        "print('trusted worker preflight OK')"
    )
    if run(source, "source", ["-c", probe], True) != (0, b"trusted worker preflight OK\n", b""):
        raise RuntimeError("source worker preflight failed")
    if run(binary, "target", ["42"]) != (0, b"XLII\n", b""):
        raise RuntimeError("target-only worker preflight failed")
    digest = hashlib.sha256()
    matched = 0
    for case in cases:
        expected = case["exit_code"], case["stdout"].encode(), case["stderr"].encode()
        original = run(source, "source", case["argv"])
        target = run(binary, "target", case["argv"])
        row = {
            "id": case["id"], "argv": case["argv"], "expected": channels(expected),
            "source": {**channels(original), "match": original == expected},
            "target": {**channels(target), "match": target == expected},
            "source_equals_target": original == target,
        }
        line = json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n"
        sys.stdout.write(line)
        sys.stdout.flush()
        digest.update(line.encode())
        matched += original == expected == target
    if snapshot(include_frozen_binary) != data:
        raise RuntimeError("input pin changed during run")
    print(json.dumps({
        "replay_mode": "frozen-binary" if include_frozen_binary else "fresh-reviewed-build",
        "binary_sha256": hashlib.sha256(binary).hexdigest(),
        "frozen_observed_binary_sha256": PINS["target/nano-roman"],
        "matches_frozen_binary": hashlib.sha256(binary).hexdigest() == PINS["target/nano-roman"],
        "matched": matched, "total": 96, "observations_sha256": digest.hexdigest(),
    }, sort_keys=True), file=sys.stderr)
    return 0 if matched == 96 else 1


def main():
    data = snapshot()
    return observe(data, data["target/nano-roman"], include_frozen_binary=True)


if __name__ == "__main__":
    sys.exit(main())
