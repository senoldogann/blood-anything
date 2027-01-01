"""Render declaration-only Blood 0.0.28 from a closed, audited layout graph."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

Obj = dict[str, Any]
PIN = "c3b7430d145ebedb7248e0b92a86780d14c8c211"
IDENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]{0,63}")
PRIMITIVES = {"int": "i64", "str": "str", "bool": "bool"}


class LayoutError(ValueError):
    """The graph cannot be represented by this static declaration profile."""


def require(ok: bool, why: str) -> None:
    if not ok:
        raise LayoutError(why)


def canonical(obj: object) -> bytes:
    return (json.dumps(obj, sort_keys=True, ensure_ascii=True, allow_nan=False,
                       separators=(",", ":")) + "\n").encode("ascii")


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def identifier(s: object) -> str:
    require(type(s) is str and bool(IDENT.fullmatch(s)), "invalid or oversized source identifier")
    return s


def qualified(s: object) -> str:
    require(type(s) is str and 1 < len(s) <= 255, "invalid qualified identity")
    parts = s.split(".")
    require(len(parts) >= 2, "expected module-qualified identity")
    for p in parts:
        identifier(p)
    return s


def type_name(identity: str) -> str:
    return "Py" + qualified(identity).rsplit(".", 1)[-1] + "_" + sha(identity.encode("ascii"))[:12]


def span_valid(span: object) -> bool:
    return (isinstance(span, dict) and type(span.get("start")) is int and
            type(span.get("end")) is int and 0 <= span["start"] < span["end"] and
            type(span.get("sha256")) is str and re.fullmatch(r"[a-f0-9]{64}", span["sha256"]) is not None)


class Graph:
    def __init__(self, layout: Obj):
        require(layout.get("format") == "static-python-layout-v1" and layout.get("runtime_verified") is False,
                "expected an unevaluated static-python-layout-v1 manifest")
        self.defs = layout.get("definitions")
        require(isinstance(self.defs, dict) and len(self.defs) <= 2048, "invalid source definition table")
        self.modules = {m["path"]: m for m in layout["modules"]}
        self.diagnostics = layout["diagnostics"]
        self.active: set[str] = set()
        self.symbols: dict[str, Obj] = {}
        self.target_names: set[str] = set()
        self.code: list[str] = []
        self.obligations: list[Obj] = []

    def wire_type(self, t: Obj, depth: int = 0) -> str:
        require(isinstance(t, dict) and depth <= 24, "invalid/deep field type")
        kind = t.get("kind")
        if kind in PRIMITIVES:
            return PRIMITIVES[kind]
        if kind == "ref":
            return self.visit(qualified(t.get("name")))
        if kind == "tuple-fixed":
            items = t["items"]
            require(isinstance(items, list) and 2 <= len(items) <= 32, "unsupported fixed tuple width")
            return "(" + ", ".join(self.wire_type(i, depth + 1) for i in items) + ")"
        if kind in {"tuple", "frozenset"}:
            item = t["item"]
            if kind == "frozenset":
                require(item.get("kind") in PRIMITIVES, "unproved key hash/equality for frozen set")
            name = "std.Vec" if kind == "tuple" else "std.Set"
            return name + "<" + self.wire_type(item, depth + 1) + ">"
        if kind == "mapping":
            require(t["key"].get("kind") in PRIMITIVES, "unproved key hash/equality for mapping")
            k = self.wire_type(t["key"], depth + 1)
            v = self.wire_type(t["value"], depth + 1)
            return f"std.Map<{k}, {v}>"
        if kind == "union":
            items = t["items"]
            require(isinstance(items, list) and len(items) == 2, "non-optional field union")
            non_null = [i for i in items if i != {"kind": "none"}]
            require(len(non_null) == 1, "only an option union is supported as a field")
            return "std.Option<" + self.wire_type(non_null[0], depth + 1) + ">"
        raise LayoutError(f"unavailable native field representation: {kind!r}")

    def record(self, q: str, d: Obj, base: Obj) -> str:
        seen = set()
        fields = []
        for f in d["fields"]:
            n = identifier(f["name"])
            require(n not in seen, "duplicate record field")
            require(f["default"] == {"kind": "required"}, "native default semantics not available")
            seen.add(n)
            fields.append({"source": n, "target": "f_" + n, "type": self.wire_type(f["type"])})
        base["fields"] = fields
        deferred = d["deferred_methods"]
        require(deferred in ([], ["__post_init__"]), "unhandled source method")
        if deferred:
            method = q + ".__post_init__"
            found = [i for i in self.diagnostics if i["code"] == "constructor-body-deferred"
                     and i["scope"] == method and i["path"] == d["path"]]
            require(len(found) == 1 and span_valid(found[0]["span"]), "unbound constructor obligation")
            self.obligations.append({"kind": "constructor-precondition", "method": method,
                                     "class_sha256": d["span"]["sha256"],
                                     "method_sha256": found[0]["span"]["sha256"]})
        if not fields:
            return f"pub struct {base['target']} {{}}"
        lines = [f"    {v['target']}: {v['type']}," for v in fields]
        return f"pub struct {base['target']} {{\n" + "\n".join(lines) + "\n}"

    def enum(self, d: Obj, base: Obj) -> str:
        alternatives = []
        seen_names, seen_values = set(), set()
        for m in d["members"]:
            n = identifier(m["name"])
            literal = m["value"]
            k, val = literal["kind"], literal["value"]
            require(k == "str" and type(val) is str or k == "int" and type(val) is int,
                    "enum member must have a literal string or integer tag")
            require(n not in seen_names and (k, val) not in seen_values, "duplicate enum tag")
            seen_names.add(n)
            seen_values.add((k, val))
            alternatives.append({"source": n, "target": "V_" + n, "wire_literal": literal})
        require(bool(alternatives), "enum has no alternatives")
        base["variants"] = alternatives
        return ("@derive(Copy, Eq)\n" + f"pub enum {base['target']} {{\n" +
                "\n".join("    " + v["target"] + "," for v in alternatives) + "\n}")

    def tagged_alias(self, d: Obj, base: Obj) -> str:
        target = d["target"]
        require(target["kind"] == "union" and 2 <= len(target["items"]) <= 64,
                "native alias requires a closed union of nominal record types")
        seen, alternatives, lines = set(), [], []
        for item in target["items"]:
            require(item.get("kind") == "ref", "union alternative lacks nominal identity")
            source = qualified(item.get("name"))
            require(source not in seen, "duplicate source identity in tagged union")
            seen.add(source)
            target_type = self.visit(source)
            record = self.symbols[source]
            require(record["kind"] == "record", "only frozen-record alternatives are admitted")
            tag = "V_" + target_type
            payload = "data" if record["fields"] else None
            alternatives.append({"source": source, "target": tag, "payload_field": payload})
            lines.append("    " + tag + (" { data: " + target_type + " }" if payload else "") + ",")
        base["variants"] = alternatives
        return f"pub enum {base['target']} {{\n" + "\n".join(lines) + "\n}"

    def visit(self, q: str) -> str:
        if q in self.symbols:
            return self.symbols[q]["target"]
        require(q not in self.active and len(self.active) < 64, "recursive or excessive nominal graph")
        require(q in self.defs, "unresolved layout for " + q)
        self.active.add(q)
        d = self.defs[q]
        require(d["name"] == q and span_valid(d["span"]), "layout identity or source span mismatch")
        module = self.modules.get(d["path"])
        require(module is not None and not module.get("eager_initialization_quarantined", False),
                "definition supplied by quarantined/unknown module")
        module_name, _, local = q.rpartition(".")
        require(module["name"] == module_name, "declaration does not belong to named module")
        occurrences = [s for s in module["statements"] if s["status"] == "layout" and
                       s["names"] == [local] and s["span"] == d["span"]]
        require(len(occurrences) == 1, "declaration does not match an inventoried source span")
        dst = type_name(q)
        kind = d["kind"]
        base = {"target": dst, "kind": kind, "source_span_sha256": d["span"]["sha256"]}
        if kind == "record":
            text = self.record(q, d, base)
        elif kind == "enum":
            text = self.enum(d, base)
        elif kind == "alias":
            text = self.tagged_alias(d, base)
        else:
            raise LayoutError("unsupported nominal kind")
        require(dst not in self.target_names, "native type-name collision")
        self.target_names.add(dst)
        self.code.append(text)
        self.symbols[q] = base
        self.active.remove(q)
        return dst


def render(layout: Obj, roots: list[str]) -> tuple[str, Obj]:
    """Return UTF-8 declaration source and its static ABI. No executable is produced."""
    require(isinstance(roots, list) and 1 <= len(roots) <= 64, "choose a bounded list of explicit roots")
    roots = sorted(qualified(r) for r in roots)
    require(len(roots) == len(set(roots)), "duplicate root")
    graph = Graph(layout)
    try:
        for q in roots:
            graph.visit(q)
    except (KeyError, TypeError, AttributeError) as err:
        raise LayoutError("malformed type table or descriptor") from err
    text = "namespace migrant.layout\n\n" + "\n\n".join(graph.code) + "\n"
    abi = {"format": "static-blood-layout-v1", "blood_commit": PIN, "compiled": False,
           "runtime_verified": False, "functions_lowered": False, "roots": roots,
           "symbols": dict(sorted(graph.symbols.items())), "obligations": graph.obligations,
           "layout_sha256": sha(canonical(layout)), "blood_sha256": sha(text.encode()),
           "assumptions": [
               "signed i64 inputs and intermediate arithmetic must be proven in-domain",
               "records/tuples/sets/maps represent owned data only; source identity and mutation are unsupported",
               "integer/string/boolean key equality, collection invariants and ignored unordered iteration require verification",
               "source constructor checks, enum literal decoding and ordered nominal union injection require verification",
               "reachable source initializers, function bodies, compiler execution, and independent native comparisons are unverified",
           ]}
    return text, abi


def render_reviewed(layout: Obj, roots: list[str], *, expected_layout_sha256: str) -> tuple[str, Obj]:
    """Bind the entire candidate (including fields) to a separately reviewed manifest."""
    require(isinstance(expected_layout_sha256, str) and
            re.fullmatch(r"[a-f0-9]{64}", expected_layout_sha256) is not None, "invalid review hash")
    require(sha(canonical(layout)) == expected_layout_sha256, "layout digest differs from reviewed input")
    return render(layout, roots)
