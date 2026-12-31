"""Migrate a reviewed single-file Python fixture; do not modify the source."""
import argparse
from functools import partial
from dataclasses import dataclass
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
import tokenize

from .blood_emit import emit_blood
from .cases import Case, MAX_EXPECTED_BYTES, read_case_manifest
from .evidence import Observation, Verdict, compare_observations, compare_source
from .python_source import MAX_SOURCE_CHARS, IntProgram, UnsupportedSource, parse_python
from .frontend import FrontendUnavailable
from .output_publication import OutputPublication
from .process_environment import blood_compiler_environment, runtime_environment
from .process_capture import run_captured
from .typescript_source import PARSER_PIN, decode_parser_response, node_environment
from .ts_function_observation import TsFunctionSource, observe_ts_function
from .rust_source import (FRONTEND_VERSION as RUST_FRONTEND_VERSION, PARSER_VERSION as RUST_PARSER_VERSION,
                          PROFILE as RUST_PROFILE, RUSTC_COMMIT, RustNativeSource, decode_rust_response,
                          rust_environment, verify_rustc_version)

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
BLOCK_PROFILE = "python/bounded-cli/v1"
DATA_PROFILE = "python/bounded-data-function/v1"
CLOSURE_PROFILE = "python/declared-function-closure/v1"
STATE_PROFILE = "python/owned-state-cli/v1"
SCHEMA_PROFILE = "python/argparse-state-cli/v1"
WHOLE_SCHEMA_PROFILE = "python/argparse-whole-cli/v1"
TS_DATA_PROFILE = "typescript/bounded-data-function/v1"
PYTHON_FUNCTION_PROFILES = (DATA_PROFILE, CLOSURE_PROFILE)
FUNCTION_PROFILES = (*PYTHON_FUNCTION_PROFILES, TS_DATA_PROFILE)
CASE_PROFILES = (ARGV_PROFILE, TEXT_PROFILE, BLOCK_PROFILE, STATE_PROFILE, SCHEMA_PROFILE, WHOLE_SCHEMA_PROFILE,
                 *FUNCTION_PROFILES)
DOMAIN_PROFILES = (BLOCK_PROFILE, STATE_PROFILE, SCHEMA_PROFILE, WHOLE_SCHEMA_PROFILE, *FUNCTION_PROFILES)
PROFILES = (CLOSED_PROFILE, ARGV_PROFILE, TYPESCRIPT_PROFILE, TEXT_PROFILE, RUST_PROFILE,
            BLOCK_PROFILE, STATE_PROFILE, SCHEMA_PROFILE, WHOLE_SCHEMA_PROFILE, *FUNCTION_PROFILES)


@dataclass(frozen=True, slots=True)
class InterpretedSource:
    argv: list[str]
    environment: dict[str, str]


def _read_source(path: Path, *, python_encoding: bool = True,
                 max_raw: int = MAX_RAW) -> tuple[bytes, str]:
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise UnsupportedSource("source must be a regular file")
        raw = stream.read(max_raw + 1)
    if len(raw) > max_raw:
        raise UnsupportedSource("source size exceeds supported limit")
    try:
        # CPython consults a coding cookie at execution. Do not validate text
        # under a different codec from the one used by the source process.
        if python_encoding:
            # CPython treats LF, CRLF and bare CR as physical line boundaries.
            # Only the cookie reader needs LF; never alter the source snapshot.
            lines = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
            encoding = tokenize.detect_encoding(io.BytesIO(lines).readline)[0]
        else:
            encoding = "utf-8-sig"
        if encoding not in ("utf-8", "utf-8-sig"):
            raise UnsupportedSource("source must use UTF-8")
        text = raw.decode(encoding)
    except (UnicodeError, SyntaxError, LookupError) as error:
        raise UnsupportedSource("source must use UTF-8") from error
    return raw, text


def _run(argv: list[str], cwd: Path, stdin: bytes = b"", timeout: int = 15,
         *, environment: dict[str, str] | None = None) -> Observation:
    return run_captured(argv, cwd, stdin, timeout, environment, CAPTURE_LIMIT)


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
    compiler_environment = blood_compiler_environment()
    version = _run([executable, "--version"], build_dir, environment=compiler_environment)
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
    built = _run([executable, "build", "migrant.main", "-o", str(binary), "--offline"], build_dir, timeout=120,
                 environment=compiler_environment)
    if built.exit_code != 0 or built.error or not binary.is_file():
        receipt.update(status="failed", reason="native build failed: " + _diagnostic(built))
        return None
    receipt["target_compiled"] = True
    return binary


def _hash_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _export_binary(binary: Path, tested_hash: str, emitted: bytes, outdir: Path, receipt: dict,
                   publication: OutputPublication, extra_exports: tuple[tuple[str, bytes], ...] = ()) -> None:
    for name, snapshot in (("main.blood", emitted), ("package.blood", MANIFEST.encode("utf-8")),
                           *extra_exports):
        with (outdir / name).open("rb") as stream:
            if stream.read(len(snapshot) + 1) != snapshot:
                receipt.update(status="failed", reason=f"exported {name} changed during verification")
                return
    if _hash_file(binary) != tested_hash:
        receipt.update(status="failed", reason="tested binary changed during verification")
        return
    if not publication.prepare_binary(binary, tested_hash):
        receipt.update(status="failed", reason="exported binary differs from tested binary")
        return
    receipt["binary_sha256"] = tested_hash


def _source_snapshot_matches(path: Path, raw: bytes) -> bool:
    try:
        with path.open("rb") as stream:
            return stream.read(len(raw) + 1) == raw
    except OSError:
        return False


def _observe_source(raw: bytes, directory: Path, plan: InterpretedSource | RustNativeSource,
                    receipt: dict) -> Observation | None:
    if isinstance(plan, InterpretedSource):
        # Validated snapshot, source-specific fixed interpreter flags.
        return _run(plan.argv, directory, raw, environment=plan.environment)
    snapshot = directory / "fixture.rs"
    snapshot.write_bytes(raw)
    if not _source_snapshot_matches(snapshot, raw):
        receipt.update(status="failed", reason="source snapshot changed before compilation")
        return None
    binary = directory / ("rust-native.exe" if os.name == "nt" else "rust-native")
    source_command = [plan.compiler, "--edition=2021", "-C", "overflow-checks=yes", "-C", "opt-level=0",
                      "-D", "arithmetic_overflow", "-D", "overflowing_literals", "--crate-name", "fixture",
                      str(snapshot), "-o", str(binary)]
    build = _run(source_command, directory, timeout=120, environment=plan.compiler_environment)
    if not _source_snapshot_matches(snapshot, raw):
        receipt.update(status="failed", reason="source snapshot changed during compilation")
        return None
    if build.error is not None or type(build.exit_code) is not int or build.exit_code < 0:
        receipt.update(status="not_run", reason="source compiler observation unavailable: " + _diagnostic(build))
        return None
    if build.exit_code != 0:
        receipt.update(status="failed", reason="source build failed: " + _diagnostic(build))
        return None
    if not binary.is_file():
        receipt.update(status="failed", reason="source build produced no native binary")
        return None
    receipt["source_compiled"] = True
    source_digest = _hash_file(binary)
    receipt["source_binary_sha256"] = source_digest
    run_dir = directory / "run"
    run_dir.mkdir()
    observed = _run([str(binary)], run_dir, environment=rust_environment(None, compiler=False))
    receipt["source_executed"] = observed.exit_code is not None
    if _hash_file(binary) != source_digest:
        receipt.update(status="failed", reason="source binary changed during observation")
        return None
    return observed


def _compile_and_compare(
    raw: bytes, expected: int, emitted: bytes, outdir: Path, executable: str | None, receipt: dict,
    source_plan: InterpretedSource | RustNativeSource, publication: OutputPublication,
) -> None:
    with tempfile.TemporaryDirectory(prefix="blood-anything-") as scratch:
        working = Path(scratch)
        source_dir, build_dir, target_dir = (working / part for part in ("source", "build", "target"))
        for directory in (source_dir, build_dir, target_dir):
            directory.mkdir()
        # Observe the exact admitted snapshot through the selected source method.
        # No shell or input-controlled build tool is involved.
        source = _observe_source(raw, source_dir, source_plan, receipt)
        if source is None:
            return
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
        target = _run([str(binary)], target_dir, environment=runtime_environment())
        receipt["native_executed"] = target.exit_code is not None
        verdict = compare_observations(source, target, expected_observation)
        receipt.update(status=verdict.status, reason=verdict.reason, mismatches=list(verdict.mismatches))
        if verdict.status == "verified":
            _export_binary(binary, tested_hash, emitted, outdir, receipt, publication)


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
    source_plan: InterpretedSource | TsFunctionSource, publication: OutputPublication,
    extra_exports: tuple[tuple[str, bytes], ...] = (),
) -> None:
    with tempfile.TemporaryDirectory(prefix="blood-anything-") as scratch:
        root = Path(scratch)
        sources = []
        records = []
        source_verdicts = []
        for index, case in enumerate(cases):
            directory = root / f"source-{index}"
            directory.mkdir()
            if isinstance(source_plan, TsFunctionSource):
                source = observe_ts_function(raw, directory, source_plan, case.argv, _run)
                if source is None:
                    receipt.update(status="failed", reason="exact source snapshot or observer changed during observation")
                    return
            else:
                source = _run([*source_plan.argv, *case.argv], directory, raw,
                              environment=source_plan.environment)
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
        if receipt["profile"] in (WHOLE_SCHEMA_PROFILE, TS_DATA_PROFILE):
            # All exact-original source cases reached their expected completed
            # observations, including original module initialization.
            receipt["module_initialized"] = True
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
            target = _run([str(binary), *case.argv], directory, environment=runtime_environment())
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
            _export_binary(binary, tested_hash, emitted, outdir, receipt, publication, extra_exports)


def _typescript_runtime(directory: Path, receipt: dict, *, strict: bool = False) -> tuple[str, dict[str, str]]:
    located = shutil.which("node")
    if not located:
        raise FrontendUnavailable("trusted local Node runtime unavailable")
    node = str(Path(located).resolve())
    environment = node_environment()
    version = _run([node, "--version"], directory, environment=environment)
    if strict and (version.error is not None or type(version.exit_code) is not int or
                   type(version.stdout) is not bytes or type(version.stderr) is not bytes or
                   not re.fullmatch(rb"v[0-9]{1,3}\.[0-9]{1,4}\.[0-9]{1,4}\n", version.stdout)):
        raise FrontendUnavailable("cannot identify trusted Node runtime")
    version_text = version.stdout.decode("ascii", errors="replace").strip()
    if version.error or version.exit_code != 0 or version.stderr or not re.fullmatch(r"v[0-9]{1,3}\.[0-9]{1,4}\.[0-9]{1,4}", version_text):
        raise FrontendUnavailable("cannot identify trusted Node runtime")
    receipt["source_runtime_version"] = version_text
    major, minor, _patch = (int(part) for part in version_text[1:].split("."))
    if major != 24 or minor < 12:
        raise FrontendUnavailable("TypeScript profile requires trusted Node 24.12 or newer within major 24")
    return node, environment


def _typescript_data_program(raw: bytes, selector: str, domain, receipt: dict):
    from .typescript_data import decode_ts_data_response

    if not raw or len(raw) > MAX_SOURCE_CHARS or any(byte not in (9, 10) and not 32 <= byte <= 126 for byte in raw):
        raise UnsupportedSource("bounded TypeScript function profile requires ASCII LF source bytes")
    if (type(selector) is not str or selector == "then" or
            not re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", selector, re.ASCII)):
        raise UnsupportedSource("invalid bounded TypeScript function selector")
    with tempfile.TemporaryDirectory(prefix="blood-typescript-data-parser-") as temporary:
        directory = Path(temporary)
        node, environment = _typescript_runtime(directory, receipt, strict=True)
        script = Path(__file__).with_name("typescript_data_frontend.mjs").resolve()
        result = _run([node, str(script)], directory, raw, environment=environment)
        program = decode_ts_data_response(result, raw, selector, domain)
    receipt["source_adapter_version"] = PARSER_PIN
    return program, node, environment


def _typescript_program(raw: bytes, text: str, receipt: dict) -> tuple[IntProgram, list[str], dict[str, str]]:
    if len(text) > MAX_SOURCE_CHARS:
        raise UnsupportedSource("source size exceeds supported limit")
    with tempfile.TemporaryDirectory(prefix="blood-typescript-parser-") as temporary:
        directory = Path(temporary)
        node, environment = _typescript_runtime(directory, receipt)
        script = Path(__file__).with_name("typescript_frontend.mjs").resolve()
        result = _run([node, str(script)], directory, raw, environment=environment)
        program = decode_parser_response(result)
    receipt["source_adapter_version"] = PARSER_PIN
    # The admitted TypeScript is deliberately a JavaScript-compatible subset.
    # Run the same bytes in Node's built-in TypeScript stdin mode, rather
    # than a TypeScript compiler's emitted replacement.
    return program, [node, "--input-type=commonjs-typescript", "-"], environment


def _rust_program(raw: bytes, rustc: str | None, frontend: str | None, receipt: dict) -> tuple[IntProgram, RustNativeSource]:
    if len(raw) > MAX_SOURCE_CHARS or not raw.isascii():
        raise UnsupportedSource("Rust profile requires a bounded ASCII source snapshot")
    rustc = rustc or os.environ.get("BLOOD_ANYTHING_RUSTC")
    frontend = frontend or os.environ.get("BLOOD_ANYTHING_RUST_FRONTEND")
    if not rustc or not frontend:
        raise FrontendUnavailable("Rust profile requires an explicitly configured trusted rustc and Rust frontend")
    compiler = str(Path(rustc).expanduser().resolve())
    parser = str(Path(frontend).expanduser().resolve())
    compiler_env = rust_environment(os.environ.get("BLOOD_ANYTHING_RUST_LIBRARY_PATH"), compiler=True)
    parser_env = rust_environment(None, compiler=False)
    with tempfile.TemporaryDirectory(prefix="blood-rust-parser-") as temporary:
        directory = Path(temporary)
        version = _run([parser, "--version"], directory, environment=parser_env)
        if (version.error is not None or type(version.exit_code) is not int or version.exit_code != 0 or version.stderr
                or version.stdout != (RUST_FRONTEND_VERSION + "\n").encode("ascii")):
            raise FrontendUnavailable("cannot identify trusted pinned Rust frontend")
        rustc_version = _run([compiler, "--version", "--verbose"], directory, environment=compiler_env)
        receipt["source_compiler_version"] = verify_rustc_version(rustc_version)
        receipt["source_compiler_commit"] = RUSTC_COMMIT
        result = _run([parser], directory, raw, environment=parser_env)
        program = decode_rust_response(result)
    receipt["source_adapter_version"] = RUST_PARSER_VERSION
    return program, RustNativeSource(compiler, compiler_env)


def migrate(source: Path, output: Path, compiler: str | None, *,
            profile: str = CLOSED_PROFILE, cases_path: Path | None = None,
            rustc: str | None = None, rust_frontend: str | None = None,
            arg_count: int | None = None, max_arg_value: int | None = None,
            function: str | None = None, max_vector_length: int | None = None) -> int:
    try:
        output.mkdir(mode=0o700, parents=False, exist_ok=False)
    except OSError as error:
        print(f"Output must be a new directory under an existing parent: {error.strerror}", file=sys.stderr)
        return 2
    with OutputPublication(output.resolve(), BINARY) as publication:
        return _migrate_owned_output(source, output, compiler, publication, profile=profile, cases_path=cases_path,
                                     rustc=rustc, rust_frontend=rust_frontend, arg_count=arg_count,
                                     max_arg_value=max_arg_value, function=function,
                                     max_vector_length=max_vector_length)


def _migrate_owned_output(source: Path, output: Path, compiler: str | None, publication: OutputPublication, *,
                          profile: str, cases_path: Path | None, rustc: str | None, rust_frontend: str | None,
                          arg_count: int | None, max_arg_value: int | None, function: str | None,
                          max_vector_length: int | None = None) -> int:
    receipt = {
        "schema_version": 2 if profile in CASE_PROFILES else 1, "profile": profile,
        "status": "not_run", "reason": "not started", "source_executed": False,
        "target_compiled": False, "native_executed": False, "runtime_isolation_verified": False,
        "case": "one invocation with no CLI arguments", "mismatches": [],
    }
    if profile == RUST_PROFILE:
        receipt["source_compiled"] = False
    if profile == CLOSURE_PROFILE:
        # Only the selected declaration snapshot may later be executed.
        receipt["module_initialized"] = False
        receipt["observation"] = "declared-function-closure-result/v1"
    if profile == WHOLE_SCHEMA_PROFILE:
        receipt["module_initialized"] = False
        receipt["observation"] = "argparse-whole-cli-process/v1"
    if profile == TS_DATA_PROFILE:
        receipt["module_initialized"] = False
        receipt["observation"] = "typescript-typed-function-result/v1"
    if profile in CASE_PROFILES:
        del receipt["case"]
        receipt["cases"] = []
    try:
        if profile not in PROFILES:
            raise UnsupportedSource("unsupported migration profile")
        if profile not in DOMAIN_PROFILES and (arg_count is not None or max_arg_value is not None):
            raise UnsupportedSource("explicit argument domain options require a bounded-domain profile")
        if profile != TS_DATA_PROFILE and max_vector_length is not None:
            raise UnsupportedSource("vector length option requires bounded TypeScript function profile")
        if profile == TS_DATA_PROFILE:
            if ((arg_count is None) == (max_vector_length is None) or
                    type(max_arg_value) is not int or not 0 <= max_arg_value <= 9999 or
                    (arg_count is not None and (type(arg_count) is not int or not 0 <= arg_count <= 4)) or
                    (max_vector_length is not None and
                     (type(max_vector_length) is not int or not 0 <= max_vector_length <= 64))):
                raise UnsupportedSource("invalid explicit bounded TypeScript function argument domain")
        elif profile in DOMAIN_PROFILES and (arg_count is None or max_arg_value is None):
            raise UnsupportedSource("selected profile requires an explicit argument domain")
        if profile not in FUNCTION_PROFILES and function is not None:
            raise UnsupportedSource("function selector requires the bounded function profile")
        if profile in FUNCTION_PROFILES and function is None:
            raise UnsupportedSource("bounded function profile requires a function selector")
        if profile != RUST_PROFILE and (rustc is not None or rust_frontend is not None):
            raise UnsupportedSource("Rust compiler/frontend options require the Rust profile")
        if profile not in CASE_PROFILES and cases_path is not None:
            raise UnsupportedSource("closed-expression profiles do not accept a case manifest")
        if profile in CASE_PROFILES and cases_path is None:
            raise UnsupportedSource("selected argv profile requires a case manifest")
        expected_suffix = {TYPESCRIPT_PROFILE: ".ts", TS_DATA_PROFILE: ".ts", RUST_PROFILE: ".rs"}.get(profile, ".py")
        if source.suffix != expected_suffix:
            raise UnsupportedSource(f"selected profile accepts only {expected_suffix} source files")
        max_raw = MAX_RAW
        if profile == CLOSURE_PROFILE:
            from .python_closure import MAX_BYTES
            max_raw = MAX_BYTES
        elif profile == WHOLE_SCHEMA_PROFILE:
            from .python_whole_schema import MAX_BYTES
            max_raw = MAX_BYTES
        elif profile == TS_DATA_PROFILE:
            max_raw = MAX_SOURCE_CHARS
        raw, text = _read_source(source, python_encoding=profile not in (TYPESCRIPT_PROFILE, TS_DATA_PROFILE, RUST_PROFILE),
                                 max_raw=max_raw)
        receipt["source_sha256"] = hashlib.sha256(raw).hexdigest()
        observed_raw = raw
        extra_exports: tuple[tuple[str, bytes], ...] = ()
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
        elif profile == BLOCK_PROFILE:
            # tokenize.detect_encoding strips a UTF-8 BOM from the AST input;
            # admit the actual source snapshot, not only its decoded text.
            if not raw.isascii():
                raise UnsupportedSource("bounded block profile requires ASCII source bytes")
            from .blood_block_emit import emit_blood_block
            from .block_ir import Domain, MAX_OUTPUT_BYTES, check_program, validate_argv
            from .python_block import parse_python_block

            assert cases_path is not None and arg_count is not None and max_arg_value is not None
            block_program = parse_python_block(text, Domain(arg_count, max_arg_value))
            certificate = check_program(block_program)
            manifest_bytes, cases = read_case_manifest(
                cases_path, validate_argv=partial(validate_argv, block_program),
                max_expected_bytes=MAX_OUTPUT_BYTES,
            )
            receipt["cases_manifest_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()
            receipt["case_count"] = len(cases)
            receipt["static_bounds"] = {
                "arg_count": block_program.domain.arg_count,
                "max_arg_value": block_program.domain.max_arg_value,
                "max_steps": certificate.max_steps,
                "max_output_bytes": certificate.max_output_bytes,
            }
            emitted = emit_blood_block(block_program).encode("utf-8")
        elif profile == STATE_PROFILE:
            from .blood_state_emit import emit_blood_state
            from .data_ir import MAX_OUTPUT_BYTES, _admit_case_argv
            from .python_state import parse_python_state

            if not raw.isascii():
                raise UnsupportedSource("owned-state profile requires ASCII source bytes")
            if (type(arg_count) is not int or not 0 <= arg_count <= 4 or
                    type(max_arg_value) is not int or not 0 <= max_arg_value <= 9999):
                raise UnsupportedSource("invalid owned-state argument domain")
            assert cases_path is not None
            domains = ((0, max_arg_value),) * arg_count
            state_program = parse_python_state(text, domains)
            certificate, validate = _admit_case_argv(state_program, domains, state_cli=True)
            manifest_bytes, cases = read_case_manifest(
                cases_path, validate_argv=validate,
                max_expected_bytes=MAX_OUTPUT_BYTES,
            )
            receipt["observation"] = "owned-state-cli-process/v1"
            receipt["cases_manifest_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()
            receipt["case_count"] = len(cases)
            receipt["static_bounds"] = {
                "arg_count": arg_count, "max_arg_value": max_arg_value,
                "max_work": certificate.max_work, "max_result_cells": certificate.max_result_cells,
                "max_output_bytes": certificate.max_output_bytes,
            }
            emitted = emit_blood_state(state_program, domains).encode("utf-8")
        elif profile in (SCHEMA_PROFILE, WHOLE_SCHEMA_PROFILE):
            from .blood_schema_emit import emit_blood_schema
            from .cli_schema import parse_schema_args, schema_domains, schema_record
            from .data_ir import MAX_OUTPUT_BYTES, check_schema_cli
            from .python_schema_state import parse_python_schema_state

            if not raw.isascii():
                raise UnsupportedSource("argparse-state profile requires ASCII source bytes")
            if (type(arg_count) is not int or not 0 <= arg_count <= 4 or
                    type(max_arg_value) is not int or not 0 <= max_arg_value <= 9999):
                raise UnsupportedSource("invalid argparse positional argument domain")
            assert cases_path is not None
            domains = ((0, max_arg_value),) * arg_count
            if profile == WHOLE_SCHEMA_PROFILE:
                from .python_whole_schema import parse_whole_schema
                from .whole_schema_proof import verify_whole_schema

                whole = parse_whole_schema(raw, domains)
                inventory = whole.manifest()
                projection = whole.module.analysis_projection
                admitted = verify_whole_schema(raw, projection, inventory, domains)
                if admitted != (whole.program, whole.schema):
                    raise UnsupportedSource("independent whole-module proof disagrees with primary lowering")
                module_manifest = (json.dumps(inventory, indent=2, sort_keys=True) + "\n").encode("utf-8")
                extra_exports = (("module.json", module_manifest),)
                receipt["analysis_projection_sha256"] = hashlib.sha256(projection).hexdigest()
                receipt["module_inventory_sha256"] = hashlib.sha256(module_manifest).hexdigest()
                receipt["source_executed_scope"] = "exact-original-file-valid-domain"
                # Projection is proof evidence only, not executable source.
                schema_program, schema = whole.program, whole.schema
            else:
                schema_program, schema = parse_python_schema_state(text, domains)
            internal_domains = schema_domains(schema, domains)
            certificate = check_schema_cli(schema_program, internal_domains)
            manifest_bytes, cases = read_case_manifest(
                cases_path, validate_argv=partial(parse_schema_args, schema, domains),
                max_expected_bytes=MAX_OUTPUT_BYTES,
            )
            if profile == SCHEMA_PROFILE:
                receipt["observation"] = "argparse-state-cli-process/v1"
            receipt["cli_schema"] = schema_record(schema)
            receipt["cases_manifest_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()
            receipt["case_count"] = len(cases)
            receipt["static_bounds"] = {
                "arg_count": arg_count, "max_arg_value": max_arg_value,
                "flag_count": len(schema.flags), "max_tokens": schema.max_tokens,
                "max_work": certificate.max_work, "max_result_cells": certificate.max_result_cells,
                "max_output_bytes": certificate.max_output_bytes,
            }
            emitted = emit_blood_schema(schema_program, schema, domains).encode("utf-8")
        elif profile == TS_DATA_PROFILE:
            from .blood_ts_data_emit import emit_blood_ts_data
            from .data_ir import MAX_OUTPUT_BYTES
            from .typescript_data import TsDomain, _admit_ts_case_argv

            assert cases_path is not None and function is not None
            domain = TsDomain(arg_count, max_arg_value, max_vector_length)
            ts_program, node, environment = _typescript_data_program(raw, function, domain, receipt)
            certificate, validate = _admit_ts_case_argv(ts_program, domain)
            manifest_bytes, cases = read_case_manifest(cases_path, validate_argv=validate,
                                                       max_expected_bytes=MAX_OUTPUT_BYTES)
            if any(case.expected.exit_code != 0 or case.expected.stderr for case in cases):
                raise UnsupportedSource("pure function cases must expect successful return and empty stderr")
            receipt["function"] = function
            receipt["result_schema"] = "i32"
            receipt["source_executed_scope"] = "exact-original-module-valid-domain"
            receipt["cases_manifest_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()
            receipt["case_count"] = len(cases)
            receipt["static_bounds"] = {
                "arg_count": arg_count, "max_vector_length": max_vector_length, "max_arg_value": max_arg_value,
                "max_work": certificate.max_work, "max_result_cells": certificate.max_result_cells,
                "max_output_bytes": certificate.max_output_bytes,
            }
            source_plan = TsFunctionSource(node, function, arg_count, max_arg_value, max_vector_length,
                                           certificate.max_output_bytes, environment)
            emitted = emit_blood_ts_data(ts_program, domain).encode("utf-8")
        elif profile in PYTHON_FUNCTION_PROFILES:
            from .blood_data_emit import emit_blood_data
            from .data_ir import MAX_OUTPUT_BYTES, _admit_case_argv, result_schema
            from .function_observation import observer_command
            from .python_data import parse_python_data

            if not raw.isascii():
                raise UnsupportedSource("bounded function profile requires ASCII source bytes")
            if (type(arg_count) is not int or not 0 <= arg_count <= 4 or
                    type(max_arg_value) is not int or not 0 <= max_arg_value <= 9999):
                raise UnsupportedSource("invalid bounded function argument domain")
            assert cases_path is not None and function is not None
            domains = ((0, max_arg_value),) * arg_count
            if profile == CLOSURE_PROFILE:
                from .closure_proof import verify_python_closure
                from .python_closure import extract_python_closure
                closure = extract_python_closure(raw, function, domains)
                observed_raw = closure.source
                inventory = closure.manifest()
                admitted = verify_python_closure(raw, observed_raw, inventory, domains, function=function)
                if admitted != closure.program:
                    raise UnsupportedSource("independent declaration closure proof disagrees with extractor")
                closure_manifest = (json.dumps(inventory, indent=2, sort_keys=True) + "\n").encode("utf-8")
                extra_exports = (("closure.py", observed_raw), ("closure.json", closure_manifest))
                receipt["declared_closure_sha256"] = hashlib.sha256(observed_raw).hexdigest()
                receipt["closure_manifest_sha256"] = hashlib.sha256(closure_manifest).hexdigest()
                receipt["source_executed_scope"] = "selected-declarations-only"
                data_program = closure.program
            else:
                data_program = parse_python_data(text, function, domains)
            certificate, validate = _admit_case_argv(data_program, domains, state_cli=False)
            schema = result_schema(data_program)
            manifest_bytes, cases = read_case_manifest(
                cases_path, validate_argv=validate,
                max_expected_bytes=MAX_OUTPUT_BYTES,
            )
            if any(case.expected.exit_code != 0 or case.expected.stderr for case in cases):
                raise UnsupportedSource("pure function cases must expect successful return and empty stderr")
            receipt["function"] = function
            receipt["result_schema"] = schema
            if profile == DATA_PROFILE:
                receipt["observation"] = "typed-function-result/v1"
            receipt["cases_manifest_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()
            receipt["case_count"] = len(cases)
            receipt["static_bounds"] = {
                "arg_count": arg_count, "max_arg_value": max_arg_value,
                "max_work": certificate.max_work, "max_result_cells": certificate.max_result_cells,
                "max_output_bytes": certificate.max_output_bytes,
            }
            source_plan = InterpretedSource(
                observer_command(function, schema, certificate.max_output_bytes), runtime_environment(),
            )
            emitted = emit_blood_data(data_program, domains).encode("utf-8")
        elif profile == TYPESCRIPT_PROFILE:
            program, source_command, source_environment = _typescript_program(raw, text, receipt)
            source_plan = InterpretedSource(source_command, source_environment)
            emitted = emit_blood(program.expression).encode("utf-8")
        elif profile == RUST_PROFILE:
            program, source_plan = _rust_program(raw, rustc, rust_frontend, receipt)
            emitted = emit_blood(program.expression).encode("utf-8")
        else:
            program = parse_python(text)
            source_plan = InterpretedSource([sys.executable, "-I", "-S", "-B", "-"], runtime_environment())
            emitted = emit_blood(program.expression).encode("utf-8")
        for name, snapshot in extra_exports:
            with (output / name).open("xb") as stream:
                stream.write(snapshot)
        with (output / "main.blood").open("xb") as stream:
            stream.write(emitted)
        with (output / "package.blood").open("xb") as stream:
            stream.write(MANIFEST.encode("utf-8"))
        receipt["target_source_sha256"] = hashlib.sha256(emitted).hexdigest()
        if profile in (*CASE_PROFILES, TYPESCRIPT_PROFILE, RUST_PROFILE):
            receipt["target_manifest_sha256"] = hashlib.sha256(MANIFEST.encode("utf-8")).hexdigest()
        located = shutil.which("blood") if compiler is None else str(Path(compiler).resolve())
        if profile in CASE_PROFILES:
            if profile not in FUNCTION_PROFILES:
                source_plan = InterpretedSource([sys.executable, "-I", "-S", "-B", "-"], runtime_environment())
            _compile_and_compare_cases(observed_raw, cases, emitted, output.resolve(), located, receipt,
                                       source_plan, publication, extra_exports)
        else:
            _compile_and_compare(raw, program.value, emitted, output.resolve(), located, receipt, source_plan, publication)
    except FrontendUnavailable as error:
        receipt.update(status="not_run", reason=str(error))
    except UnsupportedSource as error:
        receipt.update(status="unsupported", reason=str(error))
    except OSError as error:
        receipt.update(status="failed", reason=f"I/O error: {error.strerror}")
    try:
        publication.publish_receipt(receipt)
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
    migrate_cmd.add_argument("--profile", choices=PROFILES, default=CLOSED_PROFILE)
    migrate_cmd.add_argument("--function", help="selected pure function (function profiles only)")
    migrate_cmd.add_argument("--cases", type=Path, help="independent JSON case manifest (multi-case profiles only)")
    migrate_cmd.add_argument("--rustc", metavar="PATH", help="trusted pinned actual rustc executable (Rust profile only)")
    migrate_cmd.add_argument("--rust-frontend", metavar="PATH", help="trusted pinned Rust parser sidecar (Rust profile only)")
    migrate_cmd.add_argument("--arg-count", type=int, help="exact positional integer argument count, 0–4 (bounded-domain profiles only)")
    migrate_cmd.add_argument("--max-vector-length", type=int, help="maximum vector argument length, 0–64 (TypeScript function profile only)")
    migrate_cmd.add_argument("--max-arg-value", type=int, help="declared maximum decimal value, 0–9999 (bounded-domain profiles only)")
    args = parser.parse_args(argv)
    return migrate(args.source, args.out, args.blood, profile=args.profile, cases_path=args.cases,
                   rustc=args.rustc, rust_frontend=args.rust_frontend,
                   arg_count=args.arg_count, max_arg_value=args.max_arg_value, function=args.function,
                   max_vector_length=args.max_vector_length)
