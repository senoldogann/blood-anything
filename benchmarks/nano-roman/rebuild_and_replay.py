"""Fresh, independently measured reconstruction from only verified source and tools.

No arbitrary executable path is accepted: the exact Blood release and Debian
clang packages must be supplied as local, SHA-256-pinned archives.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import runpy
import stat
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parent
RELEASE = (
    "blood-0.0.28-linux-x86_64.tar.gz", 149681457,
    "6722f48ec0407017595c0539682077132385607710f1657e3766884a6483365b",
)
DEBS = (
    ("clang-19_19.1.7-3+b1_amd64.deb", 116584,
     "bbb74458d782b7792b61b0eed92746df5e6d033778c045cf8c2b3835b7c4efc4"),
    ("libclang-cpp19_19.1.7-3+b1_amd64.deb", 13191148,
     "a7d2b6df51050834f6ea5c0d5e34869c2298b0bcdaa91eff17ba3db2cd545c47"),
    ("libclang-common-19-dev_19.1.7-3+b1_amd64.deb", 739932,
     "4018e40e2d4144fe38c45822e68cca63c1bf6c7872c3073ebb262ad4b2f9b8bc"),
)
HOST_ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}


def copy_verified(src, dst, size, digest):
    fd = os.open(src, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as source, dst.open("xb") as target:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size != size:
            raise ValueError(f"{src.name}: unexpected type or size")
        sha = hashlib.sha256()
        length = 0
        while length < size:
            block = source.read(min(1024 * 1024, size - length))
            if not block:
                raise ValueError(f"{src.name}: truncated while copying")
            length += len(block)
            sha.update(block)
            target.write(block)
        if source.read(1) or sha.hexdigest() != digest:
            raise ValueError(f"{src.name}: reviewed SHA-256 mismatch")


def checked_command(cmd, *, cwd, timeout=120):
    # All commands use explicit trusted system tools/pinned compiler; no shell.
    # Limit diagnostics to private files before reading them, not unbounded RAM.
    with tempfile.TemporaryFile(dir=cwd) as out, tempfile.TemporaryFile(dir=cwd) as err:
        result = subprocess.run(
            cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
            env=HOST_ENV, timeout=timeout, check=False,
        )
        out.seek(0)
        err.seek(0)
        output, errors = out.read(65537), err.read(65537)
        if len(output) > 65536 or len(errors) > 65536:
            raise RuntimeError("trusted tool produced oversized diagnostic")
        if result.returncode:
            raise RuntimeError("trusted tool failed: " + (errors or output).decode("utf-8", "replace")[:2000])
        return output, errors


def build(archive, clang_debs, scratch_parent, inputs):
    workspace = scratch_parent.resolve(strict=True)
    if not workspace.is_dir() or workspace == ROOT or ROOT in workspace.parents:
        raise ValueError("use a dedicated scratch directory outside this evidence directory")
    if any((parent / ".git").exists() for parent in (workspace, *workspace.parents)):
        raise ValueError("scratch and compiler cache must be outside source checkout roots")
    temp_base = Path(tempfile.gettempdir()).resolve()
    if workspace == temp_base or temp_base in workspace.parents:
        raise ValueError("scratch and compiler cache must be outside TMPDIR")
    with tempfile.TemporaryDirectory(prefix="manual-nano-rebuild-", dir=workspace) as work:
        root = Path(work)
        compiler_root, clang_root, project, cache, out = (root / part for part in (
            "blood-release", "clang-release", "project", "cache", "out"
        ))
        for directory in (compiler_root, clang_root, project, cache, out):
            directory.mkdir(mode=0o700)
        packed = root / RELEASE[0]
        copy_verified(archive, packed, RELEASE[1], RELEASE[2])
        with tarfile.open(packed, "r:gz") as tar:
            members = tar.getmembers()
            if any(not (entry.isfile() or entry.isdir()) for entry in members):
                raise ValueError("unexpected entry type in pinned Blood tar")
            tar.extractall(compiler_root, filter="data")
        for filename, size, digest in DEBS:
            package = root / filename
            copy_verified(clang_debs / filename, package, size, digest)
            # Exact verified Debian archives only; extraction is not installation.
            checked_command(["/usr/bin/dpkg-deb", "-x", str(package), str(clang_root)], cwd=root, timeout=60)
        compiler = compiler_root / "blood"
        clang = clang_root / "usr/lib/llvm-19/bin/clang"
        if hashlib.sha256(compiler.read_bytes()).hexdigest() != "988ce52183d0709b86602a9cc49d8a83282b25a636c196c384806868568cba10":
            raise ValueError("Blood executable digest mismatch")
        if hashlib.sha256(clang.read_bytes()).hexdigest() != "0a3c55936ac43954fbe4914e6e73b577ca9e35e75d89ef13d3e28c187f41ca1a":
            raise ValueError("clang executable digest mismatch")
        for name in ("main.blood", "package.blood"):
            with (project / name).open("xb") as stream:
                stream.write(inputs["target/" + name])
        # Fresh private build, read-only verified toolchain/source, new net and PID
        # namespaces, only designated scratch writable, no user home/repository.
        build_prefix = [
            "/usr/bin/timeout", "-k", "2s", "120s",
            "/usr/bin/prlimit", "--as=4294967296", "--cpu=90", "--fsize=268435456",
            "--nofile=256", "--core=0", "--",
            "/usr/bin/unshare", "--user", "--map-root-user", "--net", "--",
            "/usr/bin/bwrap", "--unshare-all", "--unshare-user", "--share-net",
            "--die-with-parent", "--new-session", "--clearenv", "--disable-userns",
            "--assert-userns-disabled", "--cap-drop", "ALL",
            "--ro-bind", "/usr", "/usr", "--ro-bind", "/lib", "/lib",
            "--ro-bind", "/lib64", "/lib64", "--proc", "/proc", "--dev", "/dev",
            "--ro-bind", str(compiler_root), "/blood-toolchain",
            "--ro-bind", str(clang_root), "/clang-toolchain",
            "--bind", str(project), "/project",
            "--ro-bind", str(project / "main.blood"), "/project/main.blood",
            "--ro-bind", str(project / "package.blood"), "/project/package.blood",
            "--bind", str(cache), "/cache", "--bind", str(out), "/output",
            "--size", "268435456", "--tmpfs", "/tmp", "--remount-ro", "/", "--chdir", "/project",
            "--", "/usr/bin/env", "-i", "HOME=/tmp", "LC_ALL=C",
            "PATH=/clang-toolchain/usr/lib/llvm-19/bin:/usr/bin:/bin",
            "LD_LIBRARY_PATH=/clang-toolchain/usr/lib/x86_64-linux-gnu",
            "BLOOD_STD_STORE=/blood-toolchain/std-store",
            "BLOOD_CC=/clang-toolchain/usr/lib/llvm-19/bin/clang",
            "BLOOD_CACHE_DIR=/cache", "BLOOD_OFFLINE=1", "/blood-toolchain/blood",
        ]
        version, errors = checked_command(build_prefix + ["--version"], cwd=root)
        if version.strip() != b"blood 0.0.28 (#de7e0ab5, store vintage #b6a0044a)" or errors:
            raise RuntimeError("unexpected pinned compiler version")
        checked_command(build_prefix + [
            "build", "nano_roman.main", "-o", "/output/nano-roman", "--offline",
        ], cwd=root)
        for name in ("main.blood", "package.blood"):
            if (project / name).read_bytes() != inputs["target/" + name]:
                raise ValueError("source changed during build")
        # No executable is run before metadata and size checks. Read only the
        # newly emitted ELF from this private build; do not accept a user binary.
        executable = out / "nano-roman"
        if executable.is_symlink() or not executable.is_file() or executable.stat().st_size > 1024 * 1024:
            raise ValueError("unexpected generated executable")
        header, _ = checked_command(["/usr/bin/readelf", "-h", str(executable)], cwd=root, timeout=5)
        segments, _ = checked_command(["/usr/bin/readelf", "-l", str(executable)], cwd=root, timeout=5)
        dynamic, _ = checked_command(["/usr/bin/readelf", "-d", str(executable)], cwd=root, timeout=5)
        if b"ELF64" not in header or b"X86-64" not in header.upper():
            raise ValueError("unexpected generated ELF architecture")
        if b"Requesting program interpreter: /lib64/ld-linux-x86-64.so.2" not in segments:
            raise ValueError("unexpected generated ELF interpreter")
        if re.findall(rb"Shared library: \[([^\]]+)\]", dynamic) != [b"libc.so.6"] or any(
            x in dynamic for x in (b"RPATH", b"RUNPATH")
        ):
            raise ValueError("unexpected generated ELF dependencies")
        return executable.read_bytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path, help="exact local Blood 0.0.28 release archive")
    parser.add_argument("--clang-debs", required=True, type=Path, help="directory with the three reviewed Debian packages")
    parser.add_argument("--scratch-parent", required=True, type=Path, help="dedicated existing directory outside checkout/TMPDIR")
    args = parser.parse_args()
    replay = runpy.run_path(str(ROOT / "replay.py"), run_name="reviewed_replay")
    inputs = replay["snapshot"](False)
    generated = build(args.archive, args.clang_debs, args.scratch_parent, inputs)
    return replay["observe"](inputs, generated, include_frozen_binary=False)


if __name__ == "__main__":
    sys.exit(main())
