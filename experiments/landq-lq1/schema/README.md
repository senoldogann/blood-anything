# Captured Python declaration layouts

A bounded static inventory for five pinned Python files. Source bytes are parsed as
AST data, never imported, evaluated, or run. The same extractor handles unrelated
packages; only the fixture check knows the upstream repository/pin.

**Verify** (Python 3.12; no dependencies, network, or original runtime needed):

```sh
cd schema && python3 -B -m unittest -v test_schema && python3 -B check.py
```

**Consume** `layout.json` or call `extract_schema(files, source_root="src")` in
`extract.py`. The keys of `files` are normalized repo-relative paths, and its values
are exact UTF-8 bytes. For canonical output call `canonical_bytes(manifest)`;
`python3 -B check.py --print` produces the identical fixture JSON on stdout.

- A module has a path, raw byte length/SHA256, and source-ordered statements.
  Definitions are keyed by qualified identity. Member/statement/declaration spans
  are half-open UTF-8 **byte** offsets with SHA256 of the precise slice. CLI/OS
  newline conversion is not used. Fields and union alternatives preserve order.
- Shapes: primitive, named reference, ordered union, variadic/fixed tuple,
  frozenset, sequence, and mapping. A record is an exact frozen dataclass layout.
  It may still have deferred constructor code. The required/default distinction,
  full set of fields, exact enum member names/values, and alias kinds are retained.
  Optional values are a union with `none`. Python collections and equality are
  **not** flattened to arrays/maps/record IDs.
- This is not a type checker, import executor, runtime validator, or permission to
  admit full modules. The 25 definitions describe layouts, not 25 translated
  behaviors. Full-project execution is explicitly unverified. Constructor bodies,
  function execution, ordinary Python object identity, foreign types and hashes,
  Python runtime error behavior, compiler and ABI remain independent obligations.
  In particular, named references do not imply their values are hashable.
- Ambiguous bindings, unknown types, duplicate enum aliases, dynamic construction,
  mutation and unsupported statements cannot become verified definitions. Unknown
  eager initializers quarantine all layouts in that module and its captured
  importers; unsupported but inert shapes remain visible as diagnostic records.
  Import cycles, module-name collisions, missing package initializers, standard
  library shadowing, invalid paths/encodings, and unparseable bundles are refused.
- Source/AST limits are admission limits, not workload guarantees: 64 files,
  256 KiB/file, 2 MiB/bundle, 32,000 AST nodes/file, type nesting 24. Other projects
  or larger source sets require a larger, separately validated front end.
- This source closure has 49 top-level statements. The real output records 22
  frozen layouts, one enum and two union aliases. Ten functions and five recognized
  post-init bodies are explicitly deferred. `PolicyError` and `BlamePattern` are
  unsupported types; their entire declaration spans are retained, and the latter's
  constructor is **not** included among the admitted-record post-init inventory.
  Data domain (e.g. valid WindowPolicy ranges), unordered transport, key
  hashability, source-versus-native oracles, and target construction belong to
  separate stages. `runtime_verified` is always false.

No source was rewritten, no legacy runtime counted as a migration and no target
performance claim follows from a static layout.
