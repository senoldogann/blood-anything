# Ordered decision bodies as typed IR

This extension lowers five reachable **source** functions for two public roots
of the landq settlement slice. All lowering is driven by source AST shape,
closed types and exact module resolution. Application names enter only in the
fixture driver, not the lowering rules or VM. Reuses `lower/LowerBody`,
`Interpreter`, and the separately replayed schema and call-graph certificates.

**No landq code or Blood binary ran.** The 18 `decide` and 3 `blame_split`
observations compare the authored **static** expectations with a target-
independent IR interpreter, not with CPython or native Blood. The output is an
intermediate compiler artifact. Neither a whole-repo translation nor a
production performance gain follows from it.

```sh
python -I -S -B test_values.py && python -I -S -B test_rich.py && python -I -S -B capture_rich.py check
```

The driver pins its source bundle, re-derives layout and flow plans, validates
wire and reviewed input constructor invariants, then compares every byte of the
full canonical output frame. It rejects missing observations. The producer uses
no fixture outputs as instructions, fallback or decision table. `typed.json`
contains the actual IR. `receipt.json` binds original input/expected frames
and observed IR output digests and explicitly marks both source and target
execution false.

## Semantics

- Typed local calls with no recursion, validated frozen record construction,
  Python ordered branching and early returns; None/enum identity only;
  branch-scoped optional narrowing. Parameters/locals are not reinferred as
  app-specific hot paths.
- Single-generator, bounded ordered traversals, with short-circuiting for
  `any`, stable materialization for lists/tuples, and set construction with
  structural deduplication. No arbitrary callbacks.
- Eager map default evaluation before lookup, exact typed scalar keys, and
  union/intersection/difference with correct left-operand set family. Map
  duplicates, unsupported receiver and invalid wire types fail closed.
- Sequence membership compares the complete typed record, including every
  field and the contents of sets. Report ordering and duplicates are not
  collapsed. No app-specific equality on identity numbers.
- Fixed-index access requires a dominating lower-bound proof from a genuine
  length test over the identical unmodified expression; a reference crossing
  a rebound binder is rejected. Concatenation requires a proved static count
  or a stable filtered selection and its complement over the same sequence.
  A generic set union without a sufficient input cardinality bound is not
  admitted. The policy's limits are enforced at runtime too.
- The prototype permits only the explicitly modeled forms. A bounded fuel
  check is a runtime guard, not a proof of maximum cost on all programs.
  The typed-VM API is for trusted in-memory compiler products; not for arbitrary
  externally supplied IR or Python objects. Only the fixture driver performs
  all reviewed constructor and profile checks.
- Added adversarial cases for duplicate member numerals with distinct fields,
  stable partition, first failing test vs lexical sort, mutated real-source
  arithmetic, unguarded index, oversized concat/union, no double evaluation of
  generator tails and stale digest binding.

## Experimental cost

`python -I -S -B bench_rich.py` times only evaluating the 21 same full
typed cases in one process. It pairs and alternates fresh vs reused boundary
codecs, re-creates VM state on every call and checks complete outputs outside
timing. Raw nanosecond samples for one run are in `benchmark.json`.
This is **not** cold translation, compilation or native application runtime.
