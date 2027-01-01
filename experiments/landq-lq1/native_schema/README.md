# Blood 0.0.28 static declaration rendering

This stage takes an explicit set of source type identities and emits the
transitive owned-data declarations needed by the selected roots. It does **not**
emit a complete executable, run a compiler, preserve arbitrary Python identity,
or verify native behavior. The final package entry point, constructor domain
guards, wire bridge, function bodies, and source/native differential gate
remain separate.

```sh
cd native_schema && python3 -B -m unittest -v test_emit && python3 -B check_native_schema.py
```

`render(layout, roots)` is a static candidate tool, not an admission certificate.
`render_reviewed(..., expected_layout_sha256=...)` requires the caller's
**independent** layout digest. The CLI binds the real layout to a reviewed digest
and compares source and ABI bytes. Do not self-authorize data by hashing the same
unreviewed input. These APIs expect a validated bounded manifest and are not an
untrusted JSON parser. Neither path compiles or runs source or target.

The fixed generated namespace is `migrant.layout`. Names combine the original
type name and a short digest of its qualified identity, with collisions rejected.
Source field indices/labels preserve order (`abi.symbols[id].fields`).
Tagged aliases map nominal source identities to constructor cases in declaration
order; the zero-field case is unit, other cases wrap the full owned record under
`data`. Source construction evaluates all arguments once in source order before
placing them in right field order; that rule belongs in the body emitter.
Enums preserve member identity and source wire literal separately; never decode
an enum from its case ordinal. `abi.json` records policy-body source spans that
must be guarded before construction and keeps execution flags false.

Representation choices versus alternatives:

- Variadic Python tuples use owning `std.Vec`, not borrowed slices; fixed tuples
  of width ≥2 use native product types. No Python mutation or object identity
  is exposed. Transformations cannot rely on iteration order of sets/maps.
- Frozen sets use `std.Set` and dict snapshots use `std.Map`. Only homogeneous
  primitive keys with separately checked transport/equality semantics are
  admitted; arbitrary mutable/hashable Python objects are **not** translated.
  No blanket `Eq`/`Copy` derivation for records or collection fields.
- One integer representation, signed i64, not an arbitrary-precision Python
  integer. Input/intermediate ranges must be proved; all released LQ scenarios
  need their own bounded, strictly typed transport. Unsupported floats, required
  source defaults, or recursively self-referential graphs do not fall back.
- Keep nominal union alternatives separate, even when two record layouts
  coincide. An optimizer may specialize only after independent behavior gates.
- Full required collection operations (including full structural equality) and
  true native compilation/replay are pending, not inferred from declarations.

Language reference at immutable `anomalyco/blood` commit
`c3b7430d145ebedb7248e0b92a86780d14c8c211` (0.0.28):
[grammar and patterns](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/docs/guide/language.md),
[ownership](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/docs/guide/ownership.md),
[Option](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/std/option.blood),
[Vec](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/std/vec.blood),
[Map](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/std/map.blood),
[Set](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/std/map/table.blood),
[unit struct examples](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/std/num.blood).
