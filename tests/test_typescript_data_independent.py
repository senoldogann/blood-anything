"""Independent authored TypeScript function observations and native holdouts.

The mathematical gold and exact source bytes are frozen before production
frontend work. Node observes the original authored TypeScript (no transpiler or
production adapter). The native migrator receives only five seed rows per
fixture. All other inputs are exercised directly against the exported binary.
This is bounded function-result evidence, not whole-project or speed evidence.
"""

from concurrent.futures import ThreadPoolExecutor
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
FIXTURES = ROOT / "tests" / "fixtures" / "typescript-data"
EXAMPLE = ROOT / "examples" / "typescript-data"
PROFILE = "typescript/bounded-data-function/v1"
PARSER_PIN = "6.0.3"
NODE = shutil.which("node")
COMPILER = os.environ.get("BLOOD_ANYTHING_REAL_COMPILER")
BINARY = "migrant.exe" if os.name == "nt" else "migrant"
PARSER_INSTALLED = (ROOT / "node_modules" / "typescript" / "lib" / "typescript.js").is_file()
TS_AVAILABLE = bool(NODE and PARSER_INSTALLED)
GOLD_PIN = "95e3186c353679ed99dfc432f5a50e26f9765ef65c0a10bbeb8441fb2b34b6d6"
EXAMPLE_SEED_PIN = "6cb861713b3512def809c4b499e432ce1b69d57b0295c5f0ffbd7bd247cedf1e"
PINS = {
    "sum_squares.ts": ("615af5887a1cdbd9497918452e3ef501636936ba860626c36e561e075119e72c", 184, "sumSquares", {"maximum": 1000, "max_vector_length": 64}),
    "rolling.ts": ("1971f5f01b3c19d928106aa6b5f8c9667e7abb2b8a29c9640dc35f3ded666c3c", 184, "rolling", {"maximum": 7, "max_vector_length": 16}),
    "count.ts": ("ecef04a7594d4102e858aa203f521548ae653b49e3c1e0b789000e8941567c41", 184, "count", {"maximum": 9999, "max_vector_length": 64}),
    "scalar.ts": ("5826940dac626b7c82e70844f2402dc689de4eaaeb9d60ec7341a8dc823604d4", 55, "weighted", {"maximum": 9999, "argc": 2}),
}
MUTATIONS = {
    "sum_squares.ts": (b"return x * x;", b"return x + x;", ("1",)),
    "rolling.ts": (b"total * 2", b"total * 1", ("1", "2")),
    "count.ts": (b"total += 1", b"total += 0", ("1", "2")),
    "scalar.ts": (b"return x + 1;", b"return x + 2;", ("1", "2")),
}

# Trusted, independent Node wrapper around the exact authored module. This is
# not the production observer and cannot supply its observations. Every CLI
# invocation imports the original file in a fresh Node process. Runtime result
# validity is independently checked before constructing the expected wire.
ORACLE = b'''import * as fixture from "./fixture.ts";
const [name, mode, ...raw] = process.argv.slice(2);
const values = raw.map(Number);
const selected = fixture[name];
if (typeof selected !== "function" || (mode !== "scalar" && mode !== "vector")) {
    throw new Error("invalid independent test selector");
}
const result = mode === "vector" ? selected(values) : selected(...values);
if (typeof result !== "number" || !Number.isSafeInteger(result) || Object.is(result, -0) || result < 0 || result > 2147483647) {
    throw new Error("independent test observed invalid i32 return");
}
process.stdout.write(JSON.stringify({schema: "i32", value: result}) + "\\n");
'''


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def source_path(filename):
    return (EXAMPLE if filename == "sum_squares.ts" else FIXTURES) / filename


def load_gold():
    raw = (FIXTURES / "gold.json").read_bytes()
    if digest(raw) != GOLD_PIN:
        raise ValueError("frozen TypeScript function gold changed")
    return json.loads(raw)["fixtures"]


def frozen_source(fixture):
    raw = source_path(fixture["file"]).read_bytes()
    if digest(raw) != fixture["source_sha256"] or digest(raw) != PINS[fixture["file"]][0]:
        raise ValueError("frozen authored TypeScript changed")
    return raw


def wire(value):
    return json.dumps({"schema": "i32", "value": value}, separators=(",", ":"), ensure_ascii=True) + "\n"


def expected(row):
    return wire(row[1]).encode("ascii"), b"", 0


def manifest_case(index, row):
    return {"id": f"case-{index:03d}", "argv": row[0],
            "expected": {"stdout": wire(row[1]), "stderr": "", "exit_code": 0}}


def write_manifest(path, rows):
    raw = (json.dumps({"schema_version": 1, "cases": [manifest_case(i, row) for i, row in enumerate(rows)]},
                      indent=2, ensure_ascii=True) + "\n").encode("ascii")
    path.write_bytes(raw)
    return raw


def independent_formula(filename, values):
    if filename == "sum_squares.ts":
        return sum(x ** 2 for x in values)
    if filename == "rolling.ts":
        # Mathematically independent closed-form polynomial (not a re-run of
        # the TypeScript recurrence or project Fold evaluator).
        n = len(values)
        return sum(value * (1 << (n - 1 - index)) for index, value in enumerate(values))
    if filename == "count.ts":
        return len(values)
    if filename == "scalar.ts":
        a, b = values
        return a * b + b
    raise ValueError("no independent formula")


def runtime_env():
    env = {"PATH": "", "LC_ALL": "C"}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    return env


def observe(argv, cwd):
    result = subprocess.run(argv, cwd=cwd, input=b"", env=runtime_env(), capture_output=True,
                            check=False, timeout=5)
    return result.stdout, result.stderr, result.returncode


def migrate(source, output, cases, fixture, compiler):
    command = [sys.executable, "-B", "-m", "blood_anything", "migrate", str(source), "--out", str(output),
               "--profile", PROFILE, "--function", fixture["function"], "--max-arg-value", str(fixture["maximum"]),
               "--cases", str(cases), "--blood", str(compiler)]
    if "argc" in fixture:
        command.extend(("--arg-count", str(fixture["argc"])))
    else:
        command.extend(("--max-vector-length", str(fixture["max_vector_length"])))
    return subprocess.run(command, cwd=ROOT, capture_output=True, check=False, timeout=150)


def prepare_independent_node(directory, raw):
    directory.mkdir()
    (directory / "fixture.ts").write_bytes(raw)
    (directory / "package.json").write_bytes(b'{"type":"module"}\n')
    (directory / "observe.mjs").write_bytes(ORACLE)


def node_observe(fixture, row, directory):
    mode = "scalar" if "argc" in fixture else "vector"
    return observe([NODE, str(directory / "observe.mjs"), fixture["function"], mode, *row[0]], directory)


def run_concurrently(function, items):
    """Overlap independent fresh-process observations, preserving input order.

    Every item still gets exactly the same subprocess invocation as the
    serial loop (one fresh Node process per gold row); only wall-clock
    overlap changes. ``pool.map`` returns results in input order, so the
    assertions and subTest reporting below match the serial version.
    """
    workers = min(8, os.cpu_count() or 1, len(items))
    if workers <= 1:
        return [function(item) for item in items]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(function, items))


class IndependentTypeScriptDataTests(unittest.TestCase):
    def test_frozen_gold_and_independent_formula(self):
        fixtures = load_gold()
        self.assertEqual(len(fixtures), 4)
        self.assertEqual({f["file"] for f in fixtures}, set(PINS))
        self.assertEqual(sum(len(f["rows"]) for f in fixtures), 607)
        for fixture in fixtures:
            with self.subTest(fixture=fixture["file"]):
                pin, count, function, domain = PINS[fixture["file"]]
                self.assertEqual(fixture["function"], function)
                self.assertEqual(fixture["schema"], "i32")
                self.assertEqual({key: fixture[key] for key in domain}, domain)
                self.assertEqual(fixture["seed_count"], 5)
                self.assertEqual(len(fixture["rows"]), count)
                self.assertEqual(digest(frozen_source(fixture)), pin)
                self.assertEqual(len({tuple(row[0]) for row in fixture["rows"]}), count)
                for argv, result in fixture["rows"]:
                    if "argc" in fixture:
                        self.assertEqual(len(argv), fixture["argc"])
                    else:
                        self.assertLessEqual(len(argv), fixture["max_vector_length"])
                    self.assertTrue(all(arg.isascii() and 1 <= len(arg) <= 4 and arg.isdigit() for arg in argv))
                    values = tuple(map(int, argv))
                    self.assertTrue(all(0 <= n <= fixture["maximum"] for n in values))
                    self.assertIs(type(result), int)
                    self.assertTrue(0 <= result <= 2147483647)
                    self.assertEqual(result, independent_formula(fixture["file"], values))
                if "max_vector_length" in fixture:
                    self.assertIn([], [row[0] for row in fixture["rows"]])
                    self.assertIn([str(fixture["maximum"])] * fixture["max_vector_length"], [row[0] for row in fixture["rows"]])
        example = (EXAMPLE / "cases.json").read_bytes()
        self.assertEqual(digest(example), EXAMPLE_SEED_PIN)
        self.assertEqual(json.loads(example), {"schema_version": 1, "cases": [manifest_case(i, row) for i, row in enumerate(fixtures[0]["rows"][:5])]})

    @unittest.skipUnless(NODE, "Node runtime unavailable")
    def test_actual_node_gold_and_semantic_mutants(self):
        actual_node = observe([NODE, "--version"], ROOT)
        self.assertEqual(actual_node[1:], (b"", 0))
        self.assertRegex(actual_node[0].decode("ascii"), r"^v24\.\d+\.\d+\n$")
        self.assertGreaterEqual(int(actual_node[0].decode("ascii").strip().split(".")[1]), 12)
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for i, fixture in enumerate(load_gold()):
                raw = frozen_source(fixture)
                directory = root / str(i)
                prepare_independent_node(directory, raw)
                observed = run_concurrently(
                    lambda row: node_observe(fixture, row, directory), fixture["rows"])
                for row, actual in zip(fixture["rows"], observed, strict=True):
                    with self.subTest(program=fixture["file"], argv=row[0]):
                        self.assertEqual(actual, expected(row))
                # Mutants are deliberately authored pure arithmetic changes,
                # independent of admission; a real Node result must disagree.
                old, new, argv = MUTATIONS[fixture["file"]]
                self.assertEqual(raw.count(old), 1)
                witness = next(row for row in fixture["rows"] if tuple(row[0]) == argv)
                mutant = root / f"mutant-{i}"
                prepare_independent_node(mutant, raw.replace(old, new))
                observed = node_observe(fixture, witness, mutant)
                self.assertEqual(observed[1:], (b"", 0))
                self.assertNotEqual(observed[0], expected(witness)[0])
                self.assertEqual((directory / "fixture.ts").read_bytes(), raw)
                self.assertEqual(frozen_source(fixture), raw)

    @unittest.skipUnless(TS_AVAILABLE, "local pinned TypeScript parser and Node required")
    def test_unsupported_full_domain_bounds_remain_unsupported(self):
        by_name = {f["file"]: f for f in load_gold()}
        unsafe = (("sum_squares.ts", {"maximum": 9999}),
                  ("rolling.ts", {"max_vector_length": 64}))
        for filename, bounds in unsafe:
            # Gold carries a successful zero observation, but the complete
            # declared domain must be rejected before *any* observation.
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as work:
                before = frozen_source(by_name[filename])
                fixture = {**by_name[filename], **bounds}
                root = Path(work)
                source = root / "fixture.ts"
                source.write_bytes(before)
                manifest = root / "cases.json"
                write_manifest(manifest, [[[], 0]])
                output = root / "out"
                run = migrate(source, output, manifest, fixture, root / "missing-blood")
                self.assertEqual(run.returncode, 2, (run.stdout, run.stderr))
                receipt = json.loads((output / "receipt.json").read_bytes())
                self.assertEqual(receipt["status"], "unsupported")
                self.assertEqual(receipt["reason"], "integer arithmetic outside i32")
                self.assertIs(receipt["module_initialized"], False)
                self.assertFalse(receipt["source_executed"])
                self.assertFalse(receipt["target_compiled"])
                self.assertFalse(receipt["native_executed"])
                self.assertFalse((output / "main.blood").exists())
                self.assertFalse((output / BINARY).exists())
                self.assertEqual(source.read_bytes(), before)

    @unittest.skipUnless(TS_AVAILABLE and COMPILER, "real TypeScript function lane requires Node/parser/Blood")
    def test_native_precommitted_gold_and_unseen_inputs(self):
        fixture_list = load_gold()
        # The zero-vector domain is a separate proof/transport edge using the
        # existing count source. It is not counted as another unique gold row.
        count = next(f for f in fixture_list if f["file"] == "count.ts")
        zero_domain = {**count, "max_vector_length": 0, "rows": [[[], 0]], "seed_count": 1}
        for fixture in [*fixture_list, zero_domain]:
            with self.subTest(program=fixture["file"], length=fixture.get("max_vector_length")), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                raw = frozen_source(fixture)
                source = source_path(fixture["file"])
                rows = fixture["rows"]
                seeds = fixture["seed_count"]
                manifest = root / "cases.json"
                manifest_raw = write_manifest(manifest, rows[:seeds])
                output = root / "out"
                run = migrate(source, output, manifest, fixture, COMPILER)
                self.assertEqual(run.returncode, 0, (run.stdout, run.stderr))
                receipt = json.loads((output / "receipt.json").read_bytes())
                self.assertEqual(receipt["status"], "verified")
                self.assertEqual(receipt["profile"], PROFILE)
                self.assertEqual(receipt["observation"], "typescript-typed-function-result/v1")
                self.assertEqual(receipt["function"], fixture["function"])
                self.assertEqual(receipt["result_schema"], "i32")
                self.assertEqual(receipt["source_sha256"], digest(raw))
                self.assertEqual(receipt["source_executed_scope"], "exact-original-module-valid-domain")
                self.assertIs(receipt["module_initialized"], True)
                self.assertEqual(receipt["source_adapter_version"], PARSER_PIN)
                bounds = receipt["static_bounds"]
                self.assertEqual(bounds["arg_count"], fixture.get("argc"))
                self.assertEqual(bounds["max_vector_length"], fixture.get("max_vector_length"))
                self.assertEqual(bounds["max_arg_value"], fixture["maximum"])
                for name in ("max_work", "max_result_cells", "max_output_bytes"):
                    self.assertIs(type(bounds[name]), int)
                    self.assertGreater(bounds[name], 0)
                self.assertEqual(receipt["cases_manifest_sha256"], digest(manifest_raw))
                self.assertEqual(receipt["case_count"], seeds)
                self.assertTrue(receipt["source_executed"] and receipt["target_compiled"] and receipt["native_executed"])
                self.assertEqual(receipt["mismatches"], [])
                self.assertEqual([case["id"] for case in receipt["cases"]], [f"case-{i:03d}" for i in range(seeds)])
                self.assertTrue(all(c["status"] == "verified" and c["source_executed"] and c["native_executed"] for c in receipt["cases"]))
                self.assertFalse(receipt["runtime_isolation_verified"])
                self.assertRegex(receipt["source_runtime_version"], r"^v24\.\d+\.\d+$")
                self.assertEqual(receipt["target_source_sha256"], digest((output / "main.blood").read_bytes()))
                self.assertEqual(receipt["target_manifest_sha256"], digest((output / "package.blood").read_bytes()))
                binary = output / BINARY
                binary_raw = binary.read_bytes()
                self.assertEqual(receipt["binary_sha256"], digest(binary_raw))
                runtime = root / "native-only"
                runtime.mkdir()
                executable = Path(shutil.copy2(binary, runtime / BINARY))
                for row in rows:
                    with self.subTest(argv=row[0]):
                        self.assertEqual(observe([str(executable), *row[0]], runtime), expected(row))
                invalid = []
                if "max_vector_length" in fixture and fixture["max_vector_length"] == 0:
                    invalid = [["0"], ["-0"], ["0000"]]
                else:
                    prefix = ["0"] * (fixture["argc"] - 1) if "argc" in fixture else []
                    invalid = [prefix + [bad] for bad in ("", "00000", str(fixture["maximum"] + 1), "-0", "+1", "1.0", "1e0", " 1", "1 ", "١", "０", "\t1")]
                    if "argc" in fixture:
                        invalid.extend([[], ["0"], ["0"] * (fixture["argc"] + 1)])
                    else:
                        invalid.append(["0"] * (fixture["max_vector_length"] + 1))
                for args in invalid:
                    with self.subTest(invalid=args):
                        self.assertEqual(observe([str(executable), *args], runtime), (b"", b"outside declared integer transport\n", 126))
                self.assertEqual(sorted(runtime.iterdir()), [executable])
                self.assertEqual(digest(executable.read_bytes()), receipt["binary_sha256"])
                self.assertEqual(binary.read_bytes(), binary_raw)
                self.assertEqual(source.read_bytes(), raw)
                self.assertEqual(manifest.read_bytes(), manifest_raw)


if __name__ == "__main__":
    unittest.main()
