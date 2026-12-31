# es-toolkit `sum`: bounded TypeScript function evidence

## Exact upstream and license

This benchmark uses the **unmodified** [`src/math/sum.ts`](https://github.com/toss/es-toolkit/blob/b8fdd549a063400a49eb9183340519513fa6586c/src/math/sum.ts) from [`toss/es-toolkit` v1.39.10](https://github.com/toss/es-toolkit/tree/b8fdd549a063400a49eb9183340519513fa6586c), commit `b8fdd549a063400a49eb9183340519513fa6586c`. The complete [upstream MIT license](https://github.com/toss/es-toolkit/blob/b8fdd549a063400a49eb9183340519513fa6586c/LICENSE) accompanies it as [LICENSE](LICENSE), including its attribution notices. The source and license have exact raw SHA-256 and Git blob identities recorded in [expected-provenance.json](expected-provenance.json). No other es-toolkit module, package dependencies, configuration or package-level behavior is included.

## Evidence available now

Profile: `typescript/bounded-data-function/v1`, selected export `sum`, dense vectors of length 0–64 whose elements are integers 0–9999, conveyed as 1–4 ASCII decimal digits (including leading zeros). The exact mathematical answer is the sum, in nonnegative i32 range 0–639936. Expected function-result bytes have the form `{"schema":"i32","value":N}\n`, empty stderr and exit 0. This is not the original JavaScript API's general Number/array domain or an original CLI interface.

| Observation | Count | Status |
|---|---:|---|
| Independent mathematical gold | 297 | Frozen before source execution |
| Actual exact original TypeScript via Node24.24.0, fresh private ESM process per case | 297/297 | Matched frozen gold byte-for-byte, stderr and status |
| Four named seed/293 withheld cases | 4 + 293 | Source observed; native acceptance pending |
| Expected malformed target transports | 25 | Prospective native-only refusals; not observed yet |

- [valid-gold.jsonl](valid-gold.jsonl) is frozen independent mathematical expected data. It includes decimal/spelling boundaries, reordered values and duplicates, ordered short-vector products, and structured extreme lengths. [seed-cases.json](seed-cases.json) contains only the four named cases supplied to migration. The other 293 must not be used by the migration process itself.
- [native-refusals.expected.jsonl](native-refusals.expected.jsonl) contains 25 prospective invalid transport inputs for the native binary only, with exact exit 126, stderr `outside declared integer transport\n` and empty stdout. They must never be executed against the original source or passed to the admitted source-case manifest.
- [source-evidence/](source-evidence/) preserves the actual source-only observation bytes, per-case hashes, independent gold comparisons, exact parser neutral record, static proof, and source/license/gate provenance. Its manifest verifies the three data payloads. The archived `native` values are all null; the summary explicitly records no target compilation, no native execution and no observed native-only refusal. The original expected-only provenance remains an immutable record of mathematical data preparation, not a contradictory later execution status.

The exact archived source observation used the original licensed file, Node v24.24.0, parser 6.0.3, independently checked restricted neutral syntax/lexical scope and a common bounded IR certificate (work 526, result cells 1, wire bytes 32). Neither the native binary nor Blood compiler was run in that source-only observation. This demonstrates source-function observations in the declared finite domain, **not** native success, arbitrary TypeScript/package equivalence, runtime sandboxing, or a speedup.

## Reproduce the checks

From the repository root, with the documented pinned dependencies installed:

```sh
# Data-only: exact source, license, gold, archived source result and hash checks.
python3 -B -m unittest discover -s tests -p test_es_toolkit_sum_independent.py -k archived_source_only -v
# Static-only: exact parser response, canonical IR/proof, emitted Blood bytes,
# and all positive/negative transport validation. No source/native execution.
python3 -B -m unittest discover -s tests -p test_es_toolkit_sum_independent.py -k exact_original_static -v
```

The separately gated hosted-native test `test_native_exact_sum_seed_and_holdouts` requires actual pinned Node24.24.0, TypeScript parser and trusted Blood 0.0.28 compiler. It verifies the current independently reviewed source gate separately from the immutable historical source-only evidence, executes only the four licensed valid source seeds through the migration path, and independently tests the exported executable directly on all 297 valid cases (including 293 holdouts) against the frozen mathematical gold and actual archived source results. It also checks the 25 malformed target-only inputs, verifies the receipt, source/target digests and complete artifact, and emits a separate `ES_TOOLKIT_SUM_NATIVE_RESULT` record only after all checks pass. No native success is asserted by this source-only archive. Changes to live source gate code require review and corresponding updated live pins; never alter historical evidence to make a current gate pass.
