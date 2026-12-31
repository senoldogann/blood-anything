"""Independent ordered-table CLI regression tests using an unrelated table.

These team-authored token values are deliberately not Roman numerals. Expected
bytes are hand-calculated outside the translator; additional examples are not
supplied to the migration manifest. No third-party code is run here.
"""

import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tokenize
import unittest

ROOT = Path(__file__).resolve().parents[1]
PROFILE = "python/ordered-ascii-table-cli/v1"
REAL_COMPILER = os.environ.get("BLOOD_ANYTHING_REAL_COMPILER")
BINARY = "migrant.exe" if os.name == "nt" else "migrant"
PROGRAM = b'''import sys
alphabet = "Q PQ P NP N MN M".split()
weights = [1500, 1000, 400, 90, 10, 7, 1]
pairs = list(zip(alphabet, weights))
def spell(amount):
    result = ""
    for glyph, weight in pairs:
        count, amount = divmod(int(amount), weight)
        result += glyph * count
    return result
def cost(text):
    text = text.upper()
    position = total = 0
    for glyph, weight in pairs:
        width = len(glyph)
        while text[position:position + width] == glyph:
            total += weight
            position += width
            if position >= len(text):
                break
        if position >= len(text):
            break
    return total
def run():
    token = " ".join(sys.argv[1:])
    if not token:
        return print("expected amount or token")
    print(spell(token) if token.isdigit() else cost(token))
if __name__ == "__main__":
    run()
'''


def case(identifier, args, expected):
    return {"id": identifier, "argv": args, "expected": {
        "stdout": expected + "\n", "stderr": "", "exit_code": 0,
    }}


def manifest(cases):
    return json.dumps({"schema_version": 1, "cases": cases}, indent=2).encode()


DECLARED = [
    case("no-argument", [], "expected amount or token"),
    case("zero", ["0"], ""),
    case("smallest", ["1"], "M"),
    case("single-composite-token", ["7"], "MN"),
    case("weight-ninety", ["90"], "NP"),
    case("weight-four-hundred", ["400"], "P"),
    case("greedy-not-positional-999", ["999"], "PPNPNPNMNMM"),
    case("heavier-boundary", ["1500"], "Q"),
    case("extended-beyond-roman", ["4000"], "QQPQ"),
    case("bounded-large-output", ["999999"], "Q" * 666 + "PPNPNPNMNMM"),
    case("lowercase", ["q"], "1500"),
    case("ordered-prefix", ["PQQ"], "1000"),
]

# These cases are intentionally absent from the migration manifest. They test
# the exact frozen artifact after build rather than recompiling per input.
ADDITIONAL = [
    case("empty-is-argument", [""], "expected amount or token"),
    case("two-empty-arguments", ["", ""], "0"),
    case("mixed-case", ["nP"], "90"),
    case("decode-full-prefix", ["NMN"], "17"),
    case("decode-prefix-only", ["MNP"], "7"),
    case("decode-prefix-with-text", ["PQQgarbage"], "1000"),
    case("literal-plus-sign", ["+1"], "0"),
    case("literal-space", [" 1"], "0"),
    case("multi-argv", ["Q", "PQ"], "1500"),
    case("unknown-token", ["X"], "0"),
    case("leading-zeroes", ["0000000000000001"], "M"),
    case("leading-zero-boundary", ["001499"], "PQPNPMNMM"),
    case("sixtyfour-printable-bytes", ["Q" * 64], "96000"),
    case("sixtyfour-digit-zeroes", ["0" * 64], ""),
    case("split-numeric-argument", ["001", "2"], "0"),
]


def rename_program(source):
    names = {"alphabet": "glyphs", "weights": "units", "pairs": "mapping",
             "spell": "format_quantity", "cost": "parse_quantity", "run": "start",
             "amount": "number", "result": "output", "glyph": "part", "weight": "unit",
             "count": "copies", "text": "raw", "position": "offset", "total": "sum_value",
             "width": "size", "token": "joined"}
    tokens = tokenize.tokenize(io.BytesIO(source).readline)
    changed = (token._replace(string=names[token.string]) if token.type == tokenize.NAME and token.string in names else token
               for token in tokens)
    return tokenize.untokenize(changed)


VARIANTS = (
    ("renamed", rename_program(PROGRAM), [case("forward", ["1500"], "Q"),
                                          case("reverse", ["PQ"], "1000")]),
    ("weights-changed", PROGRAM.replace(b"[1500, 1000, 400, 90, 10, 7, 1]",
                                        b"[1600, 1100, 400, 90, 10, 7, 1]"),
     [case("changed-forward", ["1500"], "PQP"), case("changed-reverse", ["Q"], "1600"),
      case("changed-large", ["4000"], "QQPP")]),
    ("order-changed", PROGRAM.replace(b'"Q PQ P NP N MN M"', b'"PQ Q P NP N MN M"'),
     [case("swapped-forward", ["1500"], "PQ"), case("swapped-reverse", ["PQ"], "1500"),
      case("other-token", ["Q"], "1000"), case("no-sort", ["QPQ"], "1400")]),
    ("exact-case", PROGRAM.replace(b"    text = text.upper()\n", b""),
     [case("lowercase-rejected-by-source", ["q"], "0"), case("uppercase", ["Q"], "1500"),
      case("mixed-case", ["nP"], "0")]),
)


class TextIndependentContract(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.serial = 0

    def invoke(self, contents, cases, tag, compiler=None):
        self.serial += 1
        source = self.work / (tag + ".py")
        source.write_bytes(contents)
        cases_file = self.work / ("cases-" + str(self.serial) + ".json")
        data = manifest(cases)
        cases_file.write_bytes(data)
        output = self.work / ("result-" + str(self.serial))
        command = [sys.executable, "-m", "blood_anything", "migrate", str(source), "--profile", PROFILE,
                   "--cases", str(cases_file), "--out", str(output),
                   "--blood", str(compiler or self.work / "missing-blood")]
        process = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=150, check=False)
        self.assertEqual(source.read_bytes(), contents, "migration changed original source")
        self.assertEqual(cases_file.read_bytes(), data, "migration changed independent case manifest")
        return process, output

    def receipt(self, run, output, status, code):
        self.assertEqual(run.returncode, code, (run.stdout, run.stderr))
        path = output / "receipt.json"
        self.assertTrue(path.is_file(), (run.stdout, run.stderr))
        result = json.loads(path.read_bytes())
        self.assertEqual(result["status"], status, result)
        self.assertEqual(result["profile"], PROFILE, result)
        self.assertEqual(result["schema_version"], 2, result)
        self.assertFalse(result["runtime_isolation_verified"], result)
        return result

    def assert_gold(self, process, expected):
        self.assertEqual((process.stdout, process.stderr, process.returncode),
                         (expected["stdout"].encode(), expected["stderr"].encode(), expected["exit_code"]))

    def assert_cases(self, receipt, cases, status):
        self.assertEqual(receipt["case_count"], len(cases))
        self.assertEqual(receipt["cases_manifest_sha256"], hashlib.sha256(manifest(cases)).hexdigest())
        self.assertCountEqual([row["id"] for row in receipt["cases"]], [item["id"] for item in cases])
        for row in receipt["cases"]:
            self.assertEqual(row["status"], status, row)
            self.assertTrue(row["source_executed"], row)
            self.assertEqual(row["native_executed"], status == "verified", row)
            self.assertEqual(row["mismatches"], [], row)

    def assert_no_execution(self, receipt, output):
        self.assertFalse(receipt["source_executed"], receipt)
        self.assertFalse(receipt["target_compiled"], receipt)
        self.assertFalse(receipt["native_executed"], receipt)
        self.assertFalse((output / "main.blood").exists())
        self.assertFalse((output / BINARY).exists())

    def test_source_has_independent_expected_behavior(self):
        for name, source, cases in (("primary", PROGRAM, [*DECLARED, *ADDITIONAL]), *VARIANTS):
            with self.subTest(program=name):
                path = self.work / (name + ".py")
                path.write_bytes(source)
                for item in cases:
                    with self.subTest(case=item["id"]):
                        process = subprocess.run([sys.executable, "-I", "-S", "-B", str(path), *item["argv"]],
                                                 cwd=self.work, input=b"", capture_output=True, timeout=3,
                                                 env={"PATH": "", "LC_ALL": "C"}, check=False)
                        self.assert_gold(process, item["expected"])

    def test_missing_compiler_preserves_all_independent_case_records(self):
        run, output = self.invoke(PROGRAM, DECLARED, "primary")
        receipt = self.receipt(run, output, "not_run", 3)
        self.assert_cases(receipt, DECLARED, "not_run")
        self.assertTrue((output / "main.blood").is_file())
        self.assertFalse((output / BINARY).exists())

    def test_unsupported_manifest_domain_cannot_execute_source_or_target(self):
        fixtures = {
            "non-ascii": [case("unicode", ["ş"], "0")],
            "too-many-args": [case("many", ["a", "b", "c", "d", "e"], "0")],
            "argument-over-limit": [case("long-arg", ["Q" * 65], "97500")],
            "join-over-limit": [case("long-join", ["Q" * 32, "Q" * 32], "48000")],
            "decimal-over-limit": [case("big", ["1000000"], "not admitted")],
            "expected-stream-over-limit": [case("too-much-output", ["1"], "M" * 4097)],
        }
        for label, rows in fixtures.items():
            with self.subTest(case=label):
                run, output = self.invoke(PROGRAM, rows, label)
                self.assert_no_execution(self.receipt(run, output, "unsupported", 2), output)

    def test_static_output_certificate_and_unknown_effect_fail_closed(self):
        # Same admitted structure, but a one-token weight-one table would emit
        # 999999 characters for in-domain input and cannot be certified.
        explosive = PROGRAM.replace(b'"Q PQ P NP N MN M"', b'"M"').replace(
            b"[1500, 1000, 400, 90, 10, 7, 1]", b"[1]")
        marker = self.work / "must-not-be-created"
        effect = PROGRAM + f"open({str(marker)!r}, 'w').close()\n".encode()
        for name, program in (("uncertifiable-table", explosive), ("unknown-effect", effect)):
            with self.subTest(program=name):
                run, output = self.invoke(program, [case("small", ["1"], "M")], name)
                self.assert_no_execution(self.receipt(run, output, "unsupported", 2), output)
        self.assertFalse(marker.exists(), "unadmitted source was executed")

    def test_table_renaming_is_not_semantics_but_values_order_and_case_are(self):
        candidates = []
        for name, source, cases in (("original", PROGRAM, DECLARED), *VARIANTS):
            run, output = self.invoke(source, cases, name)
            receipt = self.receipt(run, output, "not_run", 3)
            self.assert_cases(receipt, cases, "not_run")
            candidates.append((output / "main.blood").read_bytes())
        self.assertEqual(candidates[0], candidates[1])
        self.assertEqual(len(set([candidates[0], *candidates[2:]])), 4)

    @unittest.skipUnless(REAL_COMPILER, "real ordered-table native lane requires Blood")
    def test_native_independent_weighted_table(self):
        run, output = self.invoke(PROGRAM, DECLARED, "native-table", REAL_COMPILER)
        receipt = self.receipt(run, output, "verified", 0)
        self.assert_cases(receipt, DECLARED, "verified")
        binary = output / BINARY
        digest = hashlib.sha256(binary.read_bytes()).hexdigest()
        self.assertEqual(receipt["binary_sha256"], digest)
        native_only = self.work / "native-only"
        native_only.mkdir()
        executable = native_only / BINARY
        shutil.copy2(binary, executable)
        for item in [*DECLARED, *ADDITIONAL]:
            with self.subTest(case=item["id"]):
                observed = subprocess.run([str(executable), *item["argv"]], cwd=native_only,
                                          input=b"", capture_output=True, timeout=5,
                                          env={"PATH": "", "LC_ALL": "C"}, check=False)
                self.assert_gold(observed, item["expected"])
        self.assertEqual(list(native_only.iterdir()), [executable])
        self.assertEqual(hashlib.sha256(executable.read_bytes()).hexdigest(), digest)
        # The harness explicitly excludes these inputs. The target must still
        # reject safely outside that contract, without claiming source parity.
        for args in (["1000000"], ["Q" * 65], ["Q" * 32, "Q" * 32], ["a", "b", "c", "d", "e"], ["ş"]):
            with self.subTest(outside=args):
                observed = subprocess.run([str(executable), *args], cwd=native_only, input=b"",
                                          capture_output=True, timeout=5, env={"PATH": "", "LC_ALL": "C"}, check=False)
                self.assertEqual(observed.returncode, 126, observed)
                self.assertEqual(observed.stdout, b"", observed)
                self.assertTrue(observed.stderr, observed)

    @unittest.skipUnless(REAL_COMPILER, "real ordered-table native lane requires Blood")
    def test_native_table_data_drives_behavior(self):
        for name, source, cases in VARIANTS:
            with self.subTest(program=name):
                run, output = self.invoke(source, cases, name, REAL_COMPILER)
                receipt = self.receipt(run, output, "verified", 0)
                self.assert_cases(receipt, cases, "verified")
                binary = output / BINARY
                self.assertEqual(receipt["binary_sha256"], hashlib.sha256(binary.read_bytes()).hexdigest())
                for item in cases:
                    observed = subprocess.run([str(binary), *item["argv"]], cwd=self.work,
                                              input=b"", capture_output=True, timeout=5,
                                              env={"PATH": "", "LC_ALL": "C"}, check=False)
                    self.assert_gold(observed, item["expected"])


if __name__ == "__main__":
    unittest.main()
