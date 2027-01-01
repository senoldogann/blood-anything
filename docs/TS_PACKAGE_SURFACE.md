# TypeScript package-surface capture

This milestone adds a pinned static parser and a reduced, licensed snapshot of
the source export surface of es-toolkit v1.39.10. It does **not** implement
package export resolution, dependency closure, type checking, migration,
runtime export verification, or a package-surface report/CLI. No original
es-toolkit source is executed.

## Captured source data

The fixture is pinned to official
[`b8fdd549a063400a49eb9183340519513fa6586c`](https://github.com/toss/es-toolkit/tree/b8fdd549a063400a49eb9183340519513fa6586c).

`benchmarks/es-toolkit-package-surface/` contains:

- `snapshot/`: exactly 72 captured package paths (118,671 bytes):
  `package.json`, 11 source entry barrels, and all 60 direct array leaf files.
- `LICENSE`: the unchanged upstream MIT notice (1,424 bytes).
- `pins.json`: SHA-256 and byte size of exactly the 72 captured paths.
- `manifest.json`: the immutable upstream revision, Git blob identity and
  size of 184 curated paths, capture status and raw SHA-256 for the
  72 actually captured paths, the license identity, and pins identity.
  The other 112 named direct leaf paths (251,406 bytes) have **Git metadata
  only**. Their source bytes are not part of this fixture.

The curated inventory is a selection of 184 package paths (370,077 bytes),
not the upstream repository tree or a fully captured package. The 73 raw
fixture files including the notice total 120,095 bytes. The two additional
JSON files are authored provenance, not upstream source.

The earlier selected-array source snapshots and their license remain
unchanged. The fixture identity tests verify the seven previously captured
array files against the prior snapshots.

## Static parser boundary

`blood_anything/typescript_package_surface_frontend.mjs` reads one UTF-8 LF
source barrel through stdin with the repository's existing pinned
TypeScript 6.0.3 parser. It records only bounded re-export syntax and exact
byte spans for ordinary named exports (including explicit type markers)
and ordinary stars. It requires explicit semicolons, 1–128 statements,
1–16 names per named statement, at most 16 KiB raw input and at most
64 KiB complete response including its final newline.

An unsupported statement blocks the whole barrel; the parser never loads
or resolves a target or runs the source. A missing pinned parser produces
a distinct not-run result. Type-only markers are syntax, not a symbol
or type-checking proof. The compat barrel contains unsupported syntax and
is not partially admitted.

These checks are a smaller foundation for future package planning. They
are not evidence that every export target exists in this snapshot, that
any declaration is reachable at runtime, or that the selected package has
been converted to Blood. No performance claim follows from this work.
