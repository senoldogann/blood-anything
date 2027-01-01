"""Bind a complete, immutable set of bounded TypeScript array modules.

There is no filesystem or package resolution here. Qualified ordinals come
from canonical path and source declaration order, never basename or input
ordering. Import and call graphs are checked separately.
"""
from dataclasses import dataclass
import json
import re

from .data_ir import (BOOL, Call, Function, I32, IsEmpty, Let, MembershipFilter, Program, Ref,
                      StableDistinct, TsArrayCertificate, TsArrayDomain, VecConcat, VectorT,
                      _ts_array_domain, check_ts_array_project, type_schema)
from .typescript_array_project_syntax import (
    IDENT, MAX_SOURCE_BYTES, MODULE_V2, PROFILE_V2, decode_ts_array_module_response,
    decode_ts_array_module_response_v2, require,
)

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


def _signature_bindings(fn, scope):
    names = tuple(_binding(arg["name"]) for arg in fn["params"])
    require(1 <= len(names) <= 2 and len(set(names)) == len(names)
            and not scope.intersection(names), "invalid arity or shadowed parameter")
    typ = _binding(fn["type_parameter"]) if fn["type_parameter"] is not None else None
    type_keywords = frozenset("any asserts bigint boolean infer intrinsic is keyof never number object readonly satisfies string symbol undefined unique unknown void".split())
    require(typ is None or (typ not in type_keywords and typ not in scope and typ not in names),
            "reserved or shadowed type parameter")
    return names, typ


def _check_array_annotation(term, expected, typ):
    elem = term["element"]
    require(term["kind"] == expected and elem["kind"] == ("name" if typ else "number")
            and elem["text"] == (typ or "number"), "inconsistent array type or mutability")


def _signature(fn, scope):
    names, typ = _signature_bindings(fn, scope)
    for term, expected in [(arg["type"], "readonly-array") for arg in fn["params"]] + [(fn["result"], "array")]:
        _check_array_annotation(term, expected, typ)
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


@dataclass(frozen=True, slots=True)
class ImportReceiptV2:
    specifier: str
    literal_span: tuple
    statement_span: tuple
    target_path: str
    bindings: tuple


@dataclass(frozen=True, slots=True)
class ModuleReceiptV2:
    path: str
    size: int
    sha256: str
    imports: tuple


@dataclass(frozen=True, slots=True)
class ArrayProjectV2:
    program: Program
    certificate: TsArrayCertificate
    modules: tuple
    declarations: tuple
    project_root: str
    invocation: str
    result_schema: str  # immutable canonical JSON representation of the schema
    profile: str
    domain: TsArrayDomain


@dataclass(frozen=True, slots=True)
class _LinkedProject:
    paths: tuple
    declarations: tuple
    scopes: dict
    imports: dict
    modules: tuple
    root: int


def _capture(snapshots, responses, entry_path, selector, domain):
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
    return files, pairs


def _sibling_target(path, specifier):
    directory = path.rpartition("/")[0]
    return (directory + "/" if directory else "") + specifier[2:]


def _link(files, pairs, entry_path, selector, decode, resolve):
    paths = sorted(files)
    mods = {path: decode(pairs[path], files[path].raw) for path in paths}

    decls, local, exports, receipts, imports = [], {}, {}, [], {}
    for path in paths:
        mod = mods[path]
        names = local[path] = {}
        exported = {}
        for f in mod.functions:
            symbol = _binding(f["name"])
            require(len(decls) < 16 and symbol not in names, "excess or duplicate declaration")
            names[symbol] = len(decls)
            if f["exported"]:
                exported[symbol] = len(decls)
            decls.append((path, symbol, f))
        require(len(exported) == 1, "expected one named export per captured module")
        exports[path] = exported
    require(selector in exports[entry_path], "selector is not the selected module's export")
    root = exports[entry_path][selector]

    dependencies = {}
    for path in paths:
        linked, edges, metadata = {}, [], []
        for imp in mods[path].imports:
            module = imp["module"]
            target = resolve(path, module["text"])
            require(target in files and target not in edges, "missing or repeated sibling import")
            bindings = tuple(_binding(n) for n in imp["bindings"])
            require(bindings, "empty import is outside pure function closure")
            for symbol in bindings:
                require(symbol in exports[target] and symbol not in local[path] and symbol not in linked,
                        "unresolved, ambiguous or shadowed import")
                linked[symbol] = exports[target][symbol]
            edges.append(target)
            metadata.append(ImportReceiptV2(module["text"], module["span"], imp["span"], target, bindings))
        imports[path], dependencies[path] = linked, tuple(edges)
        receipts.append(ModuleReceiptV2(path, len(files[path].raw), mods[path].digest, tuple(metadata)))
    _reach_all(dependencies, entry_path, "module")
    scopes = {path: {**local[path], **imports[path]} for path in paths}
    return _LinkedProject(tuple(paths), tuple(decls), scopes, imports, tuple(receipts), root)


def _lower_project(graph, signatures, body_of):
    funcs, receipts, calls = [], [], {}
    used_imports = {path: set() for path in graph.paths}
    for ix, (path, symbol, fn) in enumerate(graph.declarations):
        lower = Lower(graph.scopes[path], signatures, ix)
        result, body = body_of(lower, fn, ix)
        funcs.append(Function((VEC,) * len(signatures[ix][0]), result, body))
        calls[ix] = tuple(lower.calls)
        used_imports[path].update(c for c in lower.calls if graph.declarations[c][0] != path)
        receipts.append(DeclarationReceipt(ix, path, symbol, fn["span"], fn["exported"], calls[ix]))
    _reach_all(calls, graph.root, "function")
    require(all(set(graph.imports[p].values()) == used_imports[p] for p in graph.paths),
            "unused dependency binding")
    return Program(tuple(funcs), graph.root), tuple(receipts)


def _vector_body(lower, fn, _ordinal):
    return VEC, lower.body(fn)


def admit_ts_array_project(snapshots, responses, entry_path, selector, domain):
    """Return a static certificate, not an execution or a parity observation."""
    files, pairs = _capture(snapshots, responses, entry_path, selector, domain)
    graph = _link(files, pairs, entry_path, selector, decode_ts_array_module_response, _sibling_target)
    signatures = [_signature(fn, set(graph.scopes[path])) for path, _, fn in graph.declarations]
    program, declarations = _lower_project(graph, signatures, _vector_body)
    # Keep the original public v1 receipt shape and ordering unchanged.
    modules = tuple(ModuleReceipt(m.path, m.size, m.sha256,
                                  tuple((i.target_path, i.bindings, i.statement_span) for i in m.imports))
                    for m in graph.modules)
    return ArrayProject(program, check_ts_array_project(program, domain), modules, declarations)


_ROOT = re.compile(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*", re.ASCII)


def _within_project(path, project_root):
    return not project_root or path.startswith(project_root + "/")


def _relative_target(path, specifier, project_root):
    """Resolve only captured path spellings; never open files or find packages."""
    require(len(specifier) <= 255 and MODULE_V2.fullmatch(specifier), "invalid relative import specifier")
    parts = path.split("/")[:-1]
    floor = len(project_root.split("/")) if project_root else 0
    if specifier.startswith("./"):
        remainder = specifier[2:]
    else:
        remainder = specifier
        while remainder.startswith("../"):
            require(len(parts) > floor, "relative import escapes captured project root")
            parts.pop()
            remainder = remainder[3:]
    target = "/".join([*parts, *remainder.split("/")])
    require(len(target) <= 255 and PATH.fullmatch(target) and _within_project(target, project_root),
            "invalid canonical captured module path")
    return target


@dataclass(frozen=True, slots=True)
class _SignatureV2:
    names: tuple
    type_name: str | None
    invocation: str
    result: object


def _signature_v2(fn, scope, ordinal, root):
    names, typ = _signature_bindings(fn, scope)
    rest = tuple(p["rest"] for p in fn["params"])
    has_rest = any(rest)
    is_bool = fn["result"]["kind"] == "boolean"
    if has_rest or is_bool:
        require(ordinal == root, "only the selected export may have rest parameters or boolean result")
    require(not (has_rest and is_bool), "combined rest and boolean profile is unsupported")
    require(not has_rest or rest == (False, True), "rest must be one final second parameter")
    for p in fn["params"]:
        _check_array_annotation(p["type"], "array" if p["rest"] else "readonly-array", typ)
    result = BOOL if is_bool else VEC
    if not is_bool:
        _check_array_annotation(fn["result"], "array", typ)
    return _SignatureV2(names, typ, "vector-rest-i32" if has_rest else "vectors", result)


def admit_ts_array_project_v2(snapshots, responses, project_root, entry_path, selector, domain):
    """Static v2 proof of a captured relative module closure and invocation ABI.

    The explicit project root is a canonical manifest directory (empty means
    manifest root). Paths are logical and case-sensitive, with full-path case
    collisions rejected. No filesystem, package resolution or execution occurs.
    """
    from .ts_array_project_v2_ir import check_ts_array_project_v2

    files, pairs = _capture(snapshots, responses, entry_path, selector, domain)
    domain = TsArrayDomain(*_ts_array_domain(domain))
    require(type(project_root) is str and len(project_root) <= 255
            and (not project_root or _ROOT.fullmatch(project_root)), "invalid explicit captured project root")
    require(all(_within_project(path, project_root) for path in files), "module outside captured project root")
    graph = _link(files, pairs, entry_path, selector, decode_ts_array_module_response_v2,
                  lambda path, specifier: _relative_target(path, specifier, project_root))
    sigs = [_signature_v2(fn, set(graph.scopes[path]), ordinal, graph.root)
            for ordinal, (path, _, fn) in enumerate(graph.declarations)]
    signatures = [(sig.names, sig.type_name) for sig in sigs]

    def body(lower, fn, ordinal):
        sig = sigs[ordinal]
        if sig.result is BOOL:
            statements = fn["body"]
            value = statements[-1]["value"]
            require(len(statements) == 1 and value["tag"] == "length-equal-zero",
                    "boolean root must directly test vector.length === 0")
            return BOOL, IsEmpty(lower.vector(value["receiver"]))
        return _vector_body(lower, fn, ordinal)

    program, declarations = _lower_project(graph, signatures, body)
    root_signature = sigs[graph.root]
    certificate = check_ts_array_project_v2(program, domain)
    schema = json.dumps(type_schema(root_signature.result), ensure_ascii=True, separators=(",", ":"))
    return ArrayProjectV2(program, certificate, graph.modules, declarations, project_root,
                          root_signature.invocation, schema, PROFILE_V2, domain)
