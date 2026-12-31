"""Contract tests for the audited table-driven ASCII CLI frontend."""

from dataclasses import FrozenInstanceError, replace
import random
import re
import subprocess
import sys
import unittest

from blood_anything.evidence import Observation
from blood_anything.python_source import UnsupportedSource
from blood_anything.python_text import (
    CaseNormalization,
    EntryPlan,
    GreedyEncode,
    OrderedPrefixDecode,
    TableEntry,
    TextProgram,
    parse_python_text,
    predict_text,
    validate_text_argv,
    validate_text_program,
)


# Independently authored denomination-code CLI, not a Roman-numeral fixture.
SOURCE = '''import sys
codes = "K H T U".split()
points = [1000, 100, 10, 1]
pairs = list(zip(codes, points))
def pack(amount):
    encoded = ""
    for glyph, weight in pairs:
        count, amount = divmod(int(amount), weight)
        encoded += glyph * count
    return encoded
def unpack(text):
    text = text.upper()
    position = score = 0
    for glyph, weight in pairs:
        span = len(glyph)
        while text[position:position + span] == glyph:
            score += weight
            position += span
            if position >= len(text): break
        if position >= len(text): break
    return score
def entry():
    joined = " ".join(sys.argv[1:])
    if not joined: return print("denomination-code usage")
    print(pack(joined) if joined.isdigit() else unpack(joined))
if __name__ == "__main__": entry()
'''


def expected(stdout: str) -> Observation:
    return Observation(stdout.encode("ascii"), b"", 0)


class PythonTextFrontendTests(unittest.TestCase):
    def test_exact_typed_plan_and_alpha_renaming(self) -> None:
        plan = TextProgram(
            tuple(TableEntry(token, weight) for token, weight in
                  (("K", 1000), ("H", 100), ("T", 10), ("U", 1))),
            GreedyEncode(1026),
            OrderedPrefixDecode(CaseNormalization.ASCII_UPPER, 64000),
            EntryPlan(" ", "denomination-code usage"),
        )
        self.assertEqual(parse_python_text(SOURCE), plan)
        names = {
            "codes": "symbols", "points": "weights", "pairs": "rows",
            "pack": "forward", "unpack": "reverse", "entry": "run",
            "amount": "number", "encoded": "result", "glyph": "mark",
            "weight": "value", "count": "copies", "text": "raw",
            "position": "offset", "score": "total", "span": "length",
            "joined": "payload",
        }
        renamed = re.sub(r"\b(" + "|".join(names) + r")\b", lambda m: names[m[0]], SOURCE)
        self.assertEqual(parse_python_text(renamed), plan)
        with self.assertRaises(FrozenInstanceError):
            setattr(plan.entry, "separator", "")

    def test_exact_observations_and_ordered_prefix_consumption(self) -> None:
        program = parse_python_text(SOURCE)
        cases = (
            ((), "denomination-code usage\n"),
            (("",), "denomination-code usage\n"),
            (("", ""), "0\n"),
            (("0",), "\n"),
            (("0" * 64,), "\n"),
            (("2345",), "KKHHHTTTTUUUUU\n"),
            (("999999",), "K" * 999 + "H" * 9 + "T" * 9 + "U" * 9 + "\n"),
            (("hhTu",), "211\n"),
            (("UK",), "1\n"),
            (("KK?H",), "2000\n"),
            (("K", "H"), "1000\n"),
            ((" 22",), "0\n"),
            (("+1",), "0\n"),
            (("-1",), "0\n"),
            (("K" * 64,), "64000\n"),
        )
        for argv, output in cases:
            with self.subTest(argv=argv):
                self.assertEqual(predict_text(program, argv), expected(output))

    def test_tables_and_entry_are_data_not_known_program_names(self) -> None:
        source = SOURCE.replace('"K H T U"', '"AA B C D"').replace(
            '[1000, 100, 10, 1]', '[2000, 200, 20, 2]')
        source = source.replace('" ".join', '"".join').replace(
            '"denomination-code usage"', repr('quote " slash \\ $ ${x}'))
        program = parse_python_text(source)
        self.assertEqual(program.table[0], TableEntry("AA", 2000))
        self.assertEqual(program.encode.max_output_length, 1025)
        self.assertEqual(predict_text(program, ("22", "23")), expected("AABCD\n"))
        self.assertEqual(predict_text(program, ("aaBCD",)), expected("2222\n"))
        self.assertEqual(predict_text(program, ()), expected('quote " slash \\ $ ${x}\n'))
        exact = parse_python_text(SOURCE.replace("    text = text.upper()\n", ""))
        self.assertEqual(exact.decode.normalization, CaseNormalization.EXACT)
        self.assertEqual(predict_text(exact, ("hh",)), expected("0\n"))
        lowered_tokens = parse_python_text(SOURCE.replace('"K H T U"', '"k h t u"'))
        self.assertEqual(predict_text(lowered_tokens, ("1234",)), expected("khhtttuuuu\n"))
        self.assertEqual(predict_text(lowered_tokens, ("khhtttuuuu",)), expected("0\n"))

    def test_duplicate_tokens_and_order_are_preserved(self) -> None:
        duplicate = SOURCE.replace('"K H T U"', '"A A C"').replace(
            '[1000, 100, 10, 1]', '[1000, 100, 1]')
        program = parse_python_text(duplicate)
        self.assertEqual(program.table[:2], (TableEntry("A", 1000), TableEntry("A", 100)))
        self.assertEqual(predict_text(program, ("AA",)), expected("2000\n"))
        self.assertEqual(predict_text(program, ("1201",)), expected("AAAC\n"))
        ascending = SOURCE.replace('[1000, 100, 10, 1]', '[500, 1000, 20, 2]')
        program = parse_python_text(ascending)
        self.assertEqual(predict_text(program, ("1000",)), expected("KK\n"))
        self.assertEqual(predict_text(program, ("HK",)), expected("1000\n"))

    def test_all_argv_bounds_are_enforced_before_source_execution(self) -> None:
        program = parse_python_text(SOURCE)
        for argv in ((), ("",), ("x",) * 4, ("0" * 58 + "999999",), ("K" * 64,)):
            validate_text_argv(program, argv)
        for argv in (
            ["1"], (1,), ("1",) * 5, ("1" * 65,), ("x" * 32, "x" * 32),
            ("é",), ("²",), ("\n",), ("\0",), ("\x7f",), ("1000000",),
            ("0" * 57 + "1000000",), ("9" * 64,),
        ):
            with self.subTest(argv=argv), self.assertRaises(UnsupportedSource):
                validate_text_argv(program, argv)
            with self.subTest(argv=argv), self.assertRaises(UnsupportedSource):
                predict_text(program, argv)
        # Joined numeric bounds depend on the actual source separator, not a fixture.
        exact_join = parse_python_text(SOURCE.replace('" ".join', '"".join'))
        with self.assertRaises(UnsupportedSource):
            validate_text_argv(exact_join, ("1000", "000"))

    def test_proof_rejects_bad_tables_and_forged_ir(self) -> None:
        bad = (
            ('"K H T U"', '""'),
            ('"K H T U"', '"K H T UU Z"'),
            ('"K H T U"', repr("K H T " + "U" * 17)),
            ('"K H T U"', '"K H T é"'),
            ('[1000, 100, 10, 1]', '[1000, 100, 10, 0]'),
            ('[1000, 100, 10, 1]', '[1000, 100, 10, -1]'),
            ('[1000, 100, 10, 1]', '[1000, 100, 10, True]'),
            ('[1000, 100, 10, 1]', '[1000, 100, 10, 1.0]'),
            ('[1000, 100, 10, 1]', '[1000, 100, 10, 1000000]'),
            ('[1000, 100, 10, 1]', '[1, 1000, 100, 10]'),
            ('" ".join', repr("x" * 9) + '.join'),
            ('"denomination-code usage"', repr("x" * 81)),
            ('"denomination-code usage"', repr("a\nb")),
        )
        for old, new in bad:
            with self.subTest(new=new), self.assertRaises(UnsupportedSource):
                parse_python_text(SOURCE.replace(old, new))
        program = parse_python_text(SOURCE)
        validate_text_program(program)
        for bad_program in (
            replace(program, table=list(program.table)),
            replace(program, table=()),
            replace(program, table=(TableEntry("", 1000),)),
            replace(program, table=(TableEntry("X", True),)),
            replace(program, table=(TableEntry("X", 0),)),
            replace(program, table=(TableEntry("X X", 1000),)),
            replace(program, encode=GreedyEncode(1025)),
            replace(program, encode=GreedyEncode(True)),
            replace(program, decode=OrderedPrefixDecode("ascii_upper", 64000)),
            replace(program, decode=OrderedPrefixDecode(CaseNormalization.EXACT, 1)),
            replace(program, entry=EntryPlan("\0", "usage")),
        ):
            with self.subTest(bad_program=bad_program), self.assertRaises(UnsupportedSource):
                validate_text_program(bad_program)

    def test_rejects_semantic_changes_and_unreviewed_side_effects(self) -> None:
        changes = (
            ("import sys", "import sys, os"),
            ("import sys", "import sys as s"),
            ("import sys", "import sys\nopen('not allowed','w')"),
            ('"K H T U".split()', '"K H T U".split(" ")'),
            ("list(zip(codes, points))", "list(zip(points, codes))"),
            ("list(zip(codes, points))", "list(zip(codes, points, strict=True))"),
            ("def pack(amount):", "@print\ndef pack(amount):"),
            ("def pack(amount):", "def pack(amount=print(1)):"),
            ("def pack(amount):", "def pack(amount: print(1)):"),
            ("def pack(amount):", "def pack(amount) -> str:"),
            ("    encoded = \"\"", '    encoded = "x"'),
            ("    return encoded", "    return amount"),
            ("    return encoded", "    print('extra')\n    return encoded"),
            ("count, amount = divmod", "amount, count = divmod"),
            ("divmod(int(amount), weight)", "divmod(int(amount, 10), weight)"),
            ("encoded += glyph * count", "encoded += glyph * amount"),
            ("encoded += glyph * count", "encoded += glyph * count\n    else: print(1)"),
            ("text = text.upper()", "text = text.lower()"),
            ("position = score = 0", "position = score = False"),
            ("span = len(glyph)", "span = len(weight)"),
            ("text[position:position + span] == glyph", "text[position:position + span] != glyph"),
            ("text[position:position + span] == glyph", "text[position:position + span:1] == glyph"),
            ("score += weight", "score += span"),
            ("position += span", "position += span - 1"),
            ("position += span", "position += 0"),
            ("position >= len(text)", "position > len(text)"),
            ("return score", "return position"),
            ("sys.argv[1:]", "sys.argv[True:]"),
            ("sys.argv[1:]", "sys.argv[:]"),
            ("if not joined:", "if joined:"),
            ("joined.isdigit()", "joined.isdecimal()"),
            ("pack(joined) if joined.isdigit() else unpack(joined)", "unpack(joined) if joined.isdigit() else pack(joined)"),
            ("if __name__ == \"__main__\": entry()", "entry()"),
            ("if __name__ == \"__main__\": entry()", "if __name__ == \"__main__\": entry(); print(0)"),
        )
        for old, new in changes:
            self.assertIn(old, SOURCE)
            with self.subTest(new=new), self.assertRaises(UnsupportedSource):
                parse_python_text(SOURCE.replace(old, new))

    def test_rejects_aliasing_and_shadowing(self) -> None:
        for old, new in (
            ("pairs", "codes"), ("pairs", "print"), ("points", "int"),
            ("pack", "unpack"), ("entry", "__name__"),
            ("amount", "count"), ("glyph", "weight"), ("amount", "int"),
            ("encoded", "pairs"), ("span", "len"), ("joined", "sys"),
            ("joined", "entry"), ("encoded", "__builtins__"),
        ):
            source = re.sub(r"\b" + old + r"\b", new, SOURCE)
            with self.subTest(old=old, new=new), self.assertRaises(UnsupportedSource):
                parse_python_text(source)

    def test_source_limits(self) -> None:
        for bad in (SOURCE + " " * 4096, SOURCE.replace("weight)", "weight("),
                    "x=" + "-" * 4093 + "1", SOURCE + "# type: ignore\n"):
            with self.subTest(length=len(bad)), self.assertRaises(UnsupportedSource):
                parse_python_text(bad)

    def test_reference_matches_real_synthetic_python(self) -> None:
        # Only the independently authored fixed source above is executed.
        program = parse_python_text(SOURCE)
        randomizer = random.Random(3052)
        cases = [(), ("", ""), ("1234",), ("KUKH",), ("hht?",), ("0" * 64,), ("999999",)]
        cases += [(str(randomizer.randrange(1_000_000)),) for _ in range(24)]
        cases += [("".join(randomizer.choices("KkHhTtUu? ", k=24)),) for _ in range(24)]
        for argv in cases:
            with self.subTest(argv=argv):
                run = subprocess.run(
                    [sys.executable, "-I", "-S", "-B", "-", *argv],
                    input=SOURCE.encode("ascii"), capture_output=True, timeout=5, check=False,
                )
                self.assertEqual(predict_text(program, argv), Observation(run.stdout, run.stderr, run.returncode))


if __name__ == "__main__":
    unittest.main()
