# LQ1 target-only native batch candidate

This is a static candidate awaiting the parent-integrated Blood 0.0.28 compile and execution gate. It runs **neither** upstream Python **nor** Blood during generation/testing in this lane. It does not expose a general runtime CLI parser or migrate an entire project.

## Inputs and proof separation

`adapter.py` consumes **only** the independently separated `native_harness/upstream-inputs.json` (34) and `extra-inputs.json` (15) rows, each exactly `{id, root, arguments}`. No expected/gold values are read. Input admission is `wire/domain.py`, followed by the pinned ABI/layout, existing typed wire caps, and canonical complete argument fingerprints. The static driver constructs owned native record, nominal variant, enum, tuple/Vec, set and map literal data, then calls the five generated root functions through their shared ABI names. It does not specialize those functions or insert expected outputs.

The independent harness must stage the exact generated serializer and driver alongside the separately reviewed schema/body code and an explicit package entry `migrant.driver.main`, and compare observed frames with separately maintained gold. The entry uses only `std.sys.Stdio` and `std.sys.Env` (arg(0) rejects unexpected argv; no environment variables or filesystem/network/process operations). With a valid no-argv invocation, the batch is finite, input-free, and has no external data dependencies. NUL, control and nonprintable input text are refused by source-domain admission before generating literals.

Official pinned 0.0.28 references:
- [Language and ownership](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/docs/guide/language.md)
- [String scan/escapes](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/compiler/syntax/parse/string/scan.blood): literal dollar encoded as doubled dollar; this prevents interpolation of input strings.
- [Vec](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/std/vec.blood), [Set](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/std/map/table.blood), [Map.insert](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/std/map/writes.blood)
- [Formatting](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/std/text/fmt.blood): `push_i64`, `push_quoted` (for printable ASCII it escapes double quote/backslash only).
- [Independent Env and Stdio services](https://github.com/anomalyco/blood/blob/c3b7430d145ebedb7248e0b92a86780d14c8c211/std/sys/host.blood). Native compilation still must verify service resolution and exact syntax.

## Wire output

One line per case in the input order:

```
<id><TAB>["LQ1","<root output schema SHA-256>",<canonical typed payload>]<LF>
```

All actual output comes from the translated root's return value; full nominal variants, every record field, tuple/list tags, exact int/bool and printable ASCII string semantics are retained. The native output serializer visits at most 256 semantic cells, 32 items/container, 128 printable ASCII characters/string, and 4096 bytes/frame. It sorts **encoded** set element fragments, not numeric keys or insertion order, matching Python canonical wire ordering. All frames are accumulated in a bounded 540800-byte batch and written once; a serialization error aborts before the write. Narrow source domain restrictions and decoded output field caps are rechecked by the independent host codec. No root returns a map; map inputs are constructed from their complete validated typed key/value pairs, not from lossy summaries. This stage does not prove a native dynamic map parser/serializer for arbitrary future return types.

`adapter.parse_output(definitions, cases, stdout, returncode, stderr)` checks exact case count/order/ID, each canonical typed output frame and root layout hash, and requires exit 0 and no stderr. It returns raw observed frame bytes by case ID, **without** checking or knowing an expected result. The independent harness then compares exact observed bytes to exact golden frames (including all fields, not just identifiers). Unknown/excess frames, noncanonical JSON, out-of-domain typed values, nonzero exit and unexpected diagnostics all refuse.

## Reproduction (static only)

```sh
cd native_wire
PYTHONDONTWRITEBYTECODE=1 python -m unittest -q
PYTHONDONTWRITEBYTECODE=1 python adapter.py
sha256sum serializer.blood driver.blood plan.json
```

A single native process and one output write eliminate per-case startup and output-call multiplication in this proposed conformance harness. This is a design property, not measured converter or native performance. A future general runtime input parser will eliminate fixture-specific driver recompilations and needs separate validation. The `plan.json` source/target execution flags remain false until independent actual execution evidence exists elsewhere.
