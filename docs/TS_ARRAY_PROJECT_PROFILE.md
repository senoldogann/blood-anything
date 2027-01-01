# Bounded TypeScript array-project profile (experimental library)

`typescript/bounded-array-project/v1` is a library-only static profile for a
closed graph of functions over dense integer arrays. It is not an exposed
migration CLI, arbitrary JavaScript translator or whole-package migration.
Existing supported profiles and historical benchmark evidence are unchanged.

## Static pipeline

The pinned TypeScript 6.0.3 parser sidecar
(`blood_anything/typescript_array_project_frontend.mjs`) accepts one bounded
ASCII/LF module on stdin and returns a versioned neutral syntax record. It
does not import, transpile or execute that module. A Python decoder checks the
envelope, source length and SHA-256, token/trivia accounting, raw spans and
admitted syntax. Neutral `admitted` describes syntax only; `unsupported` and
`not_run` remain distinct.

The library entry point is
`blood_anything.typescript_array_project.admit_ts_array_project`:

```python
admit_ts_array_project(snapshots, responses, entry_path, selector, domain)
```

- `snapshots`: tuple of `ProjectFile(path, raw)` objects with canonical
  relative module paths and captured bytes.
- `responses`: paired trusted per-module parser `Observation` records for
  those exact bytes.
- `entry_path`, `selector`: exact named export.
- `domain`: `TsArrayDomain(arg_count, max_vector_length, max_arg_value)`.

The frozen `ArrayProject` contains a checked `Program`, bounded certificate,
module receipts (path, size, source digest, resolved named imports and spans)
and declaration receipts (path, ordinal, name, span, export flag and qualified
call ordinals). Names do not specialize lowering. The complete supplied module
and call closure must satisfy the grammar and bounds; unresolved, ambiguous,
cyclic, unreachable or unaccounted constructs are refused.

The caller supplies trusted captured bytes and is responsible for provenance.
The library does not acquire code, read an arbitrary filesystem, resolve
package dependencies, execute source or target, run upstream tests, or
produce a migration receipt. `UnsupportedSource` indicates an outside-subset
or failed proof; `FrontendUnavailable` indicates a failed or mismatched
parser observation. Neither is successful admission. Separate
`blood_anything.blood_ts_array_project_emit.emit_blood_ts_array_project`
renders the proved IR to standalone Blood source; emission is not native
compilation or runtime verification.

## Admitted semantics and limits

The initial domain is one or two ordinary, dense arrays of exact nonnegative
integer ECMAScript Number values. Each argument contains 0–32 elements with a
declared maximum value no greater than 9,999. Intermediate vectors stay at most
64 elements. Unconstrained generic element types and concrete number-array
declarations are monomorphized to this explicitly bounded integer domain;
arbitrary generic types are not supported.

The source shape is plain functions, simple named imports from exact sibling
`./name.ts` modules (no aliases, parent traversal or package lookup), read-only
array parameters, an optional single local const Set snapshot, direct
qualified calls and the following operations:

- `Array.from(new Set(values))`: first-occurrence order.
- Array concatenation: left-then-right order and repetitions.
- A local, nonescaping `const s = new Set(keys)` and the exact pure filter
  predicate `item => s.has(item)` or its negation (including a single-return
  block): keys captured once before the receiver, left order and duplicates
  preserved.

General IR nodes `StableDistinct`, `VecConcat` and `MembershipFilter` compose with
checked lexical bindings and calls. Every function returns a fresh vector
relative to borrowed arguments; a direct or aliased borrowed return is
refused even if serialized values would match. Input writes, Set escape or
mutation, arbitrary callbacks, unknown imports, top-level effects and
source-language fallback are outside the contract. So are object/mixed
values, negative zero, NaN, nonintegers, sparse arrays, accessors, proxies,
subclasses, altered array species/spread/iterator behavior and monkeypatched
built-ins.

Static bounds: 16 modules, 4,096 bytes per module, 16,384 total source bytes,
bounded neutral records, the existing 16-function / 1,024-node / depth-24 IR
limits, 64-element intermediate vectors, 200,000 abstract work units and 4,096
logical materialized cells. The separate certificate reports result cells,
output bytes, work and conservative cumulative logical materialization
(including possible operand copies, helper vector reserves and scalar
scratch). These are not measurements of allocations, RAM, CPU or a sandbox.

## Generated result transport

Each array is a length token followed by exactly that many element tokens.
Both kinds of token are 1–4 ASCII decimal digits, including leading zeroes,
subject to the proven domain. Every array needs its own length prefix,
including zero; all arguments must be consumed (at most 66 tokens). Malformed
transport is refused.

A successful generated invocation writes one compact, typed JSON line:

```json
{"schema":{"vector":"i32"},"value":[2,3]}
```

The complete line is bounded by 4,096 output bytes. This is not an original
upstream CLI or JavaScript object-identity equivalence claim.

## Exact real source fixture and evidence boundary

The selected [es-toolkit v1.39.10 revision](https://github.com/toss/es-toolkit/tree/b8fdd549a063400a49eb9183340519513fa6586c)
contains a genuine five-module dependency closure for `xor`: `difference`,
`intersection`, `union` and `uniq`. The unmodified 4,425 source bytes and
original MIT license are preserved in
[`benchmarks/es-toolkit-array-project/`](../benchmarks/es-toolkit-array-project/manifest.json),
with exact upstream links, Git blob identities, lengths and SHA-256 pins.
The fixture manifest is for source identity, parse-only syntax, typed proof
and static emission, not the complete es-toolkit package.

Static review classified 19 of 24 upstream assertions within the integer
domain (including new-array and input-nonmutation assertions), with five
outside it. Those upstream tests are not included or executed by this fixture.
Independent mathematical tests cover all 121 vectors of length 0–4 over
`{0,1,2}`, including 14,641 binary pairs per binary operation and 58,685
observations across five IR compositions, plus adverse transport/proof cases.

Pinned Node parser tests, raw-backed binder and fixture tests, independent IR
tests and static emitter tests are mandatory in both Linux CI lanes. A
separate native-only test uses authored generic IR and generated Blood with
the existing pinned Blood 0.0.28 compiler; its target-only observations and
ownership probe do **not** execute original TypeScript. It is mandatory in the
native lane. The static real-source fixture does not establish source/native
runtime parity even if the authored native test passes. No whole-library,
source-runtime, isolation or performance claim is made.

See [the execution policy](SECURITY.md) for all future observations.
