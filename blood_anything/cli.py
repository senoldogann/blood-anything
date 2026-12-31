"""Migrate a reviewed single-file Python fixture; do not modify the source."""
import argparse
from functools import partial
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
from .cases import Case, MAX_EXPECTED_BYTES, read_case_manifest
from .evidence import Observation, Verdict, compare_observations, compare_source
from .python_source import MAX_SOURCE_CHARS, IntProgram, UnsupportedSource, parse_python
from .typescript_source import FrontendUnavailable, PARSER_PIN, decode_parser_response, node_environment

PIN = "0.0.28"
MANIFEST = 'Package {\n    name: "migrant"\n    version: "0.1.0"\n    entry: "migrant.main"\n}\n'
BINARY = "migrant.exe" if os.name == "nt" else "migrant"
CODES = {"verified": 0, "failed": 1, "unsupported": 2, "not_run": 3}
MAX_RAW = MAX_SOURCE_CHARS * 4
CAPTURE_LIMIT = 65536
CLOSED_PROFILE = "python/closed-i32-print/v1"
ARGV_PROFILE = "python/argv-small-int/v1"
TYPESCRIPT_PROFILE = "typescript/closed-i32-log/v1"
TEXT_PROFILE = "python/ordered-ascii-table-cli/v1"
CASE_PROFILES = (ARGV_PROFILE, TEXT_PROFILE)


def _read_source(path: Path, *, python_encoding: bool = True) -> tuple[bytes, str]:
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
        encoding = tokenize.detect_encoding(io.BytesIO(raw).readline)[0] if python_encoding else "utf-8-sig"
        if encoding not in ("utf-8", "utf-8-sig"):
            raise UnsupportedSource("source must use UTF-8")
        text = raw.decode(encoding)
    except (UnicodeError, SyntaxError, LookupError) as error:
        raise UnsupportedSource("source must use UTF-8") from error
    return raw, text


def _run(argv: list[str], cwd: Path, stdin: bytes = b"", timeout: int = 15,
         *, environment: dict[str, str] | None = None) -> Observation:
    # Tools are trusted; these output/timeout bounds are NOT a security sandbox.
    # Files prevent an unexpected compiler diagnostic from exhausting RAM.
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        try:
            proc = subprocess.Popen(
                argv, cwd=cwd, stdin=subprocess.PIPE, stdout=output, stderr=errors,
                start_new_session=(os.name == "posix"), env=environment,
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


def _build_target(emitted: bytes, build_dir: Path, executable: str | None, receipt: dict) -> Path | None:
    if not executable:
        receipt.update(status="not_run", reason=f"Blood {PIN} compiler unavailable; target not run")
        return None
    version = _run([executable, "--version"], build_dir)
    version_text = version.stdout.decode("utf-8", errors="replace").strip()
    if version.error or version.exit_code != 0:
        receipt.update(status="not_run", reason="cannot identify Blood compiler: " + _diagnostic(version))
        return None
    if not re.fullmatch(r"blood " + re.escape(PIN) + r"(?: \([^\r\n)]*\))?", version_text):
        receipt.update(status="not_run", reason=f"expected trusted Blood {PIN}, target not run")
        return None
    receipt["compiler_version"] = version_text
    (build_dir / "main.blood").write_bytes(emitted)
    (build_dir / "package.blood").write_bytes(MANIFEST.encode("utf-8"))
    binary = build_dir / BINARY
    built = _run([executable, "build", "migrant.main", "-o", str(binary), "--offline"], build_dir, timeout=120)
    if built.exit_code != 0 or built.error or not binary.is_file():
        receipt.update(status="failed", reason="native build failed: " + _diagnostic(built))
        return None
    receipt["target_compiled"] = True
    return binary


def _hash_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _export_binary(binary: Path, tested_hash: str, emitted: bytes, outdir: Path, receipt: dict) -> None:
    for name, snapshot in (("main.blood", emitted), ("package.blood", MANIFEST.encode("utf-8"))):
        with (outdir / name).open("rb") as stream:
            if stream.read(len(snapshot) + 1) != snapshot:
                receipt.update(status="failed", reason=f"exported {name} changed during verification")
                return
    if _hash_file(binary) != tested_hash:
        receipt.update(status="failed", reason="tested binary changed during verification")
        return
    artifact = outdir / BINARY
    with binary.open("rb") as source_binary, artifact.open("xb") as exported:
        shutil.copyfileobj(source_binary, exported)
    if _hash_file(artifact) != tested_hash:
        receipt.update(status="failed", reason="exported binary differs from tested binary")
        return
    artifact.chmod(0o700)
    receipt["binary_sha256"] = tested_hash


def _compile_and_compare(
    raw: bytes, expected: int, emitted: bytes, outdir: Path, executable: str | None, receipt: dict,
    source_command: list[str], source_environment: dict[str, str] | None,
) -> None:
    with tempfile.TemporaryDirectory(prefix="blood-anything-") as scratch:
        working = Path(scratch)
        source_dir, build_dir, target_dir = (working / part for part in ("source", "build", "target"))
        for directory in (source_dir, build_dir, target_dir):
            directory.mkdir()
        # Validate a stable byte snapshot first; run that same snapshot via stdin.
        # Each frontend chooses its isolated interpreter flags. No shell is involved.
        source = _run(source_command, source_dir, raw, environment=source_environment)
        receipt["source_executed"] = source.exit_code is not None
        expected_observation = Observation(f"{expected}\n".encode(), b"", 0)
        source_verdict = compare_source(source, expected_observation)
        if source_verdict.status != "verified":
            receipt.update(status=source_verdict.status, reason=source_verdict.reason,
                           mismatches=list(source_verdict.mismatches))
            return
        binary = _build_target(emitted, build_dir, executable, receipt)
        if binary is None:
            return
        tested_hash = _hash_file(binary)
        # Never execute from the public output tree or use its mutable inputs.
        target = _run([str(binary)], target_dir)
        receipt["native_executed"] = target.exit_code is not None
        verdict = compare_observations(source, target, expected_observation)
        receipt.update(status=verdict.status, reason=verdict.reason, mismatches=list(verdict.mismatches))
        if verdict.status == "verified":
            _export_binary(binary, tested_hash, emitted, outdir, receipt)


def _source_record(case: Case, source: Observation, verdict: Verdict) -> dict:
    # Source evidence alone is never a completed migration case.
    return {"id": case.id, "status": "not_run" if verdict.status == "verified" else verdict.status,
            "reason": "source matched expected; target not run" if verdict.status == "verified" else verdict.reason,
            "mismatches": list(verdict.mismatches), "source_executed": source.exit_code is not None,
            "native_executed": False}


def _collect_mismatches(records: list[dict]) -> list[str]:
    return [f'{record["id"]}.{field}' for record in records for field in record["mismatches"]]


def _compile_and_compare_cases(
    raw: bytes, cases: tuple[Case, ...], emitted: bytes, outdir: Path, executable: str | None, receipt: dict,
) -> None:
    with tempfile.TemporaryDirectory(prefix="blood-anything-") as scratch:
        root = Path(scratch)
        sources = []
        records = []
        source_verdicts = []
        for index, case in enumerate(cases):
            directory = root / f"source-{index}"
            directory.mkdir()
            source = _run([sys.executable, "-I", "-S", "-B", "-", *case.argv], directory, raw)
            sources.append(source)
            verdict = compare_source(source, case.expected)
            source_verdicts.append(verdict)
            records.append(_source_record(case, source, verdict))
        receipt["cases"] = records
        receipt["source_executed"] = all(record["source_executed"] for record in records)
        receipt["mismatches"] = _collect_mismatches(records)
        if any(verdict.status == "failed" for verdict in source_verdicts):
            receipt.update(status="failed", reason="at least one source case differs from expected")
            return
        if any(verdict.status != "verified" for verdict in source_verdicts):
            receipt.update(status="not_run", reason="at least one source observation unavailable")
            return
        build_dir = root / "build"
        build_dir.mkdir()
        binary = _build_target(emitted, build_dir, executable, receipt)
        if binary is None:
            for record in records:
                record["reason"] = receipt["reason"]
            return
        tested_hash = _hash_file(binary)
        for index, (case, source, record) in enumerate(zip(cases, sources, records, strict=True)):
            directory = root / f"target-{index}"
            directory.mkdir()
            target = _run([str(binary), *case.argv], directory)
            verdict = compare_observations(source, target, case.expected)
            record.update(status=verdict.status, reason=verdict.reason, mismatches=list(verdict.mismatches),
                          native_executed=target.exit_code is not None)
        receipt["native_executed"] = all(record["native_executed"] for record in records)
        receipt["mismatches"] = _collect_mismatches(records)
        if any(record["status"] == "failed" for record in records):
            receipt.update(status="failed", reason="at least one native case differs from expected")
        elif any(record["status"] != "verified" for record in records):
            receipt.update(status="not_run", reason="at least one native observation unavailable")
        else:
            receipt.update(status="verified", reason=f"both processes matched all {len(cases)} expected cases")
            _export_binary(binary, tested_hash, emitted, outdir, receipt)


def _typescript_program(raw: bytes, text: str, receipt: dict) -> tuple[IntProgram, list[str], dict[str, str]]:
    if len(text) > MAX_SOURCE_CHARS:
        raise UnsupportedSource("source size exceeds supported limit")
    located = shutil.which("node")
    if not located:
        raise FrontendUnavailable("trusted local Node runtime unavailable")
    node = str(Path(located).resolve())
    environment = node_environment()
    with tempfile.TemporaryDirectory(prefix="blood-typescript-parser-") as temporary:
        directory = Path(temporary)
        version = _run([node, "--version"], directory, environment=environment)
        version_text = version.stdout.decode("ascii", errors="replace").strip()
        if version.error or version.exit_code != 0 or version.stderr or not re.fullmatch(r"v[0-9]{1,3}\.[0-9]{1,4}\.[0-9]{1,4}", version_text):
            raise FrontendUnavailable("cannot identify trusted Node runtime")
        receipt["source_runtime_version"] = version_text
        major, minor, _patch = (int(part) for part in version_text[1:].split("."))
        if major != 24 or minor < 12:
            raise FrontendUnavailable("TypeScript profile requires trusted Node 24.12 or newer within major 24")
        script = Path(__file__).with_name("typescript_frontend.mjs").resolve()
        result = _run([node, str(script)], directory, raw, environment=environment)
        program = decode_parser_response(result)
    receipt["source_adapter_version"] = PARSER_PIN
    # The admitted TypeScript is deliberately a JavaScript-compatible subset.
    # Run the same bytes in Node's built-in TypeScript stdin mode, rather
    # than a TypeScript compiler's emitted replacement.
    return program, [node, "--input-type=commonjs-typescript", "-"], environment


def migrate(source: Path, output: Path, compiler: str | None, *,
            profile: str = CLOSED_PROFILE, cases_path: Path | None = None) -> int:
    try:
        output.mkdir(mode=0o700, parents=False, exist_ok=False)
    except OSError as error:
        print(f"Output must be a new directory under an existing parent: {error.strerror}", file=sys.stderr)
        return 2
    receipt = {
        "schema_version": 2 if profile in CASE_PROFILES else 1, "profile": profile,
        "status": "not_run", "reason": "not started", "source_executed": False,
        "target_compiled": False, "native_executed": False, "runtime_isolation_verified": False,
        "case": "one invocation with no CLI arguments", "mismatches": [],
    }
    if profile in CASE_PROFILES:
        del receipt["case"]
        receipt["cases"] = []
    try:
        if profile not in (CLOSED_PROFILE, ARGV_PROFILE, TYPESCRIPT_PROFILE, TEXT_PROFILE):
            raise UnsupportedSource("unsupported migration profile")
        if profile not in CASE_PROFILES and cases_path is not None:
            raise UnsupportedSource("closed-expression profiles do not accept a case manifest")
        if profile in CASE_PROFILES and cases_path is None:
            raise UnsupportedSource("selected argv profile requires a case manifest")
        expected_suffix = ".ts" if profile == TYPESCRIPT_PROFILE else ".py"
        if source.suffix != expected_suffix:
            raise UnsupportedSource(f"selected profile accepts only {expected_suffix} source files")
        raw, text = _read_source(source, python_encoding=profile != TYPESCRIPT_PROFILE)
        receipt["source_sha256"] = hashlib.sha256(raw).hexdigest()
        if profile == ARGV_PROFILE:
            from .blood_argv_emit import emit_blood_argv
            from .python_argv import parse_python_argv, validate_argv

            assert cases_path is not None
            manifest_bytes, cases = read_case_manifest(cases_path, validate_argv=validate_argv,
                                                       max_expected_bytes=MAX_EXPECTED_BYTES)
            receipt["cases_manifest_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()
            receipt["case_count"] = len(cases)
            program = parse_python_argv(text)
            emitted = emit_blood_argv(program).encode("utf-8")
        elif profile == TEXT_PROFILE:
            from .blood_text_emit import emit_blood_text
            from .python_text import (MAX_INPUT_INTEGER, MAX_JOINED_LENGTH, MAX_OUTPUT_LENGTH,
                                      parse_python_text, validate_text_argv)

            assert cases_path is not None
            text_program = parse_python_text(text)
            manifest_bytes, cases = read_case_manifest(
                cases_path, validate_argv=partial(validate_text_argv, text_program),
                max_expected_bytes=MAX_OUTPUT_LENGTH + 1,
            )
            receipt["cases_manifest_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()
            receipt["case_count"] = len(cases)
            receipt["static_bounds"] = {
                "max_joined_bytes": MAX_JOINED_LENGTH,
                "max_decimal_value": MAX_INPUT_INTEGER,
                "max_encoded_bytes": text_program.encode.max_output_length,
                "max_decoded_score": text_program.decode.max_score,
                "table_rows": len(text_program.table),
            }
            emitted = emit_blood_text(text_program).encode("utf-8")
        elif profile == TYPESCRIPT_PROFILE:
            program, source_command, source_environment = _typescript_program(raw, text, receipt)
            emitted = emit_blood(program.expression).encode("utf-8")
        else:
            program = parse_python(text)
            source_command = [sys.executable, "-I", "-S", "-B", "-"]
            source_environment = None
            emitted = emit_blood(program.expression).encode("utf-8")
        with (output / "main.blood").open("xb") as stream:
            stream.write(emitted)
        with (output / "package.blood").open("xb") as stream:
            stream.write(MANIFEST.encode("utf-8"))
        receipt["target_source_sha256"] = hashlib.sha256(emitted).hexdigest()
        if profile in (*CASE_PROFILES, TYPESCRIPT_PROFILE):
            receipt["target_manifest_sha256"] = hashlib.sha256(MANIFEST.encode("utf-8")).hexdigest()
        located = shutil.which("blood") if compiler is None else str(Path(compiler).resolve())
        if profile in CASE_PROFILES:
            _compile_and_compare_cases(raw, cases, emitted, output.resolve(), located, receipt)
        else:
            _compile_and_compare(raw, program.value, emitted, output.resolve(), located, receipt,
                                 source_command, source_environment)
    except FrontendUnavailable as error:
        receipt.update(status="not_run", reason=str(error))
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
    migrate_cmd.add_argument("--profile", choices=(CLOSED_PROFILE, ARGV_PROFILE, TYPESCRIPT_PROFILE, TEXT_PROFILE), default=CLOSED_PROFILE)
    migrate_cmd.add_argument("--cases", type=Path, help="independent JSON case manifest (argv profiles only)")
    args = parser.parse_args(argv)
    return migrate(args.source, args.out, args.blood, profile=args.profile, cases_path=args.cases)
