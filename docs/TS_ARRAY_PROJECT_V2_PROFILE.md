# Bounded TypeScript array-project profile V2 (experimental library)

`typescript/bounded-array-project/v2` extends the
[V1 array-project profile](TS_ARRAY_PROJECT_PROFILE.md) with two bounded
source shapes: a final packed rest parameter on the selected root, and a
terminal boolean result from an exact vector-length comparison with zero.
The existing vector renderer, integer bounds and V1 output bytes remain
unchanged. This is not a migration CLI or whole-package converter.

## Static admission and target emission

The pinned TypeScript 6.0.3 parser sidecar at
`blood_anything/typescript_array_project_v2_frontend.mjs` accepts one
captured bounded ASCII/LF module on stdin. Its V2 neutral record carries the
source hash, spans and exact rest/boolean syntax. It never imports, evaluates,
transpiles or executes the input module.

The library accepts captured bytes and paired trusted parser observations:

```python
admit_ts_array_project_v2(
    snapshots, responses, project_root, entry_path, selector, domain
)
```

This function is in `blood_anything.typescript_array_project`. Each
snapshot is a `ProjectFile(path, raw)`. The caller provides a canonical
relative project root, selected module and named export. Relative named
imports are resolved within that exact supplied root and module inventory;
unresolved, ambiguous, escaping, cyclic or unreachable content is refused.
The frozen V2 result records the admitted profile, a detached checked domain,
program, proof certificate, exact modules and declarations, qualified import
resolution, invocation mode and result schema. Admission does not acquire or
execute external code.

The selected root may use one packed rest vector, represented by
`vector-rest-i32`, or ordinary vector arguments (`vectors`). A rest
invocation represents the first source array followed by each scalar
exclusion argument; it is not a second array argument to the source
function. Other functions retain ordinary vector-return semantics.
A boolean root consumes a proved vector expression with exact
`.length === 0` semantics; it may read a borrowed vector but cannot return
that borrowed vector. Other boolean expressions, arbitrary callbacks, input
mutation, generic mixed values, NaN and signed zero remain outside the
admitted dense-integer domain.

`TsArrayDomain` still limits one or two vectors to 0–32 elements each,
exact nonnegative integers at most 9,999, and at most 64 elements in any
intermediate vector. Existing proof limits on work, materialization and
output bytes apply; these abstract bounds are not measured allocation or
performance results.

The independent V2 proof/predictor is in
`blood_anything.ts_array_project_v2_ir`; the renderer
`blood_anything.blood_ts_array_project_v2_emit.emit_blood_ts_array_project_v2`
recomputes the full proof before emitting. Vector results delegate to the
unchanged V1 renderer. A boolean root materializes its vector operand once
and returns a native boolean. Each generated target still uses a length
prefix and exact ASCII decimal element tokens for every packed vector,
including a zero-length rest vector, and rejects incomplete or extra
tokens. A successful result is one typed JSON line, for example:

```json
{"schema":{"vector":"i32"},"value":[1,3,5]}
```

```json
{"schema":"bool","value":false}
```

## Exact es-toolkit evidence

The [V2 fixture manifest](../benchmarks/es-toolkit-array-project-v2/manifest.json)
pins the exact `without.ts` (845 bytes) and `isSubset.ts` (921 bytes)
from [es-toolkit v1.39.10](https://github.com/toss/es-toolkit/tree/b8fdd549a063400a49eb9183340519513fa6586c).
Both selected roots use the previously preserved `difference.ts`. The
[V1 five-module snapshot and MIT notice](../benchmarks/es-toolkit-array-project/manifest.json)
are referenced without rewriting or duplicating them. The combined
inventory is seven of the 60 upstream array operation modules (excluding
the barrel index), not seven independently converted applications; the two
new selected closures have three unique source modules together.

Six of thirteen assertions in the adjacent pinned upstream test files fit
the bounded domain (four `without`, two `isSubset`); their expected
values were read, not obtained by executing those tests. The other seven
are explicitly outside the domain. Independent pure IR tests cover 121
vectors of length 0–4 over `{0,1,2}`, or 14,641 pairs per root and
29,282 typed observations across the two roots. Mandatory parser/fixture
checks also cover the six selected official expected values, 12 additional
pairs per root outside that small domain, leading zeroes, and malformed
transport.

The native CI lane requires each pinned parsed plan to equal its authored
generic plan and emit exact pinned Blood bytes. It separately checks,
lints and builds two canonical-main packages with Blood 0.0.28, then runs
32 valid typed-output and 36 malformed target-only observations. Original
TypeScript modules and original upstream tests are not executed. These
checks do not establish original-source runtime parity, a full-library
port, process isolation, or performance superiority.

See [the execution policy](SECURITY.md).
