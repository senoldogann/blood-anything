"""M0.1 static inventory tests; marker source is never executed."""
import hashlib
import unittest

from blood_anything.project_inventory import InventoryError, inventory_snapshot, inventory_tree, read_regular_snapshot

REV = "a" * 40


def pins(files):
    return tuple((path, hashlib.sha256(raw).hexdigest(), len(raw)) for path, raw in files)


def inspect(files, roots=("pkg.main",)):
    return inventory_snapshot(files, pins(files), roots, revision=REV)


def graph(result, name):
    return {entry["module"]: set(entry["targets"]) for entry in result["graphs"][name]}


def blockers(result):
    return {item["code"] for item in result["blockers"]}


class InventoryTests(unittest.TestCase):
    def fixtures(self):
        return (
            ("pkg/__init__.py", b'"""metadata"""\nNAME = "pkg"\n'),
            ("pkg/main.py", b'from .helper import f\n\ndef main():\n    return f()\n'),
            ("pkg/helper.py", b'def f():\n    return 3\n'),
        )

    def test_exact_snapshot_and_import_graph_is_order_independent(self):
        files = self.fixtures()
        a = inspect(files, ("pkg.main:main",))
        b = inventory_snapshot(tuple(reversed(files)), tuple(reversed(pins(files))),
                               ("pkg.main:main",), revision=REV)
        self.assertEqual(a, b)
        self.assertEqual(a["declared_revision"], REV)
        self.assertEqual(a["known_import_reachable"], ["pkg", "pkg.helper", "pkg.main"])
        self.assertEqual(a["not_in_known_graph"], [])
        self.assertEqual(graph(a, "initializer")["pkg.main"], {"pkg", "pkg.helper"})
        self.assertEqual(graph(a, "deferred")["pkg.main"], set())
        self.assertFalse(a["reachability_complete"])
        self.assertFalse(a["source_executed"])
        self.assertFalse(a["migration_admitted"])
        self.assertFalse(a["translated"])
        self.assertFalse(a["regular_tree_verified"])

    def test_lazy_import_cycle_is_not_initializer_cycle(self):
        files = (
            ("pkg/__init__.py", b""),
            ("pkg/spec.py", b'def to_range():\n    from .ranges import Range\n'),
            ("pkg/ranges.py", b'class Range:\n    def to_spec(self):\n        from .spec import to_range\n'),
        )
        result = inspect(files, ("pkg.spec:to_range", "pkg.ranges:Range.to_spec"))
        self.assertEqual(result["cycles"]["initializer"], [])
        self.assertEqual(result["cycles"]["deferred"], [["pkg.ranges", "pkg.spec"]])
        self.assertEqual(result["cycles"]["combined"], [["pkg.ranges", "pkg.spec"]])
        self.assertEqual(graph(result, "deferred")["pkg.spec"], {"pkg", "pkg.ranges"})
        self.assertEqual(graph(result, "deferred")["pkg.ranges"], {"pkg", "pkg.spec"})
        self.assertNotIn("initializer_cycle", blockers(result))

    def test_conditional_initializer_cycle_is_only_a_possible_cycle(self):
        files = (
            ("pkg/__init__.py", b""),
            ("pkg/a.py", b'from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from .b import B\nclass A: pass\n'),
            ("pkg/b.py", b'from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from .a import A\nclass B: pass\n'),
        )
        result = inspect(files, ("pkg.a:A",))
        self.assertEqual(result["cycles"]["initializer"], [])
        self.assertEqual(result["cycles"]["possible_initializer"], [["pkg.a", "pkg.b"]])
        self.assertIn("possible_initializer_cycle", blockers(result))
        self.assertNotIn("initializer_cycle", blockers(result))

    def test_initializer_cycle_and_conditional_class_import_hazard(self):
        files = (
            ("pkg/__init__.py", b""),
            ("pkg/a.py", b'from .b import B\nclass A:\n    if condition:\n        from .b import B\n'),
            ("pkg/b.py", b'from .a import A\nclass B: pass\n'),
        )
        result = inspect(files, ("pkg.a:A",))
        self.assertIn("initializer_cycle", blockers(result))
        self.assertEqual(result["cycles"]["initializer"], [["pkg.a", "pkg.b"]])
        entry = next(i for i in result["imports"] if i["module"] == "pkg.a" and i["owner"] == "A")
        self.assertTrue(entry["conditional"])
        self.assertEqual(entry["phase"], "initializer")

    def test_blockers_preserve_external_missing_wildcard_dynamic_and_active_init(self):
        raw = (b'import re\nfrom .missing import x\nfrom .helper import *\n'
               b'from . import helper\nif TYPE_CHECKING:\n    import typing_extensions\n'
               b'def decorated(x=evil()):\n    return __import__("unknown")\n'
               b'raise RuntimeError("never execute me")\n')
        files = (*self.fixtures()[:1], ("pkg/main.py", raw), self.fixtures()[2])
        result = inspect(files)
        self.assertTrue({"external_dependency", "unresolved_local_import", "wildcard_import",
                         "definition_time_expression", "dynamic_import", "active_initializer"}
                        <= blockers(result))
        entry = next(i for i in result["imports"] if i["requested"] == "typing_extensions")
        self.assertEqual(entry["phase"], "initializer")
        self.assertTrue(entry["conditional"])
        self.assertFalse(result["migration_admitted"])
        self.assertFalse(result["source_executed"])
        self.assertEqual(result["not_in_known_graph"], [])

    def test_spans_bind_real_utf8_physical_lines_and_missing_entry(self):
        raw = '"""α"""\n@decorator\nclass A:\n    def f(self):\n        from .helper import f\n        return f()\n'.encode()
        files = (self.fixtures()[0], ("pkg/main.py", raw), self.fixtures()[2])
        result = inspect(files, ("pkg.main:A.f", "pkg.main:missing"))
        decl = next(d for d in result["declarations"] if d["name"] == "A")
        span = decl["span"]
        self.assertEqual(raw[span["byte_start"]:span["byte_end"]],
                         raw[raw.index(b"@decorator"):])
        self.assertEqual(span["sha256"], hashlib.sha256(raw[span["byte_start"]:span["byte_end"]]).hexdigest())
        self.assertIn("missing_entrypoint", blockers(result))
        self.assertEqual([r["status"] for r in result["entrypoints"]], ["syntax_found", "missing"])

    def test_ambiguous_modules_namespace_and_ambiguous_entries_are_not_resolved(self):
        files = (
            ("pkg/__init__.py", b""),
            ("pkg/foo.py", b"def f(): pass\n"),
            ("pkg/foo/__init__.py", b"def f(): pass\n"),
            ("pkg/ns/leaf.py", b"def f(): pass\n"),
            ("pkg/main.py", b"import pkg.foo\nimport pkg.ns.leaf\ndef f(): pass\ndef f(): pass\n"),
        )
        result = inspect(files, ("pkg.main:f",))
        self.assertTrue({"ambiguous_module", "namespace_package", "ambiguous_entrypoint"} <= blockers(result))
        self.assertEqual(result["entrypoints"][0]["status"], "ambiguous")

    def test_parse_refusal_non_python_asset_and_unknown_reachability(self):
        files = (*self.fixtures(), ("pkg/bad.py", b"def f(:\n"), ("pkg/cr.py", b"x=1\r\n"),
                 ("pkg/data.txt", b"payload"))
        result = inspect(files)
        self.assertTrue({"syntax_error", "unsupported_source_encoding"} <= blockers(result))
        by_path = {row["path"]:row for row in result["files"]}
        self.assertEqual(by_path["pkg/data.txt"]["kind"], "asset")
        self.assertEqual(by_path["pkg/bad.py"]["parse_status"], "blocked")
        self.assertIn("pkg.bad", result["not_in_known_graph"])
        self.assertFalse(result["reachability_complete"])

    def test_snapshot_identity_paths_and_bounds_refused_before_parse(self):
        files = self.fixtures()
        p = pins(files)
        for actual, expected in (
            (files[:-1], p),
            ((*files, ("pkg/extra.py", b"x=1\n")), p),
            ((files[0], ("pkg/main.py", b"x=1\n"), files[2]), p),
            ((*files, files[0]), p),
            (files, (*p, p[0])),
            ((("../escape.py", b""),), (("../escape.py", hashlib.sha256(b"").hexdigest(), 0),)),
            ((("pkg//bad.py", b""),), (("pkg//bad.py", hashlib.sha256(b"").hexdigest(), 0),)),
        ):
            with self.subTest(actual=tuple(x[0] for x in actual)), self.assertRaises(InventoryError):
                inventory_snapshot(actual, expected, ("pkg.main",), revision=REV)

    def test_import_aliases_and_unverified_members_are_explicit(self):
        files = (
            ("pkg/__init__.py", b""),
            ("pkg/main.py", b"import pkg.helper as h\nfrom .helper import f as renamed\nfrom . import absent\n"),
            ("pkg/helper.py", b"def f(): pass\n"),
        )
        result = inspect(files)
        bindings = [entry["bindings"] for entry in result["imports"]]
        self.assertIn([["pkg.helper", "h"]], bindings)
        self.assertIn([["f", "renamed"]], bindings)
        self.assertIn([["absent", None]], bindings)
        self.assertIn("unverified_import_member", blockers(result))
        self.assertEqual(next(row for row in result["files"] if row["path"] == "pkg/main.py")["package_initializers"], ["pkg"])

    def test_encoding_blockers_keep_exact_full_file_spans(self):
        raw = b"# coding: latin-1\nname = '\xe9'\n"
        files = (*self.fixtures(), ("pkg/latin.py", raw), ("pkg/bom.py", b"\xef\xbb\xbfprint(1)\n"))
        result = inspect(files)
        for path, content in files[-2:]:
            error = next(item for item in result["blockers"] if item["path"] == path)
            self.assertEqual(error["code"], "unsupported_source_encoding")
            self.assertEqual(error["span"]["byte_start"], 0)
            self.assertEqual(error["span"]["byte_end"], len(content))
            self.assertEqual(error["span"]["sha256"], hashlib.sha256(content).hexdigest())

    def test_inventory_resource_caps_are_explicit(self):
        from blood_anything.project_inventory import MAX_FILES, MAX_FILE_BYTES, MAX_TOTAL_BYTES
        too_many = tuple((f"p{i}.py", hashlib.sha256(b"").hexdigest(), 0) for i in range(MAX_FILES + 1))
        oversized = (("too_big.py", "0"*64, MAX_FILE_BYTES + 1),)
        total = tuple((f"p{i}.py", "0"*64, MAX_FILE_BYTES) for i in range(MAX_TOTAL_BYTES//MAX_FILE_BYTES+1))
        for manifest in (too_many, oversized, total):
            with self.assertRaises(InventoryError):
                inventory_snapshot((), manifest, ("pkg.main",), revision=REV)
        deeply_nested = b"value = " + b"1+"*130 + b"1\n"
        result = inspect((*self.fixtures(), ("pkg/deep.py", deeply_nested)))
        self.assertIn("ast_budget", blockers(result))
        self.assertEqual(next(row for row in result["files"] if row["path"] == "pkg/deep.py")["parse_status"], "blocked")

    def test_multiline_decorators_include_opening_physical_at_lines(self):
        raw = (b'"""header"""\n@(\n    d\n)\n# separator\n@another\n'
               b'class A:\n    @(\n        matrix\n        @ other\n    )\n'
               b'    async def method(self):\n        pass\n'
               b'@simple\ndef last(): pass\n')
        result = inspect((self.fixtures()[0], ("pkg/main.py", raw)))
        spans = {d["name"]: d["span"] for d in result["declarations"]}
        self.assertEqual(raw[spans["A"]["byte_start"]:spans["A"]["byte_end"]],
                         raw[raw.index(b"@("):raw.index(b"@simple")])
        self.assertEqual(raw[spans["A.method"]["byte_start"]:spans["A.method"]["byte_end"]],
                         raw[raw.index(b"    @("):raw.index(b"@simple")])
        self.assertEqual(raw[spans["last"]["byte_start"]:spans["last"]["byte_end"]],
                         raw[raw.index(b"@simple"):])

    def test_root_selectors_are_syntactic_blocked_or_deferred(self):
        raw = b'class A:\n    def method(self): pass\ndef outer():\n    def inner(): pass\n'
        files = (self.fixtures()[0], ("pkg/main.py", raw), ("pkg/bad.py", b"def invalid(:\n"))
        roots = ("pkg.main", "pkg.main:A.method", "pkg.main:outer.inner",
                 "pkg.bad", "pkg.bad:invalid")
        result = inspect(files, roots)
        self.assertEqual({e["selector"]: e["status"] for e in result["entrypoints"]},
                         {"pkg.main": "syntax_found", "pkg.main:A.method": "syntax_found",
                          "pkg.main:outer.inner": "deferred", "pkg.bad": "blocked",
                          "pkg.bad:invalid": "blocked"})
        self.assertTrue({"deferred_entrypoint", "blocked_entrypoint"} <= blockers(result))
        self.assertFalse(result["migration_admitted"])

    def test_unresolved_local_import_retains_known_package_ancestors(self):
        files = (self.fixtures()[0],
                 ("pkg/main.py", b'import other.missing.child\nfrom .absent import x\n'
                                 b'def work():\n    import other.absent\n    import unknown.absent\n'),
                 ("other/__init__.py", b""),
                 ("other/missing/__init__.py", b""))
        result = inspect(files)
        imports = {e["requested"]: e for e in result["imports"]}
        self.assertEqual(imports["other.missing.child"]["resolution"], "unresolved_local")
        self.assertEqual(imports["other.missing.child"]["targets"], ["other", "other.missing"])
        self.assertEqual(imports["absent"]["targets"], ["pkg"])
        self.assertEqual(imports["other.absent"]["targets"], ["other"])
        self.assertEqual(imports["unknown.absent"]["targets"], [])
        self.assertEqual(graph(result, "initializer")["pkg.main"], {"pkg", "other", "other.missing"})
        self.assertEqual(graph(result, "deferred")["pkg.main"], {"other"})
        self.assertEqual(result["known_import_reachable"], ["other", "other.missing", "pkg", "pkg.main"])
        self.assertFalse(result["reachability_complete"])

    def test_same_line_span_hashes_bounded_per_immutable_source(self):
        import blood_anything.project_inventory as inventory
        from unittest.mock import patch
        raw = b"import external; " * 256 + b"\n"
        other = b"import different\n"
        files = (self.fixtures()[0], ("pkg/main.py", raw), ("pkg/other.py", other))
        hashed = 0
        original = inventory.digest

        def measured(payload):
            nonlocal hashed
            hashed += len(payload)
            return original(payload)

        with patch.object(inventory, "digest", measured):
            result = inspect(files)
        self.assertLess(hashed, 4 * len(raw) + 2000)
        spans = [row["span"] for row in result["imports"] if row["path"] == "pkg/main.py"]
        self.assertEqual(len(spans), 256)
        self.assertTrue(all(span == spans[0] for span in spans))
        self.assertEqual(len({id(span) for span in spans}), 256)
        self.assertEqual(spans[0]["sha256"], hashlib.sha256(raw).hexdigest())
        distinct = result["imports"][-1]["span"]
        self.assertEqual(distinct["sha256"], hashlib.sha256(other).hexdigest())
        changed = inspect((files[0], ("pkg/main.py", b"import replacement\n")))
        self.assertEqual(changed["imports"][0]["span"]["sha256"],
                         hashlib.sha256(b"import replacement\n").hexdigest())

    def test_report_row_caps_refuse_instead_of_truncating(self):
        import blood_anything.project_inventory as inventory
        from unittest.mock import patch
        for line, section in ((b"import pkg.helper\n", "imports"),
                              (b"raise RuntimeError('marker')\n", "blockers"),
                              (b"def f(): pass\n", "declarations")):
            with self.subTest(section=section):
                short = (self.fixtures()[0], ("pkg/main.py", line * 2), self.fixtures()[2])
                long = (short[0], ("pkg/main.py", line * 3), short[2])
                # The helper fixture contributes one declaration.
                cap = 3 if section == "declarations" else 2
                with patch.object(inventory, "MAX_REPORT_ROWS", cap, create=True):
                    self.assertEqual(len(inspect(short)[section]), cap)
                    with self.assertRaisesRegex(InventoryError, "report row cap"):
                        inspect(long)

    def test_report_exact_canonical_byte_cap_checks_unicode_framing(self):
        import json
        import blood_anything.project_inventory as inventory
        from unittest.mock import patch
        files = (self.fixtures()[0], ("pkg/main.py", "def café(): pass\n".encode("utf-8")))
        expected = inspect(files)
        wire = json.dumps(expected, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")
        with patch.object(inventory, "MAX_REPORT_BYTES", len(wire), create=True):
            self.assertEqual(inspect(files), expected)
        with patch.object(inventory, "MAX_REPORT_BYTES", len(wire) - 1, create=True):
            with self.assertRaisesRegex(InventoryError, "report byte cap"):
                inspect(files)

    def test_regular_tree_guard_rejects_bad_file_sets_symlinks_and_fifo(self):
        from pathlib import Path
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as work:
            base = Path(work)
            root = base / "root"
            (root / "pkg").mkdir(parents=True)
            raw = b"raise RuntimeError('never execute')\n"
            files = (("pkg/__init__.py", raw),)
            manifest = pins(files)
            target = root / "pkg/__init__.py"
            target.write_bytes(raw)
            self.assertEqual(read_regular_snapshot(root, manifest), files)
            result = inventory_tree(root, manifest, ("pkg",), revision=REV)
            self.assertTrue(result["regular_tree_verified"])
            self.assertFalse(result["source_executed"])
            self.assertFalse(result["migration_admitted"])
            self.assertIn("active_initializer", blockers(result))

            extra = root / "unexpected.txt"
            extra.write_bytes(b"unexpected")
            with self.assertRaises(InventoryError):
                read_regular_snapshot(root, manifest)
            extra.unlink()
            target.unlink()
            with self.assertRaises(InventoryError):
                read_regular_snapshot(root, manifest)
            target.write_bytes(raw)

            outside = base / "outside"
            outside.mkdir()
            outside_file = outside / "copy.py"
            outside_file.write_bytes(raw)
            root_link = base / "root-link"
            root_link.symlink_to(root, target_is_directory=True)
            with self.assertRaises(InventoryError):
                read_regular_snapshot(root_link, manifest)
            directory_link = root / "directory-link"
            directory_link.symlink_to(outside, target_is_directory=True)
            with self.assertRaises(InventoryError):
                read_regular_snapshot(root, manifest)
            directory_link.unlink()
            target.unlink()
            target.symlink_to(outside_file)
            with self.assertRaises(InventoryError):
                read_regular_snapshot(root, manifest)
            target.unlink()

            if hasattr(os, "mkfifo"):
                os.mkfifo(target)
                with self.assertRaises(InventoryError):
                    read_regular_snapshot(root, manifest)
                target.unlink()
            target.write_bytes(raw.replace(b"never", b"other"))
            self.assertEqual(target.stat().st_size, len(raw))
            with self.assertRaises(InventoryError):
                read_regular_snapshot(root, manifest)
