"""Independent public Rust CLI contract based on frozen authored reference cases.

The 56 cases were settled separately and checked with trusted rustc 1.85.1.
No external project or unadmitted effectful macro is compiled by these tests.
"""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PROFILE = "rust/closed-i32-print/v1"
RUSTC = os.environ.get("BLOOD_ANYTHING_RUSTC")
FRONTEND = os.environ.get("BLOOD_ANYTHING_RUST_FRONTEND")
REAL_COMPILER = os.environ.get("BLOOD_ANYTHING_REAL_COMPILER")
RUSTLIB = os.environ.get("BLOOD_ANYTHING_RUST_LIBRARY_PATH")
RUSTC_COMMIT = "4eb161250e340c8f48f66e2b929ef4a5bed7c181"
RUST_PARSER_VERSION = "syn/2.0.98"
BINARY = "migrant.exe" if os.name == "nt" else "migrant"
RUST_TOOLS = bool(RUSTC and FRONTEND and Path(RUSTC).is_file() and Path(FRONTEND).is_file())
GOLD_SHA256 = "68ac8b53f840838e9366c92e861e2561377cceeec87ab994739979c72c8b7e84"
def gold_case(identifier, source, admission, reference, stdout=None):
    record = {"id": identifier, "source": source, "admission": admission, "reference": reference}
    if stdout is not None:
        record.update(stdout=stdout, stderr="", exit_code=0)
    return record


GOLD_CASES = [
    gold_case('operator-priority', 'fn main() { println!("{}", 2 + 3 * 4); }\n',
              'accepted', 'compile-and-run', '14\n'),
    gold_case('grouping', 'fn main() { println!("{}", (2 + 3) * 4); }\n',
              'accepted', 'compile-and-run', '20\n'),
    gold_case('negative-result', 'fn main() { println!("{}", (17 - 21) * 5 + 3); }\n',
              'accepted', 'compile-and-run', '-17\n'),
    gold_case('nested-negation', 'fn main() { println!("{}", -(-9)); }\n',
              'accepted', 'compile-and-run', '9\n'),
    gold_case('integer-negative-zero', 'fn main() { println!("{}", -0); }\n',
              'accepted', 'compile-and-run', '0\n'),
    gold_case('integer-zero-product', 'fn main() { println!("{}", 0 * -1); }\n',
              'accepted', 'compile-and-run', '0\n'),
    gold_case('signed-min-computed', 'fn main() { println!("{}", 0 - 2147483647 - 1); }\n',
              'accepted', 'compile-and-run', '-2147483648\n'),
    gold_case('signed-min-direct', 'fn main() { println!("{}", -2147483648); }\n',
              'accepted', 'compile-and-run', '-2147483648\n'),
    gold_case('signed-min-grouped', 'fn main() { println!("{}", -(2147483648)); }\n',
              'accepted', 'compile-and-run', '-2147483648\n'),
    gold_case('signed-min-grouped-suffix', 'fn main() { println!("{}", -((2147483648i32))); }\n',
              'accepted', 'compile-and-run', '-2147483648\n'),
    gold_case('signed-min-plus-one', 'fn main() { println!("{}", (-2147483648i32) + 1); }\n',
              'accepted', 'compile-and-run', '-2147483647\n'),
    gold_case('signed-min-times-zero', 'fn main() { println!("{}", -2147483648 * 0); }\n',
              'accepted', 'compile-and-run', '0\n'),
    gold_case('signed-max', 'fn main() { println!("{}", 2147483647); }\n',
              'accepted', 'compile-and-run', '2147483647\n'),
    gold_case('i32-suffix-inference', 'fn main() { println!("{}", 1i32 + 2 * -3i32); }\n',
              'accepted', 'compile-and-run', '-5\n'),
    gold_case('safe-multiplication-boundary', 'fn main() { println!("{}", 46340 * 46340); }\n',
              'accepted', 'compile-and-run', '2147395600\n'),
    gold_case('right-grouped-subtraction', 'fn main() { println!("{}", 20 - (4 - 2)); }\n',
              'accepted', 'compile-and-run', '18\n'),
    gold_case('unicode-comment', '// café\nfn main() {\n  println!("{}", 14 /* keep */ - 2 * 3);\n}\n',
              'unsupported', 'compile-and-run', '8\n'),
    gold_case('positive-min-magnitude', 'fn main() { println!("{}", 2147483648); }\n',
              'unsupported', 'compile-rejection-both-modes'),
    gold_case('positive-min-magnitude-suffix', 'fn main() { println!("{}", 2147483648i32); }\n',
              'unsupported', 'compile-rejection-both-modes'),
    gold_case('signed-min-grouped-expression', 'fn main() { println!("{}", -(2147483648 + 0)); }\n',
              'unsupported', 'compile-rejection-both-modes'),
    gold_case('double-negation-min', 'fn main() { println!("{}", -(-2147483648i32)); }\n',
              'unsupported', 'compile-rejection-both-modes'),
    gold_case('overflow-cancelled', 'fn main() { println!("{}", (2147483647 + 1) - 1); }\n',
              'unsupported', 'compile-rejection-both-modes'),
    gold_case('underflow-cancelled', 'fn main() { println!("{}", ((0 - 2147483647 - 1) - 1) + 1); }\n',
              'unsupported', 'compile-rejection-both-modes'),
    gold_case('min-negated-through-multiply', 'fn main() { println!("{}", -2147483648 * -1); }\n',
              'unsupported', 'compile-rejection-both-modes'),
    gold_case('overflow-product', 'fn main() { println!("{}", 46341 * 46341); }\n',
              'unsupported', 'compile-rejection-both-modes'),
    gold_case('unary-plus', 'fn main() { println!("{}", +1); }\n',
              'unsupported', 'compile-rejection-both-modes'),
    gold_case('i64-literal', 'fn main() { println!("{}", 1i64); }\n',
              'unsupported', 'compile-and-run', '1\n'),
    gold_case('u32-literal', 'fn main() { println!("{}", 1u32); }\n',
              'unsupported', 'compile-and-run', '1\n'),
    gold_case('numeric-separator', 'fn main() { println!("{}", 1_000i32); }\n',
              'unsupported', 'compile-and-run', '1000\n'),
    gold_case('suffix-with-underscore', 'fn main() { println!("{}", 1_i32); }\n',
              'unsupported', 'compile-and-run', '1\n'),
    gold_case('hex', 'fn main() { println!("{}", 0x10i32); }\n',
              'unsupported', 'compile-and-run', '16\n'),
    gold_case('octal', 'fn main() { println!("{}", 0o10); }\n',
              'unsupported', 'compile-and-run', '8\n'),
    gold_case('binary', 'fn main() { println!("{}", 0b101); }\n',
              'unsupported', 'compile-and-run', '5\n'),
    gold_case('float', 'fn main() { println!("{}", 1.0); }\n',
              'unsupported', 'compile-and-run', '1\n'),
    gold_case('float-suffix', 'fn main() { println!("{}", 1f32); }\n',
              'unsupported', 'compile-and-run', '1\n'),
    gold_case('division', 'fn main() { println!("{}", 6 / 3); }\n',
              'unsupported', 'compile-and-run', '2\n'),
    gold_case('modulo', 'fn main() { println!("{}", 9 % 4); }\n',
              'unsupported', 'compile-and-run', '1\n'),
    gold_case('cast', 'fn main() { println!("{}", 1 as i32); }\n',
              'unsupported', 'compile-and-run', '1\n'),
    gold_case('bit-not', 'fn main() { println!("{}", !0i32); }\n',
              'unsupported', 'compile-and-run', '-1\n'),
    gold_case('constant-path', 'fn main() { println!("{}", i32::MIN); }\n',
              'unsupported', 'compile-and-run', '-2147483648\n'),
    gold_case('wrapping-method', 'fn main() { println!("{}", 2147483647i32.wrapping_add(1)); }\n',
              'unsupported', 'compile-and-run', '-2147483648\n'),
    gold_case('bracket-delimiter', 'fn main(){println!["{}", 1];}\n',
              'unsupported', 'compile-and-run', '1\n'),
    gold_case('explicit-return', 'fn main()->(){println!("{}", 1);}\n',
              'unsupported', 'compile-and-run', '1\n'),
    gold_case('nonordinary-macro-path', 'fn main(){std::println!("{}", 1);}\n',
              'unsupported', 'compile-and-run', '1\n'),
    gold_case('extra-print', 'fn main(){println!("{}", 1);println!("{}", 2);}\n',
              'unsupported', 'compile-and-run', '1\n2\n'),
    gold_case('format-hex', 'fn main(){println!("{:x}", 17);}\n',
              'unsupported', 'compile-and-run', '11\n'),
    gold_case('no-semicolon', 'fn main(){println!("{}", 1)}\n',
              'unsupported', 'compile-and-run', '1\n'),
    gold_case('macro-shadow', 'macro_rules! println { ($($t:tt)*) => { std::println!("shadowed") } }\nfn main(){println!("{}", 1);}\n',
              'unsupported', 'compile-and-run', 'shadowed\n'),
    gold_case('include-macro', 'fn main() { println!("{}", include_str!("must-not-read.txt")); }\n',
              'unsupported', 'do-not-compile'),
    gold_case('env-macro', 'fn main() { println!("{}", env!("BLOOD_TEST_SECRET_SENTINEL")); }\n',
              'unsupported', 'do-not-compile'),
    gold_case('module-file', '#[path="never-read.rs"] mod hidden; fn main(){println!("{}", 1);}\n',
              'unsupported', 'do-not-compile'),
    gold_case('lint-override', '#![allow(arithmetic_overflow)]\nfn main(){println!("{}",2147483647 + 1);}\n',
              'unsupported', 'do-not-compile'),
    gold_case('decimal-leading-zero', 'fn main() { println!("{}", 0007); }\n',
              'unsupported', 'compile-and-run', '7\n'),
    gold_case('trailing-comma', 'fn main(){println!("{}", 1,);}\n',
              'accepted', 'compile-and-run', '1\n'),
    gold_case('raw-format', 'fn main(){println!(r"{}", 1);}\n',
              'unsupported', 'compile-and-run', '1\n'),
    gold_case('ascii-comment', '// an ordinary source comment\nfn main() {\n  println!("{}", 14 /* keep */ - 2 * 3);\n}\n',
              'accepted', 'compile-and-run', '8\n'),
]

ADMITTED = [row for row in GOLD_CASES if row["admission"] == "accepted"]
UNSUPPORTED = [row for row in GOLD_CASES if row["admission"] == "unsupported"]


def compiler_environment():
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}
    if RUSTLIB:
        env["LD_LIBRARY_PATH"] = RUSTLIB
    return env


class RustIndependentContract(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.serial = 0

    def invoke(self, contents, tag, compiler=None, rustc=RUSTC, frontend=FRONTEND, env=None):
        self.serial += 1
        source = self.work / (tag + ".rs")
        source.write_bytes(contents)
        output = self.work / ("result-" + str(self.serial))
        command = [sys.executable, "-m", "blood_anything", "migrate", str(source), "--profile", PROFILE,
                   "--out", str(output), "--blood", str(compiler or self.work / "missing-blood")]
        if rustc is not None:
            command.extend(["--rustc", str(rustc)])
        if frontend is not None:
            command.extend(["--rust-frontend", str(frontend)])
        process = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, timeout=180, check=False)
        self.assertEqual(source.read_bytes(), contents, "migration changed original source")
        return process, output

    def receipt(self, run, output, status, code):
        self.assertEqual(run.returncode, code, (run.stdout, run.stderr))
        path = output / "receipt.json"
        self.assertTrue(path.is_file(), (run.stdout, run.stderr))
        result = json.loads(path.read_bytes())
        self.assertEqual(result["status"], status, result)
        self.assertEqual(result["profile"], PROFILE, result)
        self.assertEqual(result["schema_version"], 1, result)
        self.assertFalse(result["runtime_isolation_verified"], result)
        return result

    def assert_no_execution(self, receipt, output):
        self.assertFalse(receipt["source_compiled"], receipt)
        self.assertFalse(receipt["source_executed"], receipt)
        self.assertFalse(receipt["target_compiled"], receipt)
        self.assertFalse(receipt["native_executed"], receipt)
        self.assertFalse((output / "main.blood").exists())
        self.assertFalse((output / BINARY).exists())

    def assert_source_receipt(self, receipt, contents):
        self.assertTrue(receipt["source_compiled"], receipt)
        self.assertTrue(receipt["source_executed"], receipt)
        self.assertEqual(receipt["source_sha256"], hashlib.sha256(contents).hexdigest())
        self.assertEqual(receipt["source_adapter_version"], RUST_PARSER_VERSION)
        self.assertEqual(receipt["source_compiler_commit"], RUSTC_COMMIT)
        self.assertTrue(receipt["source_compiler_version"].startswith("rustc 1.85.1"), receipt)
        self.assertRegex(receipt["source_binary_sha256"], r"^[0-9a-f]{64}$")

    def compile_reference(self, contents, directory, checked=True):
        directory.mkdir()
        source = directory / "source.rs"
        source.write_bytes(contents)
        binary = directory / ("original.exe" if os.name == "nt" else "original")
        checked_value = "yes" if checked else "no"
        optimization = "0" if checked else "3"
        command = [RUSTC, "--edition=2021", "-C", "overflow-checks=" + checked_value,
                   "-C", "opt-level=" + optimization, "-D", "arithmetic_overflow", "-D", "overflowing_literals",
                   "--crate-name", "fixture", str(source), "-o", str(binary)]
        built = subprocess.run(command, cwd=directory, env=compiler_environment(), input=b"",
                               capture_output=True, timeout=45, check=False)
        return built, binary

    def assert_runtime_gold(self, process, row):
        self.assertEqual((process.stdout, process.stderr, process.returncode),
                         (row["stdout"].encode(), row["stderr"].encode(), row["exit_code"]))

    def test_reference_gold_is_unchanged(self):
        encoded = "".join(json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
                          for row in GOLD_CASES).encode()
        self.assertEqual(hashlib.sha256(encoded).hexdigest(), GOLD_SHA256)
        self.assertEqual(len({row["id"] for row in GOLD_CASES}), 56)
        self.assertEqual((len(ADMITTED), len(UNSUPPORTED)), (18, 38))

    def test_missing_rust_tools_never_compile_or_emit_source(self):
        env = os.environ.copy()
        env.pop("BLOOD_ANYTHING_RUSTC", None)
        env.pop("BLOOD_ANYTHING_RUST_FRONTEND", None)
        env.pop("BLOOD_ANYTHING_RUST_LIBRARY_PATH", None)
        # Even if the operator has rustc on PATH, this profile requires explicit
        # toolchain configuration; it cannot search or silently install it.
        if RUSTC and FRONTEND:
            env["PATH"] = str(Path(RUSTC).parent) + os.pathsep + str(Path(FRONTEND).parent) + os.pathsep + env.get("PATH", "")
        run, output = self.invoke(b'fn main(){println!("{}", 1);}', "missing-tools", rustc=None, frontend=None, env=env)
        self.assert_no_execution(self.receipt(run, output, "not_run", 3), output)

    @unittest.skipUnless(RUST_TOOLS, "verified Rust compiler/frontend must be configured")
    def test_each_missing_rust_tool_is_not_run(self):
        for name, rustc, frontend in (("missing-parser", RUSTC, self.work / "no-parser"),
                                      ("missing-compiler", self.work / "no-rustc", FRONTEND)):
            with self.subTest(tool=name):
                run, output = self.invoke(b'fn main(){println!("{}", 1);}', name, rustc=rustc, frontend=frontend)
                self.assert_no_execution(self.receipt(run, output, "not_run", 3), output)

    @unittest.skipUnless(RUST_TOOLS, "verified Rust compiler/frontend must be configured")
    def test_actual_rustc_closed_gold_and_overflow_modes(self):
        for row in ADMITTED:
            with self.subTest(case=row["id"]):
                directory = self.work / (row["id"] + "-source-only")
                built, binary = self.compile_reference(row["source"].encode(), directory)
                self.assertEqual(built.returncode, 0, (built.stdout, built.stderr))
                observed = subprocess.run([str(binary)], cwd=directory, input=b"", env={"PATH": "", "LC_ALL": "C"},
                                          capture_output=True, timeout=5, check=False)
                self.assert_runtime_gold(observed, row)
        # The closed overflow fixtures must reject even with unchecked codegen:
        # Rust's ordinary overflow lints are denied and cannot be overridden by
        # source attributes inside the migration profile.
        for row in UNSUPPORTED:
            if row["reference"] != "compile-rejection-both-modes":
                continue
            for checked in (True, False):
                with self.subTest(case=row["id"], checked=checked):
                    directory = self.work / (row["id"] + ("-checked" if checked else "-unchecked"))
                    built, binary = self.compile_reference(row["source"].encode(), directory, checked=checked)
                    self.assertNotEqual(built.returncode, 0, (built.stdout, built.stderr))
                    self.assertFalse(binary.exists())
        # Distinguish dynamic debug/release behavior. This trusted synthetic
        # control is deliberately outside the admitted migration grammar.
        dynamic = b'fn main() { let x = std::hint::black_box(2147483647i32); println!("{}", x + 1); }\n'
        for checked in (True, False):
            directory = self.work / ("mode-checked" if checked else "mode-unchecked")
            built, binary = self.compile_reference(dynamic, directory, checked=checked)
            self.assertEqual(built.returncode, 0, (built.stdout, built.stderr))
            observed = subprocess.run([str(binary)], cwd=directory, input=b"", env={"PATH": "", "LC_ALL": "C"},
                                      capture_output=True, timeout=5, check=False)
            if checked:
                self.assertEqual(observed.returncode, 101, observed)
                self.assertEqual(observed.stdout, b"", observed)
                self.assertIn(b"attempt to add with overflow", observed.stderr)
            else:
                self.assertEqual((observed.stdout, observed.stderr, observed.returncode),
                                 (b"-2147483648\n", b"", 0))

    @unittest.skipUnless(RUST_TOOLS, "verified Rust compiler/frontend must be configured")
    def test_no_blood_never_certifies_an_emitted_candidate(self):
        contents = b'fn main(){println!("{}", -(2147483648i32));}\n'
        run, output = self.invoke(contents, "no-blood")
        receipt = self.receipt(run, output, "not_run", 3)
        self.assert_source_receipt(receipt, contents)
        self.assertFalse(receipt["target_compiled"], receipt)
        self.assertFalse(receipt["native_executed"], receipt)
        self.assertTrue((output / "main.blood").read_bytes())
        self.assertFalse((output / BINARY).exists())

    @unittest.skipUnless(RUST_TOOLS, "verified Rust compiler/frontend must be configured")
    def test_normalized_signed_minimum_depth_certificate(self):
        # The signed-minimum special case increases neutral-expression depth.
        # Boundary +29 is admitted; +30 exceeds the normalized depth budget
        # and must be unsupported, not a misleading tool-unavailable result.
        def source(additions):
            return ('fn main(){println!("{}", -2147483648' + ' + 0' * additions + '); }\n').encode()
        allowed = source(29)
        run, output = self.invoke(allowed, "normalized-min-depth-boundary")
        self.assert_source_receipt(self.receipt(run, output, "not_run", 3), allowed)
        self.assertTrue((output / "main.blood").is_file())
        run, output = self.invoke(source(30), "normalized-min-depth-overflow")
        self.assert_no_execution(self.receipt(run, output, "unsupported", 2), output)

    @unittest.skipUnless(RUST_TOOLS, "verified Rust compiler/frontend must be configured")
    def test_outside_frozen_grammar_is_rejected_without_rustc_compilation(self):
        for row in UNSUPPORTED:
            with self.subTest(case=row["id"]):
                run, output = self.invoke(row["source"].encode(), row["id"])
                self.assert_no_execution(self.receipt(run, output, "unsupported", 2), output)

    @unittest.skipUnless(RUST_TOOLS, "verified Rust compiler/frontend must be configured")
    def test_nested_side_effect_is_rejected_without_running_unknown_rust(self):
        marker = self.work / "must-not-be-created"
        # Rust string literal paths on the supported Linux worker use the
        # literal source spelling; no system secrets or external code involved.
        literal = json.dumps(str(marker))
        contents = (f'fn main() {{ println!("{{}}", {{ std::fs::write({literal}, "bad").unwrap(); 1 }}); }}\n').encode()
        run, output = self.invoke(contents, "nested-effect")
        self.assert_no_execution(self.receipt(run, output, "unsupported", 2), output)
        self.assertFalse(marker.exists(), "unadmitted Rust source was compiled/run before admission")

    @unittest.skipUnless(RUST_TOOLS, "verified Rust compiler/frontend must be configured")
    def test_filename_does_not_change_semantics_but_closed_expression_does(self):
        first = b'fn main(){println!("{}", 2 + 3 * 4);}\n'
        second = b'fn main(){println!("{}", (2 + 3) * 4);}\n'
        outputs = []
        for tag, contents in (("first", first), ("other", second), ("new filename", first)):
            run, output = self.invoke(contents, tag)
            self.assert_source_receipt(self.receipt(run, output, "not_run", 3), contents)
            outputs.append((output / "main.blood").read_bytes())
        self.assertNotEqual(outputs[0], outputs[1])
        self.assertEqual(outputs[0], outputs[2])

    @unittest.skipUnless(RUST_TOOLS and REAL_COMPILER, "real Rust native lane requires verified rustc/frontend/Blood")
    def test_native_independent_rust_observations(self):
        boundary = gold_case("normalized-min-depth-native", 'fn main(){println!("{}", -2147483648' +
                             ' + 0' * 29 + '); }\n', "accepted", "compile-and-run", "-2147483648\n")
        for row in [*ADMITTED, boundary]:
            with self.subTest(case=row["id"]):
                contents = row["source"].encode()
                run, output = self.invoke(contents, row["id"], REAL_COMPILER)
                receipt = self.receipt(run, output, "verified", 0)
                self.assert_source_receipt(receipt, contents)
                self.assertTrue(receipt["target_compiled"], receipt)
                self.assertTrue(receipt["native_executed"], receipt)
                self.assertEqual(receipt["mismatches"], [])
                binary = output / BINARY
                self.assertEqual(receipt["binary_sha256"], hashlib.sha256(binary.read_bytes()).hexdigest())
                execution = self.work / (row["id"] + "-native-only")
                execution.mkdir()
                executable = execution / BINARY
                shutil.copy2(binary, executable)
                observed = subprocess.run([str(executable)], cwd=execution, input=b"",
                                          env={"PATH": "", "LC_ALL": "C"}, capture_output=True, timeout=5, check=False)
                self.assert_runtime_gold(observed, row)
                self.assertEqual(list(execution.iterdir()), [executable])


if __name__ == "__main__":
    unittest.main()
