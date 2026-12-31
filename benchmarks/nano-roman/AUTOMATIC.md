# nano-roman: automatic translation evidence

**Automatic, bounded source profile:** `python/ordered-ascii-table-cli/v1`.
This result is separate from the [manually implemented baseline](README.md). The same reviewed original, original MIT notice, and independently frozen 96-case oracle are used. No fallback to the manual Blood implementation or source interpreter is part of the generated native program.

## Observed result

The public `blood_anything migrate` command admitted the exact unmodified upstream `app_min.py` snapshot, proved its table/output bounds, emitted a Blood candidate from the semantic plan, built it with the pinned Blood 0.0.28 compiler, and independently ran both actual source and generated native executable on all 96 declared argument vectors. **Every source and target process matched the independently specified stdout bytes, stderr bytes, and exit status; zero mismatches.** The artifact is not a replay table: the typed source plan contains the ordered token table and algorithms, not the expected test case outputs. Separate synthetic tests exercise renamed variables and unrelated and mutated token tables.

| Evidence | Observed value |
| --- | --- |
| Original source SHA-256 | `da906268fffe4ba021989168d87895c9b09b7418f1983e30449bd43ae7e146cf` |
| Frozen original oracle JSONL SHA-256 | `46808e2aae204fb8f6247a24fb0e9ae0fa5cd6e3c82c0bbde26578520b21f3bd` |
| Converted case manifest SHA-256 | `c7a4ab68a33b95b87db74cbef5c5d74623b9eb2c7329d3e57958bb94956af387` |
| Generated Blood source SHA-256 | `6cf51e5ea158c1003f297b85acf5750d3ca04ac574e73d007ef6e3f01068a8b4` |
| Generated package manifest SHA-256 | `21e3d18b0585c61c61ae0e05d059677c60c79d310cdda09e6bef398e0918ae79` |
| Exact observed ELF SHA-256 | `808feb06fb85e88b08727f4005795c8afff3a7e99ac7b39e459bf7103406ebc3` |
| Exact [automatic receipt](automatic-receipt.json) SHA-256 | `c5c95ad548167be7a90606a7490c4cd2e66a763bd079e493b253c808469890b8` |

Observed Linux x86-64, CPython 3.12.16, Blood `0.0.28 (#de7e0ab5, store vintage #b6a0044a)`, trusted Debian clang 19.1.7. The generated ELF was dynamically linked to glibc. The source and native processes used reviewed snapshots and separate private working directories in the cloud environment. The local receipt explicitly reports `runtime_isolation_verified: false`. It does not by itself attest a separately isolated target-only worker.

The automatic profile's domain is narrower than the manual baseline's: at most 4 printable ASCII arguments, each at most 64 bytes, **joined length at most 64 bytes**, unsigned decimal value at most 999999, and generated output proven at most 4096 bytes before newline. This source's compile-time plan has 13 rows, encoded upper bound **1023 bytes**, and decoded score bound 64000. All frozen 96 cases fall within both domains (maximum observed decimal 4000, joined length 15). Domain restrictions and unsupported semantics are explicit; no invalid or large inputs were silently removed from this oracle.

## Replay the automatic migration

From the repository root, configure the [pinned trusted Blood toolchain](../../docs/TOOLCHAIN.md). The case manifest is generated mechanically from the single canonical source oracle rather than duplicated in version control. Choose two new paths:

```sh
python3 benchmarks/nano-roman/prepare_automatic_cases.py --out nano-roman-cases.json
python3 -m blood_anything migrate benchmarks/nano-roman/app_min.py \
  --profile python/ordered-ascii-table-cli/v1 \
  --cases nano-roman-cases.json \
  --out nano-roman-native --blood /path/to/blood
```

Compare your receipt's source, case, and target-source hashes against the reviewed record; new compiler/environment builds may differ in binary hash, and must earn a new receipt. The original source is licensed under MIT, Copyright (c) 2025 OZGUN UNLU. Retain the canonical [upstream notice](LICENSE) with any redistributed generated derivative; the general migration CLI does not infer a third-party license. No generated executable is committed or redistributed here.

This proves automatic migration of one complete, dependency-free real upstream CLI entry point under an explicit profile and the 96 named observations. It does **not** prove general Python/package/API migration, all possible input equivalence, application safety, or a performance improvement. The manually written baseline and its separately measured timing evidence must not be relabeled as automatic migration timing.
