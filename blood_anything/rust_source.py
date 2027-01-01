"""Validate the finite Rust sidecar protocol and trusted compiler identity."""

from dataclasses import dataclass
import json
import os
from pathlib import Path

from .evidence import Observation
from .frontend import FrontendUnavailable, checked_normalized_program, unique_object_hook
from .process_environment import runtime_environment
from .python_source import IntProgram, UnsupportedSource

PROFILE = "rust/closed-i32-print/v1"
PARSER_VERSION = "syn/2.0.98"
FRONTEND_VERSION = "blood-anything-rust-frontend 0.1.0 (syn 2.0.98)"
RUSTC_RELEASE = "1.85.1"
RUSTC_COMMIT = "4eb161250e340c8f48f66e2b929ef4a5bed7c181"
RUSTC_VERSION = "rustc 1.85.1 (4eb161250 2025-03-15)"


@dataclass(frozen=True, slots=True)
class RustNativeSource:
    compiler: str
    compiler_environment: dict[str, str]


def rust_environment(loader_path: str | None, *, compiler: bool) -> dict[str, str]:
    """Do not inherit wrappers, injected flags, private homes or preloads."""
    if loader_path and not compiler:
        raise FrontendUnavailable("Rust loader path is only valid for the compiler environment")
    env = runtime_environment()
    if compiler:
        env["PATH"] = "/usr/bin:/bin"
    if compiler and loader_path:
        if any(not Path(directory).is_absolute() for directory in loader_path.split(os.pathsep)):
            raise FrontendUnavailable("Rust compiler library directories must be explicit absolute paths")
        env["LD_LIBRARY_PATH"] = loader_path
    return env


def verify_rustc_version(observation: Observation) -> str:
    if (observation.error is not None or type(observation.exit_code) is not int or observation.exit_code != 0
            or type(observation.stdout) is not bytes or type(observation.stderr) is not bytes or observation.stderr):
        raise FrontendUnavailable("cannot identify trusted rustc compiler")
    try:
        first, *lines = observation.stdout.decode("ascii").splitlines()
        values = {}
        for line in lines:
            key, value = line.split(": ", 1)
            if key in values:
                raise ValueError("duplicate version field")
            values[key] = value
    except (UnicodeError, ValueError) as error:
        raise FrontendUnavailable("invalid rustc version reply") from error
    accepted_replies = {RUSTC_VERSION, RUSTC_VERSION + " (built from a source tarball)"}
    if first not in accepted_replies or values.get("release") != RUSTC_RELEASE or values.get("commit-hash") != RUSTC_COMMIT:
        raise FrontendUnavailable(f"expected trusted rustc {RUSTC_RELEASE} with reviewed commit")
    return first


def decode_rust_response(observation: Observation) -> IntProgram:
    """Reject malformed/unavailable replies; independently recheck neutral IR."""
    if (observation.error is not None or type(observation.exit_code) is not int
            or type(observation.stdout) is not bytes or type(observation.stderr) is not bytes):
        raise FrontendUnavailable("Rust frontend observation unavailable")
    if observation.exit_code == 2 and not observation.stdout:
        diagnostic = observation.stderr
        prefix = b"unsupported: "
        if diagnostic.startswith(prefix) and diagnostic.endswith(b"\n") and diagnostic.count(b"\n") == 1:
            reason = diagnostic[len(prefix):-1]
            if 1 <= len(reason) <= 200 and all(32 <= byte <= 126 for byte in reason):
                raise UnsupportedSource(reason.decode("ascii"))
        raise FrontendUnavailable("Rust frontend returned an invalid rejection diagnostic")
    if observation.exit_code != 0 or observation.stderr:
        raise FrontendUnavailable("Rust frontend could not run cleanly; check the pinned local installation")
    raw = observation.stdout
    if not raw.endswith(b"\n") or raw.count(b"\n") != 1 or b"\r" in raw:
        raise FrontendUnavailable("Rust frontend must return exactly one JSON line")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object_hook("Rust frontend returned duplicate protocol fields"))
    except (UnicodeError, ValueError, RecursionError) as error:
        raise FrontendUnavailable("Rust frontend returned invalid JSON") from error
    fields = {"schema_version", "profile", "parser_version", "value", "expression"}
    if not isinstance(data, dict) or set(data) != fields:
        raise FrontendUnavailable("Rust frontend returned an invalid protocol object")
    if type(data["schema_version"]) is not int or data["schema_version"] != 1 or data["profile"] != PROFILE:
        raise FrontendUnavailable("Rust frontend returned the wrong protocol or profile")
    if data["parser_version"] != PARSER_VERSION:
        raise FrontendUnavailable(f"expected trusted Rust parser {PARSER_VERSION}")
    return checked_normalized_program(data["value"], data["expression"], "Rust frontend")
