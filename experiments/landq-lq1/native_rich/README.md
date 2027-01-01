# Review-bound native Blood function source

Render the reviewed typed IR to five actual candidate function bodies against
the frozen nominal ABI. This is emitted Blood source, not a hand-maintained
second implementation of the source application's decision table. The
rendering dispatches on typed operations, source-derived layout and the
resolved call graph; application identifiers are present only as compiler
data. The common narrow renderer produces primitive expressions and records,
while this extension emits rich ordered and collection operations.

Reproduce without installing, compiling or running any upstream source:

```sh
python -I -S -B test_rich_native.py && python -I -S -B capture_native.py check
```

The check re-runs the local static source/layout/flow/admission/IR evidence,
then compares the emitted source and receipt bytes. It never imports original
landq, calls source Python, or invokes Blood. The exact input IR, ABI, layout
and 21-observation receipt are independently pinned; a changed fixture,
unreviewed declaration, or altered typed input does not silently render.

## Semantics to verify natively

- Blood default parameters are read borrows. Borrow field/iteration views,
  clone when forming owned output storage. No Python identity is exposed.
  Fresh output is necessary at each ownership boundary. Extra clone removal
  belongs in a measured follow-up after exact native correctness.
- Ordered comprehensions and loops preserve source iteration and early-return
  order; any short-circuits. Member equality traverses the actual resolved full
  nominal layout, including set contents, rather than a numeric identifier.
- Set operations use the pinned stdlib's primitive typed sets; set output
  iteration is not prescribed by source equality. The outer wire adapter
  should canonicalize all unordered fields.
- A truth test of pure bounded set intersection emits a borrowed overlap
  scan with no materialized intersection. Other operations materialize owned
  result sets with capacity hints. Lookup evaluates the default eagerly even
  on a hit. Collection bounds and source-constructor invariants are guarded
  outside the function bodies.
- Fixed-index access relies on the IR's dominating length guard. Optional
  narrowing uses a native pattern binding. No runtime fallback, unrestricted
  dynamic dispatch, or source-code decision table is emitted.

The relevant pinned language references are the
[ownership guide](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/docs/guide/ownership.md),
[language guide](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/docs/guide/language.md),
[Set implementation](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/std/map/table.blood),
[Map implementation](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/std/map.blood),
[Vec](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/std/vec.blood), and
[Option](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/std/option.blood).

**Not compiled.** Even source that follows documented Blood grammar may have
unforeseen 0.0.28 ownership/grammar/compiler issues. A native compiler run and
an independently isolated original source comparison remain mandatory.
No translation/runtime speed claim follows from source generation.
