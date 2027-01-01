"""Bind a complete, immutable set of bounded TypeScript array modules.

There is no filesystem or package resolution here. Qualified ordinals come
from canonical path and source declaration order, never basename or input
ordering. Import and call graphs are checked separately.
"""
from dataclasses import dataclass
import re

from .data_ir import (Call, Function, I32, Let, MembershipFilter, Program, Ref,
                      StableDistinct, TsArrayDomain, VecConcat, VectorT, check_ts_array_project)
from .typescript_array_project_syntax import IDENT, MAX_SOURCE_BYTES, decode_ts_array_module_response, require

PATH = re.compile(r"(?:[A-Za-z0-9_-]+/)*[A-Za-z_][A-Za-z0-9_-]*\.ts", re.ASCII)
RESERVED = frozenset("""Array Set __proto__ arguments eval await break case catch class const continue debugger
default delete do else enum export extends false finally for function if implements import in instanceof
interface let new null package private protected public return static super switch this throw true try
typeof var void while with yield NaN Infinity undefined number readonly then""".split())
VEC = VectorT(I32)


@dataclass(frozen=True, slots=True)
class ProjectFile:
    path: str
    raw: bytes


@dataclass(frozen=True, slots=True)
class ModuleReceipt:
    path: str
    size: int
    sha256: str
    imports: tuple  # (target path, binding names, import statement span), in source order


@dataclass(frozen=True, slots=True)
class DeclarationReceipt:
    ordinal: int
    path: str
    name: str
    span: tuple
    exported: bool
    calls: tuple  # call references in source pre-order, not execution events


@dataclass(frozen=True, slots=True)
class ArrayProject:
    program: Program
    certificate: object
    modules: tuple
    declarations: tuple


def _identifier(name):
    return type(name) is str and IDENT.fullmatch(name) and name not in RESERVED


def _binding(record):
    name = record["text"]
    require(_identifier(name), "reserved or invalid array-project binding")
    return name


def _reach_all(graph, root, kind):
    done, visiting = set(), set()

    def visit(node):
        require(node not in visiting, "cyclic " + kind + " graph")
        if node in done:
            return
        visiting.add(node)
        for other in graph[node]:
            visit(other)
        visiting.remove(node)
        done.add(node)

    visit(root)
    require(len(done) == len(graph), "unreachable " + kind + " in captured closure")


def _signature(fn, scope):
    names = tuple(_binding(arg["name"]) for arg in fn["params"])
    require(1 <= len(names) <= 2 and len(set(names)) == len(names)
            and not scope.intersection(names), "invalid arity or shadowed parameter")
    typ = _binding(fn["type_parameter"]) if fn["type_parameter"] is not None else None
    type_keywords = frozenset("any asserts bigint boolean infer intrinsic is keyof never number object readonly satisfies string symbol undefined unique unknown void".split())
    require(typ is None or (typ not in type_keywords and typ not in scope and typ not in names),
            "reserved or shadowed type parameter")
    for term, expected in [(arg["type"], "readonly-array") for arg in fn["params"]] + [(fn["result"], "array")]:
        elem = term["element"]
        require(term["kind"] == expected and elem["kind"] == ("name" if typ else "number")
                and elem["text"] == (typ or "number"), "inconsistent array type or mutability")
    return names, typ


class Lower:
    def __init__(self, names, sigs, ordinal):
        self.scope = names
        self.sigs = sigs
        self.params, self.type_name = sigs[ordinal]
        self.slots = {name: Ref(i) for i, name in enumerate(self.params)}
        self.set_name = None
        self.used_set = False
        self.calls = []
        self.free = set(names) | set(self.params)
        if self.type_name is not None:
            self.free.add(self.type_name)

    def fresh_name(self, record):
        name = _binding(record)
        require(name not in self.free, "array-project does not admit shadowing")
        return name

    def vector(self, node):
        tag = node["tag"]
        if tag == "name":
            name = node["text"]
            require(name in self.slots, "not a bound immutable input vector")
            return self.slots[name]
        if tag == "call":
            name = node["callee"]["text"]
            require(name in self.scope, "unresolved project function")
            callee = self.scope[name]
            args, type_name = self.sigs[callee]
            require(len(args) == len(node["args"]), "project function arity mismatch")
            require(self.type_name is None or type_name is not None,
                    "generic array cannot be passed to a concrete number function")
            self.calls.append(callee)
            return Call(callee, tuple(self.vector(arg) for arg in node["args"]))
        require(tag == "member-call" and len(node["args"]) == 1, "unsupported array expression")
        receiver, member, arg = node["receiver"], node["member"]["text"], node["args"][0]
        if member == "from":
            require(receiver["tag"] == "name" and receiver["text"] == "Array",
                    "expected direct intrinsic Array.from")
            return StableDistinct(self.set_keys(arg))
        if member == "concat":
            return VecConcat(self.vector(receiver), self.vector(arg))
        require(member == "filter" and self.set_name is not None and not self.used_set,
                "filter requires a single lexical Set snapshot")
        value = self.vector(receiver)
        require(not self.used_set and arg["tag"] == "arrow", "Set snapshot must be used exactly once")
        param = self.fresh_name(arg["param"])
        pred = arg["body"]
        keep = pred["tag"] != "not"
        if not keep:
            pred = pred["value"]
        require(pred["tag"] == "member-call" and pred["member"]["text"] == "has"
                and pred["receiver"]["tag"] == "name" and pred["receiver"]["text"] == self.set_name
                and len(pred["args"]) == 1 and pred["args"][0]["tag"] == "name"
                and pred["args"][0]["text"] == param, "expected exact capturedSet.has(callbackParameter)")
        self.used_set = True
        return MembershipFilter(value, Ref(len(self.slots)), keep)

    def set_keys(self, node):
        require(node["tag"] == "new" and node["callee"]["text"] == "Set" and len(node["args"]) == 1,
                "expected direct intrinsic new Set(vector)")
        return self.vector(node["args"][0])

    def body(self, fn):
        statements = fn["body"]
        returned = statements[-1]["value"]
        if len(statements) == 1:
            return self.vector(returned)
        local = self.fresh_name(statements[0]["name"])
        keys = self.set_keys(statements[0]["init"])
        self.set_name = local
        self.free.add(local)
        require(returned["tag"] == "member-call" and returned["member"]["text"] == "filter",
                "a Set local must feed the terminal filter")
        body = self.vector(returned)
        require(self.used_set, "unused Set snapshot")
        return Let(keys, body)


def admit_ts_array_project(snapshots, responses, entry_path, selector, domain):
    """Return a static certificate, not an execution or a parity observation."""
    require(type(snapshots) is tuple and type(responses) is tuple
            and 1 <= len(snapshots) == len(responses) <= 16, "expected 1..16 paired module snapshots")
    require(type(domain) is TsArrayDomain and _identifier(selector), "expected array domain and named selector")
    files, pairs = {}, {}
    for file, reply in zip(snapshots, responses):
        require(type(file) is ProjectFile and type(file.path) is str and len(file.path) <= 255
                and PATH.fullmatch(file.path) and file.path not in files and type(file.raw) is bytes
                and 0 < len(file.raw) <= MAX_SOURCE_BYTES, "invalid, repeated or oversized module snapshot")
        files[file.path], pairs[file.path] = file, reply
    require(type(entry_path) is str and entry_path in files and len({p.lower() for p in files}) == len(files)
            and sum(len(f.raw) for f in files.values()) <= 16384, "invalid project identity or size")
    paths = sorted(files)
    mods = {p: decode_ts_array_module_response(pairs[p], files[p].raw) for p in paths}

    decls, local, exports, receipts, imports = [], {}, {}, [], {}
    for p in paths:
        mod = mods[p]
        names = local[p] = {}
        exported = {}
        for f in mod.functions:
            name = _binding(f["name"])
            require(len(decls) < 16 and name not in names, "excess or duplicate declaration")
            names[name] = len(decls)
            if f["exported"]:
                exported[name] = len(decls)
            decls.append((p, name, f))
        require(len(exported) == 1, "expected one named export per captured module")
        exports[p] = exported
    require(selector in exports[entry_path], "selector is not the selected module's export")
    root = exports[entry_path][selector]

    dependencies = {}
    for p in paths:
        linked, edges, metadata = {}, [], []
        for imp in mods[p].imports:
            target = p.rpartition("/")[0]
            target = (target + "/" if target else "") + imp["module"]["text"][2:]
            require(target in files and target not in edges, "missing or repeated sibling import")
            bindings = tuple(_binding(n) for n in imp["bindings"])
            require(bindings, "empty import is outside pure function closure")
            for name in bindings:
                require(name in exports[target] and name not in local[p] and name not in linked,
                        "unresolved, ambiguous or shadowed import")
                linked[name] = exports[target][name]
            edges.append(target)
            metadata.append((target, bindings, imp["span"]))
        imports[p], dependencies[p] = linked, tuple(edges)
        receipts.append(ModuleReceipt(p, len(files[p].raw), mods[p].digest, tuple(metadata)))
    _reach_all(dependencies, entry_path, "module")

    scopes = {p: {**local[p], **imports[p]} for p in paths}
    sigs = [_signature(fn, set(scopes[p])) for p, _, fn in decls]
    funcs, decl_receipts, calls = [], [], {}
    used_imports = {p: set() for p in paths}
    for ix, (p, name, fn) in enumerate(decls):
        lower = Lower(scopes[p], sigs, ix)
        body = lower.body(fn)
        funcs.append(Function((VEC,) * len(sigs[ix][0]), VEC, body))
        calls[ix] = tuple(lower.calls)
        used_imports[p].update(c for c in lower.calls if decls[c][0] != p)
        decl_receipts.append(DeclarationReceipt(ix, p, name, fn["span"], fn["exported"], calls[ix]))
    _reach_all(calls, root, "function")
    require(all(set(imports[p].values()) == used_imports[p] for p in paths), "unused dependency binding")
    program = Program(tuple(funcs), root)
    return ArrayProject(program, check_ts_array_project(program, domain), tuple(receipts), tuple(decl_receipts))
