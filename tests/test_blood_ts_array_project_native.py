"""Pinned native M1 gate. Only authored IR and test code are executed.

The exact composed graph is the selected five-operation closure shape. Neither
Node nor the original TypeScript project is executed by these tests. The
auxiliary native driver observes every individual operation and value
independence under mutation, not pointer identity or allocation counts.
"""

import hashlib
import json
import os
from pathlib import Path
import random
import tempfile
import time
import unittest

from blood_anything.blood_ts_array_project_emit import emit_blood_ts_array_project
from blood_anything.data_ir import (
    I32, Call, Function, Let, MembershipFilter, Program, Ref, StableDistinct,
    TsArrayDomain, VecConcat, VectorT,
)
from blood_anything.process_capture import run_captured
from blood_anything.process_environment import blood_compiler_environment, runtime_environment


COMPILER = os.environ.get("BLOOD_ANYTHING_REAL_COMPILER")
VERSION = b"blood 0.0.28 (#de7e0ab5, store vintage #b6a0044a)"
GENERATED_PIN = "9467d2764becc52326bec4916558fa463b18da909a7d948232d466efee71a17e"
PACKAGE = b'Package { name: "migrant", version: "0.1.0", entry: "migrant.main" }\n'
DOMAIN = TsArrayDomain(2, 32, 9999)
V = VectorT(I32)
# Independent hand-authored IR, with lexical aliases retained on purpose.
PLAN = Program((
    Function((V, V), V, Let(Ref(1), MembershipFilter(Ref(0), Ref(2), False))),
    Function((V, V), V, Let(Ref(1), MembershipFilter(Ref(0), Ref(2), True))),
    Function((V, V), V, Call(3, (VecConcat(Ref(0), Ref(1)),))),
    Function((V,), V, StableDistinct(Ref(0))),
    Function((V, V), V, Call(0, (Call(2, (Ref(0), Ref(1))),
                                Call(1, (Ref(0), Ref(1)))))),
), 4)


def gold(left, right):
    """Set algebra and first-position ordering, not the IR evaluator."""
    a, b = set(left), set(right)
    joined = left + right
    return (
        tuple(x for x in left if x in a - b),
        tuple(x for x in left if x in a & b),
        tuple(sorted(a | b, key=joined.index)),
        tuple(sorted(a, key=left.index)),
        tuple(sorted(a ^ b, key=joined.index)),
    )


HAND = (
    ((), (), ((), (), (), (), ())),
    ((4, 2, 4, 0, 9999, 2), (2, 2, 6, 9999, 7),
     ((4, 4, 0), (2, 9999, 2), (4, 2, 0, 9999, 6, 7), (4, 2, 0, 9999), (4, 0, 6, 7))),
    ((7, 7, 5), (), ((7, 7, 5), (), (7, 5), (7, 5), (7, 5))),
    ((), (3, 0, 3), ((), (), (3, 0), (), (3, 0))),
    ((9, 1, 9), (9, 1, 9), ((), (9, 1, 9), (9, 1), (9, 1), ())),
    ((9999,) * 32, (9999,) * 32, ((), (9999,) * 32, (9999,), (9999,), ())),
    (tuple(range(32)), tuple(range(9999, 9967, -1)),
     (tuple(range(32)), (), tuple(range(32)) + tuple(range(9999, 9967, -1)),
      tuple(range(32)), tuple(range(32)) + tuple(range(9999, 9967, -1)))),
    (tuple(range(32)), tuple(range(16, 48)),
     (tuple(range(16)), tuple(range(16, 32)), tuple(range(48)),
      tuple(range(32)), tuple(range(16)) + tuple(range(32, 48)))),
    ((0, 9999) * 16, (9999, 0) * 16,
     ((), (0, 9999) * 16, (0, 9999), (0, 9999), ())),
)


def argv(left, right):
    return tuple(map(str, (len(left), *left, len(right), *right)))


def wire(value):
    return (json.dumps({"schema": {"vector": "i32"}, "value": value},
                       separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")


def heldout():
    rng = random.Random(1601)
    pairs = [(left, right) for left, right, _ in HAND]
    alphabet = (0, 1, 2, 3, 7, 13, 9998, 9999)
    for _ in range(24):
        pairs.append(tuple(tuple(rng.choice(alphabet) for _ in range(rng.randrange(33)))
                           for _ in range(2)))
    return tuple(pairs)


MALFORMED = (
    (), ("0",), ("0", "0", "0"), ("1", "4"), ("0", "1"), ("0", "2", "4"),
    ("33", "0"), ("0", "33"), ("00000", "0"), ("0", "00000"),
    ("-1", "0"), ("+1", "0"), ("0", "-1"), ("", "0"), ("0", " "),
    ("１", "0"), ("1", "１", "0"), ("1", "1.0", "0"), ("1", "-1", "0"),
    ("1", "+1", "0"), ("1", "10000", "0"), ("1", "00000", "0"), ("0", "1", "10000"),
    argv((0,) * 32, (0,) * 32) + ("0",),
)


def vector_literal(values):
    return "[" + ", ".join(str(x) + "i32" for x in values) + "]"


def ownership_driver():
    # A test-only sibling entrypoint. The input gold vectors are constructed
    # independently of the mutable inputs; result gold is never mutated. The
    # helper performs all comparisons rather than repeating control flow per row.
    lines = [
        "namespace migrant", "",
        "priv fn m1_probe_mark(mut values: Vec<i32>, mark: i32) fails { std.NotFound } {",
        "    if values.len() == 0u64 { values.push(mark) } else { values.set(0u64, mark)? }",
        "}", "",
        "priv fn m1_probe_marked(values: Vec<i32>, gold: Vec<i32>, mark: i32) -> bool {",
        "    if gold.len() == 0u64 { return values.len() == 1u64 && values[0u64] == mark }",
        "    if values.len() != gold.len() { return false }",
        "    if values[0u64] != mark { return false }",
        "    for i in 1u64..gold.len() {",
        "        if values[i] != gold[i] { return false }",
        "    }",
        "    true",
        "}", "",
        "priv fn m1_probe_case(mut left: Vec<i32>, mut right: Vec<i32>,",
        "                     original_left: Vec<i32>, original_right: Vec<i32>,",
        "                     g0: Vec<i32>, g1: Vec<i32>, g2: Vec<i32>,",
        "                     g3: Vec<i32>, g4: Vec<i32>, same_input: bool)",
        "                     -> u8 fails { std.NotFound } {",
    ]
    for i in range(5):
        invocation = (f"f{i}(left)?" if i == 3 else
                      f"if same_input {{ f{i}(left, left)? }} else {{ f{i}(left, right)? }}")
        lines += [
            f"    let v{i} = {invocation}",
            f"    if v{i} != g{i} {{ return 1 }}",
            "    if left != original_left || right != original_right { return 2 }",
        ]
    for i in range(5):
        lines.append(f"    m1_probe_mark(mut v{i}, {3140 + i}i32)?")
    lines += [
        "    if left != original_left || right != original_right { return 2 }",
        "    m1_probe_mark(mut left, 2718i32)?",
        "    m1_probe_mark(mut right, 2719i32)?",
    ]
    for i in range(5):
        lines.append(f"    if !m1_probe_marked(v{i}, g{i}, {3140 + i}i32) {{ return 3 }}")
    lines += [
        "    0",
        "}", "",
        "pub fn ownership_probe() -> u8 needs { std.sys.Stdio } fails { std.sys.IoError } {",
        "    try {",
    ]
    rows = [(a, b, expected, False) for a, b, expected in HAND]
    a = (4, 2, 4, 0, 9999, 2)
    rows.append((a, a, gold(a, a), True))
    for left, right, expected, alias in rows:
        lhs, rhs = vector_literal(left), vector_literal(right)
        lines += [
            "        {",
            f"            let left: Vec<i32> = {lhs}",
            f"            let right: Vec<i32> = {rhs}",
            f"            let result = m1_probe_case(mut left, mut right, {lhs}, {rhs},",
            "                " + ", ".join(vector_literal(g) for g in expected) +
            f", {str(alias).lower()})?",
            "            if result != 0u8 { return result }",
            "        }",
        ]
    lines += [
        '        std.sys.Stdio.write_out("m1 ownership observations passed\\n")?',
        "        0",
        "    } catch {",
        "        std.NotFound {} => 127,",
        "        _ => ?,",
        "    }",
        "}", "",
    ]
    return "\n".join(lines).encode("ascii")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


@unittest.skipUnless(COMPILER, "real Blood compiler unavailable")
class BloodArrayProjectNativeTests(unittest.TestCase):
    def remaining(self, timeout):
        # One aggregate test deadline; no repeated full timeout per late row.
        seconds = int(self.deadline - time.monotonic())
        self.assertGreaterEqual(seconds, 1, "M1 native gate deadline exhausted")
        return min(timeout, seconds)

    def assert_observed(self, argv_, cwd, expected, environment, timeout=5):
        result = run_captured(list(argv_), cwd, b"", self.remaining(timeout), environment, 65536)
        self.assertIsNone(result.error)
        self.assertEqual((result.exit_code, result.stdout, result.stderr), expected)

    def compiler(self, root, *args, timeout=90):
        result = run_captured([str(Path(COMPILER).resolve()), *args], root,
                              b"", self.remaining(timeout), blood_compiler_environment(), 65536)
        self.assertIsNone(result.error)
        self.assertEqual(result.exit_code, 0, (args, digest(result.stdout), digest(result.stderr)))
        return result

    def test_native_exact_xor_and_all_operation_observable_ownership(self):
        self.deadline = time.monotonic() + 180
        for left, right, expected in HAND:
            self.assertEqual(gold(left, right), expected)
        source = emit_blood_ts_array_project(PLAN, DOMAIN).encode("ascii")
        self.assertEqual((len(source), digest(source)), (4541, GENERATED_PIN))
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / "package.blood").write_bytes(PACKAGE)
            (root / "main.blood").write_bytes(source)
            version = self.compiler(root, "--version", timeout=5)
            self.assertEqual((version.stdout.strip(), version.stderr), (VERSION, b""))
            self.assertEqual(self.compiler(root, "check", "main.blood", "--offline").stderr, b"")
            self.assertEqual(self.compiler(root, "lint", "main.blood").stderr, b"")
            target = root / ("migrant.exe" if os.name == "nt" else "migrant")
            self.compiler(root, "build", "migrant.main", "-o", str(target), "--offline")
            self.assertTrue(target.is_file())
            pairs = heldout()
            self.assertEqual(len(pairs), 33)
            for left, right in pairs:
                with self.subTest(left=left, right=right):
                    self.assert_observed((str(target), *argv(left, right)), root,
                                         (0, wire(gold(left, right)[4]), b""), runtime_environment())
            # Length and element tokens normalize legal ASCII leading zeros.
            self.assert_observed((str(target), "0002", "0001", "0002", "0001", "0002"),
                                 root, (0, wire((1,)), b""), runtime_environment())
            self.assert_observed((str(target), "0000", "0000"), root,
                                 (0, wire(()), b""), runtime_environment())
            for tokens in MALFORMED:
                with self.subTest(malformed=tokens):
                    self.assert_observed((str(target), *tokens), root,
                                         (126, b"", b"outside declared array-project transport\n"),
                                         runtime_environment())
            # Exact generated main was checked, linted and built without the
            # auxiliary entrypoint. Add only a test harness now, then build a
            # second native executable which imports no runtime dependency.
            (root / "ownership_probe.blood").write_bytes(ownership_driver())
            self.assertEqual(self.compiler(root, "check", "ownership_probe.blood", "--offline").stderr, b"")
            self.assertEqual(self.compiler(root, "lint", "ownership_probe.blood").stderr, b"")
            probe = root / ("ownership_probe.exe" if os.name == "nt" else "ownership_probe")
            self.compiler(root, "build", "migrant.ownership_probe", "-o", str(probe), "--offline")
            self.assertTrue(probe.is_file())
            self.assert_observed((str(probe),), root, (0, b"m1 ownership observations passed\n", b""),
                                 runtime_environment())
            self.assertEqual((root / "main.blood").read_bytes(), source)
            self.assertEqual((root / "package.blood").read_bytes(), PACKAGE)


if __name__ == "__main__":
    unittest.main()
