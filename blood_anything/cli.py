"""Migrate a reviewed single-file Python fixture; do not modify the source."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import tokenize

from .blood_emit import emit_blood
from .evidence import Observation, compare_observations
from .python_source import MAX_SOURCE_CHARS, UnsupportedSource, parse_python

PIN = "0.0.28"
MANIFEST = 'Package {\n    name: "migrant"\n    version: "0.1.0"\n    entry: "migrant.main"\n}\n'
BINARY = "migrant.exe" if os.name == "nt" else "migrant"
CODES = {"verified": 0, "failed": 1, "unsupported": 2, "not_run": 3}
MAX_RAW = MAX_SOURCE_CHARS * 4
CAPTURE_LIMIT = 65536


def _read_source(path: Path) -> tuple[bytes, str]:
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise UnsupportedSource("source must be a regular file")
        raw = stream.read(MAX_RAW + 1)
    if len(raw) > MAX_RAW:
        raise UnsupportedSource("source size exceeds supported limit")
    try:
        # CPython consults a coding cookie at execution. Do not validate text
        # under a different codec from the one used by the source process.
        encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        if encoding not in ("utf-8", "utf-8-sig"):
            raise UnsupportedSource("source must use UTF-8")
        text = raw.decode(encoding)
    except (UnicodeError, SyntaxError, LookupError) as error:
        raise UnsupportedSource("source must use UTF-8") from error
    return raw, text


def _run(argv: list[str], cwd: Path, stdin: bytes = b"", timeout: int = 15) -> Observation:
    # Tools are trusted; these output/timeout bounds are NOT a security sandbox.
    # Files prevent an unexpected compiler diagnostic from exhausting RAM.
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        try:
            proc = subprocess.Popen(
                argv, cwd=cwd, stdin=subprocess.PIPE, stdout=output, stderr=errors,
                start_new_session=(os.name == "posix"),
            )
        except OSError as error:
            return Observation(b"", b"", None, f"process start failed: {error.strerror}")
        try:
            proc.communicate(input=stdin, timeout=timeout)
        except subprocess.TimeoutExpired:
            if os.name == "posix":
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                proc.kill()
            proc.wait()
            return Observation(b"", b"", None, f"timeout after {timeout} seconds")
        output.seek(0)
        errors.seek(0)
        out, err = output.read(CAPTURE_LIMIT + 1), errors.read(CAPTURE_LIMIT + 1)
        if len(out) > CAPTURE_LIMIT or len(err) > CAPTURE_LIMIT:
            return Observation(b"", b"", None, "captured output exceeds limit")
        return Observation(out, err, proc.returncode)


def _diagnostic(obs: Observation) -> str:
    if obs.error:
        return obs.error
    raw = (obs.stderr or obs.stdout)[:800]
    # Keep compiler diagnostics usable in the local receipt, but strip controls.
    text = " ".join(raw.decode("utf-8", errors="replace").split())
    return f"exit {obs.exit_code}" + (f": {text}" if text else "")


def _compile_and_compare(
    raw: bytes, expected: int, emitted: bytes, outdir: Path, executable: str | None, receipt: dict,
) -> None:
    with tempfile.TemporaryDirectory(prefix="blood-anything-") as scratch:
        working = Path(scratch)
        source_dir, build_dir, target_dir = (working / part for part in ("source", "build", "target"))
        for directory in (source_dir, build_dir, target_dir):
            directory.mkdir()
        # Validate a stable byte snapshot first; run that same snapshot via stdin.
        # -I -S prevents site/project imports. No shell is involved.
        source = _run([sys.executable, "-I", "-S", "-B", "-"], source_dir, raw)
        receipt["source_executed"] = source.exit_code is not None
        if source.error or source.exit_code != 0:
            receipt.update(status="failed", reason="source execution failed: " + _diagnostic(source))
            return
        if not executable:
            receipt.update(status="not_run", reason=f"Blood {PIN} compiler unavailable; target not run")
            return
        version = _run([executable, "--version"], build_dir)
        version_text = version.stdout.decode("utf-8", errors="replace").strip()
        if version.error or version.exit_code != 0:
            receipt.update(status="not_run", reason="cannot identify Blood compiler: " + _diagnostic(version))
            return
        if not re.fullmatch(r"blood " + re.escape(PIN) + r"(?: \([^\r\n)]*\))?", version_text):
            receipt.update(status="not_run", reason=f"expected trusted Blood {PIN}, target not run")
            return
        receipt["compiler_version"] = version_text
        manifest = MANIFEST.encode("utf-8")
        (build_dir / "main.blood").write_bytes(emitted)
        (build_dir / "package.blood").write_bytes(manifest)
        binary = build_dir / BINARY
        built = _run([executable, "build", "migrant.main", "-o", str(binary), "--offline"], build_dir, timeout=120)
        if built.exit_code != 0 or built.error or not binary.is_file():
            receipt.update(status="failed", reason="native build failed: " + _diagnostic(built))
            return
        receipt["target_compiled"] = True
        # Never execute from the public output tree or use its mutable inputs.
        target = _run([str(binary)], target_dir)
        receipt["native_executed"] = target.exit_code is not None
        verdict = compare_observations(source, target, Observation(f"{expected}\n".encode(), b"", 0))
        receipt.update(status=verdict.status, reason=verdict.reason, mismatches=list(verdict.mismatches))
        if verdict.status != "verified":
            return
        for name, snapshot in (("main.blood", emitted), ("package.blood", manifest)):
            with (outdir / name).open("rb") as stream:
                if stream.read(len(snapshot) + 1) != snapshot:
                    receipt.update(status="failed", reason=f"exported {name} changed during verification")
                    return
        artifact = outdir / BINARY
        with binary.open("rb") as source_binary, artifact.open("xb") as exported:
            tested_hash = hashlib.file_digest(source_binary, "sha256").hexdigest()
            source_binary.seek(0)
            shutil.copyfileobj(source_binary, exported)
        with artifact.open("rb") as exported:
            if hashlib.file_digest(exported, "sha256").hexdigest() != tested_hash:
                receipt.update(status="failed", reason="exported binary differs from tested binary")
                return
        artifact.chmod(0o700)
        receipt["binary_sha256"] = tested_hash


def migrate(source: Path, output: Path, compiler: str | None) -> int:
    try:
        output.mkdir(mode=0o700, parents=False, exist_ok=False)
    except OSError as error:
        print(f"Output must be a new directory under an existing parent: {error.strerror}", file=sys.stderr)
        return 2
    receipt = {
        "schema_version": 1, "profile": "python/closed-i32-print/v1",
        "status": "not_run", "reason": "not started", "source_executed": False,
        "target_compiled": False, "native_executed": False, "runtime_isolation_verified": False,
        "case": "one invocation with no CLI arguments", "mismatches": [],
    }
    try:
        if source.suffix != ".py":
            raise UnsupportedSource("first profile accepts only .py source files")
        raw, text = _read_source(source)
        receipt["source_sha256"] = hashlib.sha256(raw).hexdigest()
        program = parse_python(text)
        emitted = emit_blood(program.expression).encode("utf-8")
        with (output / "main.blood").open("xb") as stream:
            stream.write(emitted)
        with (output / "package.blood").open("xb") as stream:
            stream.write(MANIFEST.encode("utf-8"))
        receipt["target_source_sha256"] = hashlib.sha256(emitted).hexdigest()
        located = shutil.which("blood") if compiler is None else str(Path(compiler).resolve())
        _compile_and_compare(raw, program.value, emitted, output.resolve(), located, receipt)
    except UnsupportedSource as error:
        receipt.update(status="unsupported", reason=str(error))
    except OSError as error:
        receipt.update(status="failed", reason=f"I/O error: {error.strerror}")
    data = json.dumps(receipt, sort_keys=True, indent=2) + "\n"
    try:
        with (output / "receipt.json").open("x", encoding="utf-8") as stream:
            stream.write(data)
    except OSError as error:
        print(f"Cannot write migration receipt: {error.strerror}", file=sys.stderr)
        return 1
    print(f'{receipt["status"]}: {receipt["reason"]} ({output / "receipt.json"})')
    return CODES[receipt["status"]]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, prog="blood-anything")
    sub = parser.add_subparsers(dest="command", required=True)
    migrate_cmd = sub.add_parser("migrate", help="migrate a reviewed source file")
    migrate_cmd.add_argument("source", type=Path)
    migrate_cmd.add_argument("--out", type=Path, required=True, help="new, nonexisting directory")
    migrate_cmd.add_argument("--blood", metavar="PATH", help=f"trusted Blood {PIN} executable; defaults to PATH")
    args = parser.parse_args(argv)
    return migrate(args.source, args.out, args.blood)
