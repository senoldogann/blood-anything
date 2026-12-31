# How we will measure a migration

A runnable demo, an upstream project and a performance benchmark are three different things. The first adapter targets a restricted synthetic Python program. The projects below are **future candidates**, not successful ports or timings. No claim follows from how many source files parsed.

## Candidate manifest

Record a case ID, upstream URL, immutable commit, entry point, licence file, dependency lock (or reviewed dependency list), labelled corpus and expected artifacts **before** attempting migration. Re-check third-party notices when changing the pin. Use original synthetic inputs, not customer data.

| Candidate and pinned source | Independent observations | Main risk |
| --- | --- | --- |
| [reorder-python-imports v3.15.0 / MIT](https://github.com/asottile/reorder-python-imports/blob/48a80feb65ccf330db459a7bcae448e05e6c1a13/LICENSE) | Compare rewritten file bytes, exit and streams; running twice must not rewrite again. Include imports separated by comments. | A text-only matcher can lose comments or change import scope. |
| [hexyl v0.16.0 / MIT or Apache-2.0](https://github.com/sharkdp/hexyl/blob/abc20a380c8c2d9d76c1976222725d3211cef809/Cargo.toml) | Compare non-coloured hex dump at fixed width; test an empty file, partial row, repeated bytes and missing input. Preserve both licence files. | TTY, locale, terminal width and duplicate-line treatment affect output. |
| [Marked v15.0.12 / licence and notices](https://github.com/markedjs/marked/blob/b4eb83bbb48107720d95162ccecf829ba16be91e/LICENSE.md) | Compare local CLI output bytes for heading, nesting and escaped text. Treat output as data; do not render it. | Extensibility and format edge cases; the full licence includes a separate Markdown notice. |
| [JSON Server v1.0.0-beta.7 / MIT](https://github.com/typicode/json-server/blob/e26929c8c83b159dd9f8e29af032c17c59adefa3/LICENSE) | Later HTTP profile: local isolated service, synthetic CRUD requests, HTTP status/body and fresh persisted-store read after a restart. | A success response alone does not establish a write. Do not substitute [beta.3](https://github.com/typicode/json-server/blob/6aa56d9581488d9bcd1baf42c4c97b293cd9ee99/LICENSE): its licence is different. |

See [execution policy](SECURITY.md) before running downloaded projects. Port and report one **whole declared entry point** at a time; mark untested options, interactive modes, extensions and platforms. A port of one CLI is not a port of its entire repository or package API.

## Correctness before timing

1. Freeze a development set and a separate held-out set, with expected exit, stdout/stderr bytes, and exact file effects. Keep the final cases out of translation, repair, output constants and prompts. After inspecting a holdout failure, reclassify it as development data. Use new blind cases to evaluate the revision.
2. Run the pinned unmodified original first. An environment failure, timeout, nondeterministic original or disagreement with the independent oracle is not a candidate success. Failures stay in the published denominator. Use an explicit normalization policy if an interface permits variable fields; don't trim or sort everything.
3. Build the actual generated artifact, then independently run the target with the same input. A native cutover claim additionally requires an isolated target-only worker **without** the original repository, interpreter, previous binary, callable service, or replay table. Record any retained libraries, FFI and assets. Removing the Rust compiler alone does not exclude calling an old Rust binary.
4. Save source/target identifiers, toolchain and environment identity, inputs/expected-output digests and per-case outcomes. Show the difference between unsupported, not run, mismatched and matched cases. Pass a deliberately wrong output, changed exit, missing side effect and equal crash through the gate and show that none is accepted.

## Paired performance protocol (planned)

- Publish the immutable inputs, versions, release build flags, OS, CPU, core count, memory limit, compiler options and runner image. Compare the same work with the same observable outputs, concurrency and resource budget. Do not silently give one side cached I/O or remove setup from only one measurement.
- Report build and migration cost separately. **Process launch:** fresh process per timed run; this is not a cold disk-cache test. **Steady-state:** for a persistent process, start both services before measurements, warm each with five identical unmeasured workloads, then time requests. If OS page caches are not controlled, say so. No destructive machine-wide cache clearing.
- Fix a sample budget and fixture size before the run. Use at least 100 balanced, interleaved original/target pairs per profile on the same otherwise idle runner, using a recorded order seed and monotonic wall clock. Save raw wall time, exit, peak RSS (or explicitly unavailable), timeouts and exclusions. Redo in a fresh session. Show n and failures with p50 and p95 for each; don't pool environments or mix cold and warm runs.
- Report paired speedup as original latency divided by target latency, with a paired bootstrap 95% interval and its method/seed. Publish slower and inconclusive cases. Don't claim a speedup if correctness failed, runs were dropped, the interval includes 1, or results don't repeat. Shared CI smoke runs check correctness, not regression-free performance. [Hyperfine](https://github.com/sharkdp/hyperfine) documents warmup, raw JSON and platform measurement limitations.

The goal is not to beat the source on every workload. The goal is to make it possible for anyone to reproduce a correct result, a slowdown or a blocker.

## Recorded evidence

The [nano-roman manual feasibility baseline](../benchmarks/nano-roman/README.md)
records fixed correctness and paired CLI timing observations for a manually
authored Blood port. It is not an automatic migration result or a general
language-performance claim.

The [nano-roman automatic profile evidence](../benchmarks/nano-roman/AUTOMATIC.md)
is a separate bounded migration of the same reviewed real CLI entry point. Its
96 frozen source/native observations match; no automatic-candidate performance
claim is included in that correctness report.

The [automatic artifact evidence](../benchmarks/nano-roman/automatic/README.md)
separately records 124 fixed correctness observations and 1,080 paired
full CLI process-response measurements for that exact generated artifact.
These finite, workload-specific measurements are not general language speed
claims or a direct comparison with the manual port.
