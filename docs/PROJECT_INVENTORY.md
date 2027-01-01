# Static Python project inventory (experimental library)

This is a non-executing source inventory, not a migration profile, CLI command,
compiler, source runner, or permission to run a project. No Blood code is
generated. The supported-profile matrix in the README is unchanged.

## Inputs and result

The standard-library module `blood_anything.project_inventory` exposes
`inventory_snapshot(files, pins, entrypoints, *, revision)` for already captured
bytes and `inventory_tree(root, pins, entrypoints, *, revision)` for a trusted,
quiescent regular source tree. Paths are relative to the Python import root
(e.g. a package's `src/` directory). Supply tuples:

- `files`: `(relative_path, raw_bytes)` pairs, exactly matching the pin set.
- `pins`: `(relative_path, lowercase_sha256, byte_length)` triples.
- `entrypoints`: syntactic module names or `module:qualified.declaration`
  selectors, not a claim that those names are exported or callable.
- `revision`: a declared 40-character lowercase Git revision. The caller must
  independently verify the revision, complete file selection, and provenance.
  The library checks captured source bytes against the supplied pins; it does
  not authenticate the pins or contact Git.

The returned dictionary contains sorted file identities, a deterministic
`snapshot_sha256` over the compact JSON of sorted pin triples, declaration and
import records, candidate import graphs, SCCs, syntactic blockers and selected
entrypoint statuses. A JSON consumer should serialize the completed result
with `ensure_ascii=True, sort_keys=True, separators=(",", ":")` and preserve
those exact bytes. There is no cached serialization: do not mutate a report
before recording its identity. Source spans include the physical first and
last line, zero-based half-open byte bounds and SHA-256 of that exact source
slice. Spans may overlap; they are not a partition of every source token.

`inventory_snapshot` cannot attest filesystem provenance and reports
`regular_tree_verified: false`. On a successful `inventory_tree` read, the
root directory, descendants and exact file set were checked for ordinary files
and directories, not symlinks or special files, and bytes matched the pins.
This is a quiescent-tree check, not protection against hostile concurrent
changes or hidden host access. No source file, import, package hook, test or
initializer is evaluated.

## Interpretation and boundaries

Only UTF-8 Python source with LF line endings and the Python 3.12 AST grammar
is inventoried. Assets are recorded, not parsed. Encoding, syntax, AST budget
and unresolved decorator-span failures are explicit blocked file records.
AST parsing does not establish that the module could compile, initialize,
import, or execute. `syntax_found` means a unique syntactic occurrence only;
`missing`, `ambiguous`, `blocked` and `deferred` are explicit other selector
statuses. Deferred declarations may exist only inside a function body.

The initializer graph includes candidate imports in module/class initialization
contexts; its unconditional subset excludes imports under syntactically
conditional constructs. Neither graph promises actual initialization order.
The deferred graph records function-body imports separately; strongly
connected components distinguish these graphs. Relative imports, known package
ancestors and possible imported submodules are recorded, without executing
imports to resolve members. Namespace packages, duplicate module bindings,
missing local imports, external dependencies, wildcard/unverified members,
direct dynamic import syntax, active initializers and definition-time
expressions remain visible. Aliases, dynamic behavior and external imports can
hide additional edges. The traversal of known candidate edges is not a call
graph, dead-code analysis, complete module-loader model or proof of
reachability. A module outside that known graph is not declared dead.

Every result keeps `source_executed`, `migration_admitted`, `translated`, and
`reachability_complete` false. A blocker is a syntactic review item, not
necessarily a defect in the input project. The tool has not migrated the
selected declarations or the supplied tree.

## Resource contract

The static bounds are 1,024 pinned files, 4,096 directory/file entries for the
tree reader, 256 KiB per file, 16 MiB total pinned bytes, 100,000 AST nodes per
Python file, 500,000 AST nodes over the snapshot and AST depth 128. Relative
paths are bounded printable ASCII; parent traversal, empty path components,
backslashes and colons are refused. Select at most 64 entrypoints. The
declaration, import and blocker sections each permit up to 50,000 rows. The
completed compact ASCII JSON representation is limited to 32 MiB. Equal
physical ranges share hashing work only within the same immutable source
snapshot; separate records remain separate.

Invalid pin sets, file identities, tree shape or report-size/row limits raise
`InventoryError`; no partial result is returned. Parse/AST budget refusals
remain explicit per-file blockers. These are input and report bounds, not
CPU/RSS/time isolation or protections from arbitrary untrusted code.

The authored tests run with:

```sh
python3 -m unittest discover -s tests -p test_project_inventory.py -v
```

The Linux filesystem fixture exercises temporary regular files, missing and
unexpected entries, root/directory/file symlinks, a FIFO when supported and
same-size content replacement. No third-party source is executed. Follow
[the execution policy](SECURITY.md) for any separate future source or target
observation.
