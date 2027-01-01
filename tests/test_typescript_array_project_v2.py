"""V2 independent neutral-receipt and binder tests; no TypeScript execution.

Authored fixture trees render exact token spans independently of the parser.
The pinned upstream-source integration tests separately exercise actual parser
receipts and source byte identities.
"""
import copy
import hashlib
import unittest

from blood_anything import data_ir as ir
from blood_anything import typescript_array_project as v1
from blood_anything import typescript_array_project_syntax as syntax
from blood_anything.frontend import FrontendUnavailable
from blood_anything.python_source import UnsupportedSource
from test_typescript_array_project_binding import (
    M, N, arrow, call, distinct, imp, immut, manual, method, name,
    newset, observe, ret, separated, stringify, ty,
)

PROFILE = "typescript/bounded-array-project/v2"
DOMAIN = ir.TsArrayDomain(2, 32, 9999)
REJECTED = (UnsupportedSource, FrontendUnavailable)


def p2(word, *, rest=False, readonly=True, typ="T"):
    return N("parameter", "..." if rest else "", M("name", name(word)), ": ",
             M("type", ty(typ, readonly)), rest=rest)


def zero_length(value):
    return N("length-equal-zero", M("receiver", value), ".", M("member", name("length")),
             " ", M("operator", N("operator", "===", text="===")), " ",
             M("zero", N("number", "0", text="0")))


def f2(symbol, params, value, *, result="array", exported=True, typ="T", local=None):
    parts = ["export " if exported else "", "function ", M("name", name(symbol))]
    if typ:
        parts += ["<", M("type_parameter", name(typ)), ">"]
    annotation = ty(typ or "number", False) if result == "array" else N("type", "boolean", kind="boolean")
    parts += ["(", *separated("params", params), "): ", M("result", annotation), " {\n  "]
    if local is not None:
        parts += [M("body[]", local), "\n\n  "]
    parts += [M("body[]", ret(value)), "\n}"]
    extra = {"type_parameter": None} if typ is None else {}
    return N("function", *parts, exported=exported, **extra)


def difference():
    has = method(name("keys"), "has", name("item"))
    return f2("difference", [p2("first"), p2("second")],
              method(name("first"), "filter", arrow("item", N("not", "!", M("value", has)), False)),
              local=immut("keys", newset(name("second"))))


def module(path, imports, functions, raw=None):
    source = raw if raw is not None else "\n".join(stringify(v) for v in [*imports, *functions]) + "\n"
    doc = manual(source, imports, functions)
    doc.update(schema_version=2, profile=PROFILE)
    return v1.ProjectFile(path, source.encode("ascii")), doc


def project(mods, root, export, domain=DOMAIN, project_root="src"):
    from blood_anything.typescript_array_project import admit_ts_array_project_v2

    return admit_ts_array_project_v2(
        tuple(f for f, _ in mods), tuple(observe(d) for _, d in mods),
        project_root, root, export, domain,
    )


def rest_root(specifier="./difference.ts", target="src/array/exclude.ts"):
    return module(target, [imp("difference", specifier)], [
        f2("exclude", [p2("array"), p2("values", rest=True, readonly=False)],
           call("difference", name("array"), name("values"))),
    ])


def bool_root(specifier="../array/difference.ts", target="src/array/subset.ts"):
    return module(target, [imp("difference", specifier)], [
        f2("subset", [p2("superset"), p2("items")],
           zero_length(call("difference", name("items"), name("superset"))),
           result="boolean"),
    ])


def helper(path="src/array/difference.ts"):
    return module(path, [], [difference()])
class V2BinderTests(unittest.TestCase):
    def test_rest_root_explicit_packed_vector_invocation_and_receipt(self):
        root = rest_root()
        mods = (root, helper())
        got = project(mods, root[0].path, "exclude")
        self.assertEqual(got, project(mods[::-1], root[0].path, "exclude"))
        self.assertEqual(got.profile, PROFILE)
        self.assertEqual(got.domain, DOMAIN)
        self.assertEqual(got.project_root, "src")
        self.assertEqual(got.invocation, "vector-rest-i32")
        self.assertEqual(got.result_schema, '{"vector":"i32"}')
        self.assertEqual(got.program.root, 1)
        self.assertEqual(got.program.functions[1].body, ir.Call(0, (ir.Ref(0), ir.Ref(1))))
        self.assertEqual(tuple(d.name for d in got.declarations), ("difference", "exclude"))
        imports = got.modules[1].imports
        self.assertEqual(len(imports), 1)
        i = imports[0]
        self.assertEqual(i.specifier, "./difference.ts")
        self.assertEqual(i.target_path, "src/array/difference.ts")
        self.assertEqual(i.bindings, ("difference",))
        self.assertEqual(root[0].raw[slice(*i.literal_span)], b"'./difference.ts'")
        self.assertEqual(root[0].raw[slice(*i.statement_span)], b"import { difference } from './difference.ts';")
        with self.assertRaises(UnsupportedSource):
            project(mods, root[0].path, "exclude", domain=ir.TsArrayDomain(1, 32, 9999))

    def test_receipt_domain_is_detached_from_caller_after_proof(self):
        from blood_anything.ts_array_project_v2_ir import check_ts_array_project_v2

        for root, selector in ((rest_root(), "exclude"), (bool_root(), "subset")):
            with self.subTest(selector=selector):
                domain = ir.TsArrayDomain(2, 32, 9999)
                declared = ir.TsArrayDomain(2, 32, 9999)
                got = project((root, helper()), root[0].path, selector, domain)
                certificate = got.certificate
                # A hostile direct caller can bypass dataclass freezing, but
                # changing its own object cannot alter returned proof metadata.
                object.__setattr__(domain, "max_vector_length", 1)
                object.__setattr__(domain, "max_arg_value", 1)
                self.assertEqual(got.domain, declared)
                self.assertIsNot(got.domain, domain)
                self.assertEqual(got.certificate, certificate)
                self.assertEqual(check_ts_array_project_v2(got.program, got.domain), certificate)
                self.assertNotEqual(check_ts_array_project_v2(got.program, domain), certificate)
                object.__setattr__(domain, "arg_count", True)
                with self.assertRaises(UnsupportedSource):
                    check_ts_array_project_v2(got.program, domain)
                self.assertEqual(got.domain, declared)
                self.assertEqual(check_ts_array_project_v2(got.program, got.domain), certificate)

    def test_exact_bool_root_has_tagged_schema_and_preserves_argument_order(self):
        root = bool_root()
        got = project((root, helper()), root[0].path, "subset")
        self.assertEqual(got.invocation, "vectors")
        self.assertEqual(got.result_schema, '"bool"')
        self.assertIs(got.program.functions[got.program.root].result, ir.BOOL)
        self.assertEqual(got.program.functions[1].body, ir.IsEmpty(ir.Call(0, (ir.Ref(1), ir.Ref(0)))))
        i = got.modules[1].imports[0]
        self.assertEqual((i.specifier, i.target_path), ("../array/difference.ts", "src/array/difference.ts"))
        self.assertEqual(root[0].raw[slice(*i.literal_span)], b"'../array/difference.ts'")
        from blood_anything.ts_array_project_v2_ir import predict_ts_array_project_v2
        # Asymmetric and duplicate cases catch mistakenly reversing superset/subset.
        self.assertIs(predict_ts_array_project_v2(got.program, DOMAIN, ("2", "1", "2", "2", "2", "2")), True)
        self.assertIs(predict_ts_array_project_v2(got.program, DOMAIN, ("1", "2", "2", "1", "2")), False)

    def test_version_envelopes_do_not_cross_admit(self):
        root = module("src/array/root.ts", [], [f2("root", [p2("a"), p2("b")], distinct(name("a")))])
        file, record = root
        old = copy.deepcopy(record)
        old["schema_version"] = 1
        old["profile"] = "typescript/bounded-array-project/v1"
        for p in old["functions"][0]["params"]:
            p.pop("rest")
        # Same admitted ordinary source yields the same old program/certificate,
        # but executing the wrong versioned decoder cannot establish admission.
        with self.assertRaises(FrontendUnavailable):
            syntax.decode_ts_array_module_response_v2(observe(old), file.raw)
        with self.assertRaises(FrontendUnavailable):
            syntax.decode_ts_array_module_response(observe(record), file.raw)
        result_v1 = v1.admit_ts_array_project((file,), (observe(old),), file.path, "root", DOMAIN)
        result_v2 = project((root,), file.path, "root")
        self.assertEqual(result_v1.program, result_v2.program)
        self.assertEqual(result_v1.certificate, result_v2.certificate)
        self.assertEqual(result_v1.modules, (v1.ModuleReceipt(file.path, len(file.raw),
                                                           hashlib.sha256(file.raw).hexdigest(), ()),))
        for new_root in (rest_root(), bool_root()):
            f, doc = new_root
            old = copy.deepcopy(doc)
            old["schema_version"] = 1
            old["profile"] = "typescript/bounded-array-project/v1"
            for p in old["functions"][0]["params"]:
                p.pop("rest")
            with self.assertRaises(REJECTED):
                syntax.decode_ts_array_module_response(observe(old), f.raw)

    def test_path_resolution_canonical_cross_directory_and_exact_boundary(self):
        cases = [
            ("../shared/difference.ts", "src/array/exclude.ts", "src/shared/difference.ts"),
            ("../../shared/difference.ts", "src/array/inner/exclude.ts", "src/shared/difference.ts"),
            ("./local/difference.ts", "src/array/exclude.ts", "src/array/local/difference.ts"),
            ("../array/difference.ts", "src/array/exclude.ts", "src/array/difference.ts"),
        ]
        for specifier, path, target in cases:
            with self.subTest(specifier=specifier):
                first = rest_root(specifier, path)
                got = project((first, helper(target)), path, "exclude")
                mod = next(m for m in got.modules if m.path == path)
                self.assertEqual(mod.imports[0].target_path, target)
        for invalid in ("../../array/difference.ts", ".././array/difference.ts", "./../difference.ts",
                        "../array//difference.ts", "../array/difference", "../array/difference.js",
                        "/src/array/difference.ts", "difference.ts", "../array/difference.ts?x",
                        "../array/difference%2ets", "./diff\\u0065rence.ts"):
            with self.subTest(specifier=invalid), self.assertRaises(REJECTED):
                first = rest_root(invalid)
                project((first, helper()), first[0].path, "exclude")
        first = rest_root("../array/difference.ts")
        with self.assertRaisesRegex(UnsupportedSource, "escapes"):
            project((first, helper()), first[0].path, "exclude", project_root="src/array")

    def test_path_identity_rejects_repeated_canonical_import_and_file_collisions(self):
        first = rest_root()
        for invalid in ("/src", "src/", "src//array", "src/../src", "SRC", "src2", None):
            with self.subTest(project_root=invalid), self.assertRaises(REJECTED):
                project((first, helper()), first[0].path, "exclude", project_root=invalid)
        with self.assertRaisesRegex(UnsupportedSource, "project identity"):
            project((first, helper(), helper("src/array/Difference.ts")), first[0].path, "exclude")
        first = module("src/array/root.ts", [imp("difference", "./difference.ts"),
                                             imp("difference", "../array/difference.ts")], [
            f2("root", [p2("a"), p2("b")], call("difference", name("a"), name("b"))),
        ])
        with self.assertRaisesRegex(UnsupportedSource, "repeated sibling"):
            project((first, helper()), first[0].path, "root")
        with self.assertRaises(REJECTED):
            project((rest_root(), helper("src2/array/difference.ts")), "src/array/exclude.ts", "exclude")

    def test_only_selected_root_may_be_rest_or_boolean_and_parameters_cannot_shadow(self):
        a,b = name("a"), name("b")
        invalid = [
            f2("root", [p2("a", rest=True, readonly=False)], distinct(a)),
            f2("root", [p2("a", rest=True, readonly=False), p2("b")], distinct(a)),
            f2("root", [p2("a", rest=True, readonly=False), p2("b", rest=True, readonly=False)], distinct(a)),
            f2("root", [p2("a"), p2("b", rest=True)], distinct(a)),
            f2("root", [p2("a"), p2("b", readonly=False)], distinct(a)),
            f2("root", [p2("a"), p2("a", rest=True, readonly=False)], distinct(a)),
            f2("root", [p2("a"), p2("Set", rest=True, readonly=False)], distinct(a)),
            f2("root", [p2("a"), p2("T", rest=True, readonly=False)], distinct(a)),
            f2("root", [p2("a"), p2("root", rest=True, readonly=False)], distinct(a)),
            f2("root", [p2("a"), p2("b", rest=True, readonly=False)], zero_length(a), result="boolean"),
            f2("root", [p2("a"), p2("b")], distinct(a), result="boolean"),
            f2("root", [p2("a"), p2("b")], zero_length(a)),
            f2("root", [p2("a"), p2("b")], zero_length(a), result="boolean",
               local=immut("keys", newset(b))),
            f2("root", [p2("a"), p2("b", rest=True, readonly=False)], call("root", a, b)),
        ]
        for fn in invalid:
            fixture = module("src/array/root.ts", [], [fn])
            with self.subTest(source=stringify(fn)), self.assertRaises(REJECTED):
                project((fixture,), fixture[0].path, "root")
        for imported in (rest_root(), bool_root()):
            selector = "exclude" if imported[0].path.endswith("exclude.ts") else "subset"
            entry = module("src/array/outer.ts", [imp(selector, "./"+selector+".ts")], [
                f2("outer", [p2("a"), p2("b")], call(selector, a, b)),
            ])
            with self.subTest(imported=selector), self.assertRaisesRegex(UnsupportedSource, "selected export"):
                project((entry, imported, helper()), entry[0].path, "outer")
        local_rest = f2("nested", [p2("a"), p2("b", rest=True, readonly=False)], distinct(a), exported=False)
        local_bool = f2("nested", [p2("a"), p2("b")], zero_length(a), result="boolean", exported=False)
        for local in (local_rest, local_bool):
            entry = module("src/array/root.ts", [], [
                f2("root", [p2("a"), p2("b")], call("nested", a, b)), local,
            ])
            with self.assertRaisesRegex(UnsupportedSource, "selected export"):
                project((entry,), entry[0].path, "root")

    def test_raw_rest_and_boolean_tokens_cannot_be_forged_in_protocol(self):
        roots = (rest_root(), bool_root())
        mutations = [
            (0, lambda s: s.replace("...values", "values")),
            (0, lambda s: s.replace("...values", "..values")),
            (0, lambda s: s.replace("difference(array, values)", "difference(array, ...values)")),
            (0, lambda s: s.replace("...values", "... values")),
            (1, lambda s: s.replace(".length === 0", ".length == 0")),
            (1, lambda s: s.replace(".length === 0", ".length !== 0")),
            (1, lambda s: s.replace(".length === 0", ".length === 1")),
            (1, lambda s: s.replace(".length === 0", ".length === -0")),
            (1, lambda s: s.replace(".length === 0", ".length === 0.0")),
            (1, lambda s: s.replace("return difference", "return\n difference")),
            (1, lambda s: s.replace("return difference", "return/*\n*/ difference")),
            (1, lambda s: s.replace(".length === 0", ".length === 0 || true")),
        ]
        for ix, mutate in mutations:
            f, doc = roots[ix]
            raw = mutate(f.raw.decode()).encode("ascii")
            self.assertNotEqual(raw, f.raw)
            forged = dict(doc, source_sha256=hashlib.sha256(raw).hexdigest(), source_bytes=len(raw))
            with self.subTest(raw=raw), self.assertRaises(REJECTED):
                syntax.decode_ts_array_module_response_v2(observe(forged), raw)
        for field, value in (("schema_version", 1), ("schema_version", True),
                             ("profile", "typescript/bounded-array-project/v1")):
            f, raw_doc = roots[0]
            with self.assertRaises(FrontendUnavailable):
                syntax.decode_ts_array_module_response_v2(observe(dict(raw_doc, **{field:value})), f.raw)
        f, raw_doc = roots[0]
        for rest in (False, 1, None):
            doc = copy.deepcopy(raw_doc)
            doc["functions"][0]["params"][1]["rest"] = rest
            with self.assertRaises(FrontendUnavailable):
                syntax.decode_ts_array_module_response_v2(observe(doc), f.raw)
        f, raw_doc = roots[1]
        for field in ("member", "operator", "zero"):
            for value in ("other", 0):
                doc = copy.deepcopy(raw_doc)
                doc["functions"][0]["body"][0]["value"][field]["text"] = value
                with self.assertRaises(FrontendUnavailable):
                    syntax.decode_ts_array_module_response_v2(observe(doc), f.raw)
            for span_start in (False, raw_doc["functions"][0]["body"][0]["value"][field]["span"][0] - 1):
                doc = copy.deepcopy(raw_doc)
                doc["functions"][0]["body"][0]["value"][field]["span"][0] = span_start
                with self.assertRaises(FrontendUnavailable):
                    syntax.decode_ts_array_module_response_v2(observe(doc), f.raw)

    def test_v2_raw_annotation_and_const_spelling_matches_versioned_sidecar(self):
        commented_type = N("type", "readonly /* note */ ",
                           M("element", N("element-type", "T", kind="name", text="T")),
                           "[]", kind="readonly-array")
        p = N("parameter", M("name", name("a")), ": ", M("type", commented_type), rest=False)
        with_comment = f2("root", [p, p2("b")], distinct(name("a")))
        bad_const = N("const", "const/* note */", M("name", name("keys")), " = ",
                      M("init", newset(name("b"))), ";")
        predicate = method(name("keys"), "has", name("item"))
        without_space = f2("root", [p2("a"), p2("b")],
                           method(name("a"), "filter", arrow("item", predicate, False)), local=bad_const)
        for fn in (with_comment, without_space):
            file, record = module("src/array/root.ts", [], [fn])
            with self.assertRaises(FrontendUnavailable):
                syntax.decode_ts_array_module_response_v2(observe(record), file.raw)
            # Do not silently tighten the historical v1 decoder.
            old = copy.deepcopy(record)
            old["schema_version"] = 1
            old["profile"] = "typescript/bounded-array-project/v1"
            for p in old["functions"][0]["params"]:
                p.pop("rest")
            self.assertEqual(syntax.decode_ts_array_module_response(observe(old), file.raw).digest,
                             hashlib.sha256(file.raw).hexdigest())

    def test_concrete_rest_and_manifest_root_empty_are_explicit(self):
        n = f2("concrete", [p2("a", typ="number"), p2("b", rest=True, readonly=False, typ="number")],
               distinct(name("a")), typ=None)
        file = module("concrete.ts", [], [n])
        got = project((file,), file[0].path, "concrete", project_root="")
        self.assertEqual(got.project_root, "")
        self.assertEqual(got.invocation, "vector-rest-i32")
        first = rest_root("./difference.ts", target="exclude.ts")
        self.assertEqual(project((first, helper("difference.ts")), "exclude.ts", "exclude", project_root="").invocation,
                         "vector-rest-i32")
        first = rest_root("../difference.ts", target="exclude.ts")
        with self.assertRaisesRegex(UnsupportedSource, "escapes"):
            project((first, helper("difference.ts")), "exclude.ts", "exclude", project_root="")
