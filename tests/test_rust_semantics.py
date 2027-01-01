"""Independent Rust frontend protocol and process-environment contract tests."""

import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from blood_anything.evidence import Observation
from blood_anything.python_source import IntProgram, UnsupportedSource
from blood_anything.rust_source import (
    FrontendUnavailable,
    decode_rust_response,
    rust_environment,
    verify_rustc_version,
)


PROFILE = "rust/closed-i32-print/v1"
PARSER = "syn/2.0.98"


def response(**changes: object) -> bytes:
    record = {
        "schema_version": 1,
        "profile": PROFILE,
        "parser_version": PARSER,
        "value": 42,
        "expression": "(6 * (9 - 2))",
    }
    record.update(changes)
    return json.dumps(record, separators=(",", ":")).encode("ascii") + b"\n"


class RustProtocolSemanticsTests(unittest.TestCase):
    def test_exact_admitted_record_and_signed_i32_extrema(self) -> None:
        for value, expression in (
            (42, "(6 * (9 - 2))"),
            (0, "0"),
            (2147483647, "2147483647"),
            (-2147483648, "((0 - 2147483647) - 1)"),
            (-4, "((1 - 2) - 3)"),
        ):
            with self.subTest(value=value, expression=expression):
                observed = Observation(response(value=value, expression=expression), b"", 0)
                self.assertEqual(decode_rust_response(observed), IntProgram(value, expression))
        independently_normalized = Observation(response(value=16, expression="8 * 2"), b"", 0)
        self.assertEqual(decode_rust_response(independently_normalized), IntProgram(16, "(8 * 2)"))

    def test_wrong_schema_profile_parser_pin_and_extra_fields_are_not_run(self) -> None:
        for changes in (
            {"schema_version": True}, {"schema_version": 1.0}, {"schema_version": 2},
            {"schema_version": "1"}, {"profile": "python/closed-i32-print/v1"},
            {"parser_version": "syn/2.0.99"}, {"parser_version": "2.0.98"},
            {"reason": "extra field"}, {"status": "admitted"}, {"profile": None},
        ):
            with self.subTest(changes=changes), self.assertRaises(FrontendUnavailable):
                decode_rust_response(Observation(response(**changes), b"", 0))
        record = json.loads(response())
        for field in tuple(record):
            missing = dict(record)
            del missing[field]
            with self.subTest(field=field), self.assertRaises(FrontendUnavailable):
                decode_rust_response(Observation(json.dumps(missing).encode() + b"\n", b"", 0))

    def test_independent_integer_validation_rejects_lies_and_illegal_intermediates(self) -> None:
        for value, expression in (
            (43, "(6 * (9 - 2))"),
            (True, "1"), (False, "0"), (42.0, "42"), ("42", "42"), (None, "0"),
            (2147483648, "2147483648"), (-2147483649, "(0 - 2147483649)"),
            (1, "(2147483648 - 2147483647)"),
            (0, "((2147483647 + 1) * 0)"),
            (0, "((0 - ((0 - 2147483647) - 1)) * 0)"),
            (-2147483648, "-2147483648"),
            (1, "1//1"), (1, "1**1"), (1, "1/1"), (1, "1_0"),
            (1, "1; print(0)"), (1, "1\nprint(0)"), (1, "1 # injection"),
            (1, "1); __import__('os')"), (1, "１"), (1, "\0"),
            (1, []), (1, None), (1, " " * 16385 + "1"),
            (1, "(1 + " * 64 + "1" + ")" * 64),
        ):
            with self.subTest(value=value, expression=str(expression)[:80]), self.assertRaises(FrontendUnavailable):
                decode_rust_response(Observation(response(value=value, expression=expression), b"", 0))

    def test_malformed_or_ambiguous_protocol_cannot_establish_admission(self) -> None:
        valid = response()
        for raw in (
            b"", b"\xff", b"null\n", b"[]\n", b"42\n", b"{\n", b"\xef\xbb\xbf" + valid,
            valid + valid, valid + b"extra\n", valid[:-1], valid + b"\n",
            valid.replace(b'"value":42', b'"value":\n42'), b"[" * 4096 + b"]" * 4096,
            valid.replace(b'"value":42', b'"value":42,"value":42'),
            valid.replace(b'"schema_version":1', b'"schema_version":2,"schema_version":1'),
            valid.replace(b'"profile":', b'"profile":"other","profile":'),
            valid.replace(b'"value":42', b'"value":NaN'),
            valid.replace(b'"value":42', b'"value":Infinity'),
            valid.replace(b'"value":42', b'"value":1e1000'),
        ):
            with self.subTest(raw=raw[:80]), self.assertRaises(FrontendUnavailable):
                decode_rust_response(Observation(raw, b"", 0))

    def test_unsupported_requires_exact_exit_and_clean_bounded_diagnostic(self) -> None:
        with self.assertRaisesRegex(UnsupportedSource, "only i32 literals"):
            decode_rust_response(Observation(b"", b"unsupported: only i32 literals\n", 2))
        for code, out, err, error in (
            (2, response(), b"unsupported: reason\n", None),
            (2, b"", b"unsupported: \n", None),
            (2, b"", b"unsupported: reason", None),
            (2, b"", b"unsupported: first\nsecond\n", None),
            (2, b"", b"unsupported: reason\0\n", None),
            (2, b"", b"unsupported: \xc3\xa9\n", None),
            (2, b"", b"unsupported: " + b"x" * 1000 + b"\n", None),
            (2, b"", b"unsupported: reason\n", "runner failed"),
            (1, b"", b"unsupported: reason\n", None),
            (3, b"", b"unsupported: reason\n", None),
            (-1, b"", b"unsupported: reason\n", None),
            (None, b"", b"unsupported: reason\n", None),
            (0, b"", b"unsupported: reason\n", None),
        ):
            with self.subTest(code=code, err=err[:70], error=error), self.assertRaises(FrontendUnavailable):
                decode_rust_response(Observation(out, err, code, error))

    def test_process_failure_cannot_be_overwritten_by_valid_admitted_record(self) -> None:
        for exit_code, stderr, error in (
            (1, b"", None), (2, b"", None), (3, b"", None), (-9, b"", None),
            (None, b"", None), (0, b"compiler warning\n", None),
            (0, b"", "timeout"), (0, b"", ""), (False, b"", None),
        ):
            with self.subTest(exit=exit_code, stderr=stderr, error=error), self.assertRaises(FrontendUnavailable):
                decode_rust_response(Observation(response(), stderr, exit_code, error))

    def test_compiler_identity_rejects_malformed_duplicate_and_missing_pin_fields(self) -> None:
        official = (
            b"rustc 1.85.1 (4eb161250 2025-03-15)\n"
            b"binary: rustc\n"
            b"commit-hash: 4eb161250e340c8f48f66e2b929ef4a5bed7c181\n"
            b"commit-date: 2025-03-15\n"
            b"host: x86_64-unknown-linux-gnu\n"
            b"release: 1.85.1\n"
            b"LLVM version: 19.1.7\n"
        )
        self.assertEqual(verify_rustc_version(Observation(official, b"", 0)), official.splitlines()[0].decode())
        for raw in (
            b"", b"\xff", official + b"release: 1.85.1\n", official + b"bad line\n",
            official.replace(b"release: 1.85.1\n", b""),
            official.replace(b"commit-hash: 4eb161250e340c8f48f66e2b929ef4a5bed7c181\n", b""),
            official.replace(b"4eb161250e340c8f48f66e2b929ef4a5bed7c181", b"4eb161250"),
            official.replace(b"rustc 1.85.1", b"rustc 1.85.10", 1),
        ):
            with self.subTest(raw=raw[:90]), self.assertRaises(FrontendUnavailable):
                verify_rustc_version(Observation(raw, b"", 0))
        for exit_code, stderr, error in ((1, b"", None), (None, b"", None), (-9, b"", None),
                                         (False, b"", None), (0, b"warning", None), (0, b"", "timeout")):
            with self.subTest(exit=exit_code, stderr=stderr, error=error), self.assertRaises(FrontendUnavailable):
                verify_rustc_version(Observation(official, stderr, exit_code, error))

    def test_compiler_loader_path_may_not_include_relative_or_empty_directories(self) -> None:
        absolute = str(Path.cwd() / "verified-rust-lib")
        separator = os.pathsep
        for path in ("relative", ".", absolute + separator + ".", separator + absolute, absolute + separator):
            with self.subTest(path=path), self.assertRaises(FrontendUnavailable):
                rust_environment(path, compiler=True)

    def test_rust_environment_removes_inherited_code_loading_and_credentials(self) -> None:
        inherited = {
            "RUSTFLAGS": "-L /untrusted", "RUSTDOCFLAGS": "--extern untrusted",
            "CARGO_ENCODED_RUSTFLAGS": "untrusted", "CARGO_HOME": "/private/cargo",
            "RUSTC_WRAPPER": "/untrusted/wrapper", "RUSTC_WORKSPACE_WRAPPER": "/untrusted/wrapper",
            "RUSTUP_HOME": "/untrusted/toolchain", "RUSTUP_TOOLCHAIN": "untrusted",
            "RUSTC_BOOTSTRAP": "1", "RUSTC_LOG": "debug", "RUSTC_LINKER": "/untrusted/ld",
            "RUST_BACKTRACE": "1", "LD_PRELOAD": "/untrusted/preload.so",
            "LD_LIBRARY_PATH": "/untrusted/lib", "DYLD_INSERT_LIBRARIES": "/untrusted/preload.dylib",
            "DYLD_LIBRARY_PATH": "/untrusted/lib", "CC": "/untrusted/cc", "CFLAGS": "-O0",
            "LDFLAGS": "-L/untrusted", "CPATH": "/untrusted/include", "LIBRARY_PATH": "/untrusted/lib",
            "PATH": "/untrusted/bin", "HOME": "/private/home", "SECRET": "private-value",
            "LC_ALL": "fi_FI.UTF-8", "PYTHONPATH": "/untrusted/python",
        }
        with patch.dict("os.environ", inherited):
            for compiler in (False, True):
                env = rust_environment(None, compiler=compiler)
                with self.subTest(compiler=compiler):
                    for key in inherited:
                        if key in env:
                            self.assertNotEqual(env[key], inherited[key], key)
                    self.assertNotIn("SECRET", env)
                    self.assertNotIn("LD_PRELOAD", env)
                    self.assertNotIn("LD_LIBRARY_PATH", env)
                    self.assertNotIn("RUSTC_WRAPPER", env)
                    self.assertEqual(env["LC_ALL"], "C")
            verified = str(Path.cwd() / "verified-rust-lib")
            compiler_env = rust_environment(verified, compiler=True)
            self.assertEqual(compiler_env.get("LD_LIBRARY_PATH"), verified)
            # A loader path for a non-compiler environment is a caller error:
            # reject it explicitly instead of silently ignoring it.
            for loader_path in (verified, "relative"):
                with self.subTest(loader_path=loader_path), self.assertRaises(FrontendUnavailable):
                    rust_environment(loader_path, compiler=False)
            # An empty loader path means "unset" in both modes.
            self.assertNotIn("LD_LIBRARY_PATH", rust_environment("", compiler=False))


if __name__ == "__main__":
    unittest.main()
