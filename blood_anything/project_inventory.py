"""Static Python source-tree inventory. Never imports or executes input."""
from collections import defaultdict
from hashlib import sha256
import ast
import io
import json
import keyword
import os
from pathlib import Path
import re
import stat
import tokenize
import warnings

MAX_FILES = 1024
MAX_ENTRIES = 4096
MAX_FILE_BYTES = 256 * 1024
MAX_TOTAL_BYTES = 16 * 1024 * 1024
MAX_AST_NODES = 100_000
MAX_AST_TOTAL = 500_000
MAX_AST_DEPTH = 128
MAX_REPORT_ROWS = 50_000  # Per declaration, import, or blocker section.
MAX_REPORT_BYTES = 32 * 1024 * 1024  # Exact compact ASCII JSON.
_HEX = re.compile(r"[0-9a-f]{64}")
_REVISION = re.compile(r"[0-9a-f]{40}")


class InventoryError(ValueError):
    pass


def need(condition, reason):
    if not condition:
        raise InventoryError(reason)


def digest(raw):
    return sha256(raw).hexdigest()


def add_report_row(rows, record):
    need(len(rows) < MAX_REPORT_ROWS, "report row cap exceeded")
    rows.append(record)


def bounded_report(result):
    size = 0
    encoder = json.JSONEncoder(ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    for chunk in encoder.iterencode(result):
        size += len(chunk)  # The canonical representation is ASCII.
        need(size <= MAX_REPORT_BYTES, "report byte cap exceeded")
    return result


def valid_path(path):
    return (type(path) is str and 0 < len(path) <= 512 and path.isascii()
            and all(33 <= ord(c) <= 126 for c in path)
            and "\\" not in path and ":" not in path
            and all(part not in ("", ".", "..") for part in path.split("/")))


def checked_pins(pins):
    need(type(pins) is tuple and 1 <= len(pins) <= MAX_FILES, "invalid manifest file count")
    result = {}
    total = 0
    for row in pins:
        need(type(row) is tuple and len(row) == 3, "invalid file pin")
        path, checksum, size = row
        need(valid_path(path) and path not in result, "invalid or duplicate manifest path")
        need(type(checksum) is str and _HEX.fullmatch(checksum) is not None
             and type(size) is int and 0 <= size <= MAX_FILE_BYTES, "invalid file identity or size")
        result[path] = (checksum, size)
        total += size
        need(total <= MAX_TOTAL_BYTES, "snapshot exceeds total byte cap")
    return result


def checked_snapshot(files, pins):
    expected = checked_pins(pins)
    need(type(files) is tuple and len(files) == len(expected), "snapshot file count differs from manifest")
    captured = {}
    for row in files:
        need(type(row) is tuple and len(row) == 2, "invalid captured file")
        path, raw = row
        need(valid_path(path) and path not in captured and path in expected,
             "unexpected or duplicate captured path")
        need(type(raw) is bytes and len(raw) == expected[path][1]
             and digest(raw) == expected[path][0], "captured file identity differs from manifest")
        captured[path] = raw
    need(captured.keys() == expected.keys(), "snapshot missing expected file")
    return captured, expected


def read_regular_snapshot(root, pins):
    """Read only a trusted quiescent regular tree; no hostile-write sandbox claim."""
    expected = checked_pins(pins)
    root = Path(root)
    try:
        initial = root.lstat()
        need(stat.S_ISDIR(initial.st_mode), "source root is not a regular directory")
        actual = set()
        entries = 0
        def walk_error(error):
            raise InventoryError("cannot inspect source tree") from error
        for folder, dirs, names in os.walk(root, followlinks=False, onerror=walk_error):
            for name in dirs + names:
                entries += 1
                need(entries <= MAX_ENTRIES, "source tree exceeds directory/file entry cap")
                path = Path(folder) / name
                rel = path.relative_to(root).as_posix()
                need(valid_path(rel), "invalid source tree path")
                info = path.lstat()
                need(not stat.S_ISLNK(info.st_mode), "source tree contains a symlink")
                if stat.S_ISDIR(info.st_mode):
                    continue
                need(stat.S_ISREG(info.st_mode), "source tree contains a special file")
                need(rel in expected, "source tree contains an unexpected file")
                actual.add(rel)
        need(actual == set(expected), "source tree files differ from manifest")
        result = []
        for rel in sorted(actual):
            path = root.joinpath(*rel.split("/"))
            before = path.lstat()
            need(stat.S_ISREG(before.st_mode), "source entry is no longer regular")
            fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                need(stat.S_ISREG(info.st_mode) and (info.st_dev, info.st_ino) == (before.st_dev, before.st_ino),
                     "source entry changed before read")
                need(info.st_size == expected[rel][1], "source file size differs from manifest")
                raw = stream.read(expected[rel][1] + 1)
            after = path.lstat()
            need((after.st_dev, after.st_ino, after.st_size) == (info.st_dev, info.st_ino, info.st_size),
                 "source entry changed during read")
            result.append((rel, raw))
        after_root = root.lstat()
        need((after_root.st_dev, after_root.st_ino) == (initial.st_dev, initial.st_ino),
             "source root changed during read")
        checked_snapshot(tuple(result), pins)
        return tuple(result)
    except OSError as error:
        raise InventoryError("cannot read complete regular source tree") from error


def module_name(path):
    parts = path[:-3].split("/")
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts) if parts and all(p.isidentifier() and not keyword.iskeyword(p) for p in parts) else None


def ancestors(name):
    parts = name.split(".")
    return [".".join(parts[:i]) for i in range(1, len(parts))]


def offsets(raw):
    result = [0] + [i + 1 for i, byte in enumerate(raw) if byte == 10]
    if result[-1] != len(raw):
        result.append(len(raw))
    return result


def full_span(raw):
    return {"start_line": 1, "end_line": max(1, len(offsets(raw)) - 1), "byte_start": 0,
            "byte_end": len(raw), "sha256": digest(raw)}


def decorator_starts(text):
    """First physical @ line of each logical decorator group."""
    result = {}
    first, at_start = None, True
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type in (tokenize.NL, tokenize.COMMENT):
            continue
        if token.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT):
            at_start = True
        elif at_start:
            at_start = False
            if token.string == "@":
                if first is None:
                    first = token.start[0]
            else:
                if first is not None and token.string in ("def", "class", "async"):
                    result[token.start[0]] = first
                first = None
    return result


def physical_span(raw, lines, decorators, cache, node):
    start = decorators[node.lineno] if getattr(node, "decorator_list", ()) else node.lineno
    end = node.end_lineno
    key = start, end
    if key not in cache:
        begin, finish = lines[start - 1], lines[end]
        cache[key] = {"start_line": start, "end_line": end, "byte_start": begin, "byte_end": finish,
                      "sha256": digest(raw[begin:finish])}
    return cache[key].copy()


def cycle_components(graph):
    """Deterministic iterative Kosaraju; include self loops."""
    seen, order = set(), []
    for root in sorted(graph):
        pending = [(root, False)]
        while pending:
            node, closing = pending.pop()
            if closing:
                order.append(node)
            elif node not in seen:
                seen.add(node)
                pending.append((node, True))
                pending.extend((n, False) for n in sorted(graph[node], reverse=True))
    reverse = {name: set() for name in graph}
    for owner, edges in graph.items():
        for target in edges:
            reverse[target].add(owner)
    seen, result = set(), []
    for root in reversed(order):
        if root in seen:
            continue
        members, pending = [], [root]
        seen.add(root)
        while pending:
            node = pending.pop()
            members.append(node)
            for target in sorted(reverse[node], reverse=True):
                if target not in seen:
                    seen.add(target)
                    pending.append(target)
        if len(members) > 1 or root in graph[root]:
            result.append(sorted(members))
    return sorted(result)


class Scan(ast.NodeVisitor):
    def __init__(self, path, module, raw, decorators, declarations, imports, blockers):
        self.path, self.module, self.raw, self.lines = path, module, raw, offsets(raw)
        self.decorators = decorators
        self.span_cache = {}  # One immutable source snapshot, never shared across scans.
        self.declarations, self.imports, self.blockers = declarations, imports, blockers
        self.owner, self.phase, self.conditional = "", "initializer", False

    def span(self, node):
        return physical_span(self.raw, self.lines, self.decorators, self.span_cache, node)

    def hazard(self, code, node):
        add_report_row(self.blockers, {"code": code, "path": self.path, "module": self.module, "span": self.span(node)})

    def declaration(self, node, kind):
        name = f"{self.owner}.{node.name}" if self.owner else node.name
        add_report_row(self.declarations, {"module": self.module, "path": self.path, "name": name,
                                  "kind": kind, "phase": self.phase, "span": self.span(node)})
        return name

    def visit(self, node):
        if self.phase == "initializer" and isinstance(node, ast.stmt):
            ordinary = isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef,
                                         ast.ClassDef, ast.Pass))
            constant = isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
            metadata = (isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
                        and all(isinstance(t, ast.Name) for t in node.targets))
            if not (ordinary or constant or metadata):
                self.hazard("active_initializer", node)
        return super().visit(node)

    def generic_visit(self, node):
        old = self.conditional
        if isinstance(node, (ast.If, ast.Try, ast.TryStar, ast.For, ast.AsyncFor, ast.While,
                             ast.With, ast.AsyncWith, ast.Match)):
            self.conditional = True
        try:
            super().generic_visit(node)
        finally:
            self.conditional = old

    def visit_FunctionDef(self, node):
        name = self.declaration(node, "async_function" if isinstance(node, ast.AsyncFunctionDef) else "function")
        args = node.args
        if (node.decorator_list or node.returns is not None or node.type_params or args.defaults
                or any(x is not None for x in args.kw_defaults)
                or any(a.annotation is not None for a in (*args.posonlyargs, *args.args, *args.kwonlyargs,
                     *((args.vararg,) if args.vararg else ()), *((args.kwarg,) if args.kwarg else ())))):
            self.hazard("definition_time_expression", node)
        # Inspect header expressions in their existing execution context.
        for child in ast.iter_child_nodes(node):
            if child not in node.body:
                self.visit(child)
        old_owner, old_phase = self.owner, self.phase
        self.owner, self.phase = name, "deferred"
        try:
            for stmt in node.body:
                self.visit(stmt)
        finally:
            self.owner, self.phase = old_owner, old_phase

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):
        name = self.declaration(node, "class")
        self.hazard("class_initializer", node)
        for child in ast.iter_child_nodes(node):
            if child not in node.body:
                self.visit(child)
        old = self.owner
        self.owner = name
        try:
            for stmt in node.body:
                self.visit(stmt)
        finally:
            self.owner = old

    def add_import(self, node, requested, level, members, bindings):
        add_report_row(self.imports, {"module": self.module, "path": self.path, "owner": self.owner or None,
                             "phase": self.phase, "conditional": self.conditional, "requested": requested,
                             "level": level, "members": members, "bindings": bindings, "span": self.span(node)})

    def visit_Import(self, node):
        for alias in node.names:
            self.add_import(node, alias.name, 0, [], [[alias.name, alias.asname]])

    def visit_ImportFrom(self, node):
        self.add_import(node, node.module or "", node.level, [a.name for a in node.names],
                        [[a.name, a.asname] for a in node.names])

    def visit_Call(self, node):
        f = node.func
        if ((isinstance(f, ast.Name) and f.id == "__import__")
                or (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name)
                    and (f.value.id, f.attr) in (("importlib", "import_module"), ("builtins", "__import__")))):
            self.hazard("dynamic_import", node)
        self.generic_visit(node)


def resolve_import(entry, module_paths, package_paths, initializer, deferred, blockers):
    source, requested, level, members = (entry[key] for key in ("module", "requested", "level", "members"))
    def flag(code):
        add_report_row(blockers, {"code": code, "path": entry["path"], "module": source, "span": entry["span"]})
    entry["targets"] = []
    if "*" in members:
        flag("wildcard_import")
    if requested == "__future__" and level == 0:
        entry["resolution"] = "future_directive"
        return
    if level:
        package = source if entry["path"].endswith("/__init__.py") else source.rpartition(".")[0]
        parts = package.split(".") if package else []
        if level > len(parts):
            entry["resolution"] = "unresolved_local"
            flag("unresolved_local_import")
            return
        base = ".".join(parts[:len(parts) - level + 1] + ([requested] if requested else []))
    else:
        base = requested
    if base not in module_paths:
        local = level > 0 or base.split(".")[0] in {name.split(".")[0] for name in module_paths}
        entry["resolution"] = "unresolved_local" if local else "external_dependency"
        flag("unresolved_local_import" if local else "external_dependency")
        if local:
            # Resolving the missing descendant may involve these package
            # initializers; the import itself remains unresolved.
            entry["targets"] = sorted(a for a in ancestors(base) if a in package_paths and a != source)
            (initializer if entry["phase"] == "initializer" else deferred)[source].update(entry["targets"])
        return
    targets = {base}
    # A member of a package may be a binding or a child module. Record both
    # candidates rather than silently selecting Python's import result.
    targets.update(f"{base}.{member}" for member in members if f"{base}.{member}" in module_paths)
    for target in tuple(targets):
        targets.update(a for a in ancestors(target) if a in package_paths and a != source)
    if base == source and level and members:
        targets.discard(source)  # importing a child of the initializing package is not its own edge
    entry["targets"] = sorted(targets)
    ambiguous = any(len(module_paths[t]) != 1 for t in targets)
    entry["resolution"] = "ambiguous_local" if ambiguous else "local_member_unverified" if members else "local_module"
    if ambiguous:
        flag("ambiguous_local_import")
    if members:
        flag("unverified_import_member")
    (initializer if entry["phase"] == "initializer" else deferred)[source].update(targets)


def inventory_snapshot(files, pins, entrypoints, *, revision):
    """Inventory supplied pinned bytes; no claim that they came from regular OS files."""
    need(type(revision) is str and _REVISION.fullmatch(revision) is not None, "invalid declared revision")
    need(type(entrypoints) is tuple and bool(entrypoints) and len(entrypoints) <= 64
         and all(type(e) is str and 0 < len(e) <= 256 and e.isascii() for e in entrypoints)
         and len(set(entrypoints)) == len(entrypoints), "invalid root selectors")
    captured, expected = checked_snapshot(files, pins)
    declarations, imports, blockers, records = [], [], [], []
    module_paths = defaultdict(list)
    package_paths = set()
    for path in sorted(captured):
        raw = captured[path]
        module = module_name(path) if path.endswith(".py") else None
        row = {"path": path, "sha256": expected[path][0], "bytes": len(raw), "module": module,
               "kind": "python" if path.endswith(".py") else "asset", "parse_status": "not_python",
               "package_initializers": [], "span": full_span(raw)}
        records.append(row)
        if module:
            module_paths[module].append(path)
            if path.endswith("/__init__.py"):
                package_paths.add(module)
        elif row["kind"] == "python":
            row["parse_status"] = "blocked"
            add_report_row(blockers, {"code": "invalid_module_path", "path": path, "module": None, "span": None})
    for module, paths in sorted(module_paths.items()):
        if len(paths) != 1:
            add_report_row(blockers, {"code": "ambiguous_module", "path": paths[0], "module": module, "span": None})
        if any(a not in package_paths for a in ancestors(module)):
            add_report_row(blockers, {"code": "namespace_package", "path": paths[0], "module": module, "span": None})
    total_nodes = 0
    for row in records:
        module, path = row["module"], row["path"]
        if module is None:
            continue
        row["package_initializers"] = [a for a in ancestors(module) if a in package_paths]
        raw = captured[path]
        error = "ast_budget" if total_nodes >= MAX_AST_TOTAL else None
        if error is None:
            try:
                encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
                if encoding != "utf-8" or b"\r" in raw:
                    error = "unsupported_source_encoding"
                else:
                    text = raw.decode("utf-8")
            except (UnicodeError, LookupError, SyntaxError):
                error = "unsupported_source_encoding"
        if error is None:
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("error")
                    tree = ast.parse(text, feature_version=(3, 12), type_comments=True)
            except (SyntaxError, ValueError, RecursionError, Warning):
                error = "syntax_error"
        decorators = {}
        if error is None:
            decorated = set()
            count, pending = 0, [(tree, 1)]
            while pending:
                node, depth = pending.pop()
                count += 1
                if count > MAX_AST_NODES or depth > MAX_AST_DEPTH or total_nodes + count > MAX_AST_TOTAL:
                    error = "ast_budget"
                    break
                if getattr(node, "decorator_list", ()):
                    decorated.add(node.lineno)
                pending.extend((child, depth + 1) for child in ast.iter_child_nodes(node))
            total_nodes += count
            if error is None and decorated:
                try:
                    decorators = decorator_starts(text)
                    if decorators.keys() != decorated:
                        error = "decorator_span_unresolved"
                except (tokenize.TokenError, SyntaxError, UnicodeError):
                    error = "decorator_span_unresolved"
        if error:
            row["parse_status"] = "blocked"
            add_report_row(blockers, {"code": error, "path": path, "module": module, "span": row["span"]})
        else:
            row["parse_status"] = "parsed"
            Scan(path, module, raw, decorators, declarations, imports, blockers).visit(tree)
    initializer = {name: set() for name in module_paths}
    deferred = {name: set() for name in module_paths}
    for entry in imports:
        resolve_import(entry, module_paths, package_paths, initializer, deferred, blockers)
    unconditional = {name: set() for name in initializer}
    for entry in imports:
        if entry["phase"] == "initializer" and not entry["conditional"]:
            unconditional[entry["module"]].update(entry["targets"])
    combined = {name: initializer[name] | deferred[name] for name in initializer}
    cycles = {"initializer": cycle_components(unconditional),
              "possible_initializer": cycle_components(initializer), "deferred": cycle_components(deferred),
              "combined": cycle_components(combined)}
    for cycle in cycles["initializer"]:
        add_report_row(blockers, {"code": "initializer_cycle", "path": None, "module": cycle[0], "span": None})
    for cycle in cycles["possible_initializer"]:
        if cycle not in cycles["initializer"]:
            add_report_row(blockers, {"code": "possible_initializer_cycle", "path": None, "module": cycle[0], "span": None})
    roots, found = [], set()
    parsed_modules = {row["module"] for row in records if row["parse_status"] == "parsed"}
    # A selector identifies a syntactic module/declaration only, not a
    # callable, exported, runtime-initialized attribute or migration verdict.
    for selector in sorted(entrypoints):
        module, sep, qualname = selector.partition(":")
        matching = [d for d in declarations if d["module"] == module and d["name"] == qualname] if sep else []
        if module not in module_paths:
            status = "missing"
        elif len(module_paths[module]) != 1:
            status = "ambiguous"
        elif module not in parsed_modules:
            status = "blocked"
        elif not sep:
            status = "syntax_found"
        elif len(matching) != 1:
            status = "ambiguous" if matching else "missing"
        else:
            status = "deferred" if matching[0]["phase"] == "deferred" else "syntax_found"
        roots.append({"selector": selector, "status": status, "module": module})
        if status != "syntax_found":
            add_report_row(blockers, {"code": status + "_entrypoint", "path": None, "module": module, "span": None})
        if module in combined:
            found.add(module)
            found.update(a for a in ancestors(module) if a in combined)
    reachable, pending = set(), sorted(found)
    while pending:
        module = pending.pop()
        if module not in reachable:
            reachable.add(module)
            pending.extend(sorted(combined[module] - reachable))
    def graph_record(graph):
        return [{"module": name, "targets": sorted(graph[name])} for name in sorted(graph)]
    canonical = json.dumps(sorted((p, *v) for p, v in expected.items()), ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return bounded_report({"schema_version": 1, "declared_revision": revision, "snapshot_sha256": digest(canonical),
            "regular_tree_verified": False, "source_executed": False, "migration_admitted": False,
            "translated": False, "reachability_complete": False, "files": records, "entrypoints": roots,
            "declarations": declarations, "imports": imports, "blockers": blockers,
            "graphs": {"initializer": graph_record(initializer), "unconditional_initializer": graph_record(unconditional),
                       "deferred": graph_record(deferred)},
            "cycles": cycles, "known_import_reachable": sorted(reachable), "not_in_known_graph": sorted(set(combined)-reachable)})


def inventory_tree(root, pins, entrypoints, *, revision):
    result = inventory_snapshot(read_regular_snapshot(root, pins), pins, entrypoints, revision=revision)
    result["regular_tree_verified"] = True
    return result
