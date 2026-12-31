# nano-roman manual native feasibility: paired timing protocol (not run)

This is a manual native Blood feasibility port, not an automatic migration. A correctness result is scoped to the pinned source, frozen native artifact and tested input profile. It does not imply the complete language or all projects are migrated. Benchmark both implementations only after the independent correctness gate passes, including exact expected stdout/stderr/status. A failed or unavailable comparison is not a speed result.

## Provenance and environment

- Exact original source: reviewed MIT repository pin `eb9d9e51d3e53e709e2da712752a31df3e74676b`, `app_min.py`. Preserve license. Record independently measured source SHA-256, source file bytes, interpreter binary SHA/version/config and invocation; no package installer or dependency download is needed for this reviewed source. The upstream worker must verify the originally reviewed digest, not a similarly named copy.
- Frozen native target binary SHA-256 `37043630003842a44cbff0dbcf810480c442021d1d110a563dee099b1f142857`, Blood source SHA-256 `8c7173daaeb13038eeaa08a6e1f78ce4740434840aa63eaba23fd0013a9ca73f`, package manifest SHA-256 `b192f3ef621cb1b66c28ca37585eb5fb5e13320cb6366f103e230f800c4c9b08`. Record actual Blood version/store/compiler and build optimization/target CPU flags; rehash before and after each run. No target edits after freeze.
- Correctness uses separate read-only minimal runtime roots, with native tested without any original source or Python. For timing, after that independent no-runtime probe succeeds, use one already-started common sealed worker with both exact artifacts and their required read-only runtime resources, no credentials/network/host access, identical CPU/memory/time/output limits. Root approval and worker validation required. If equivalent common worker cannot be built, timing is `not_run`; wall-clock of different isolation commands or worker initialization is not a valid speedup. Worker isolation is not included in measured intervals. Testing native runtime independence happens separately with artifact hash identity; a shared timing worker cannot itself prove independence.
- Report CPU, architecture, OS/kernel, runtime versions, compiler optimization level, CPU target/ISA, memory, quota/governor/affinity, observed load, wall clock date, worker design and isolation probe status. No system cache flushing or machine setting changes. Distinguish initial post-provisioning invocation, warm CLI launches and build-from-fresh-project (not equivalent to a cold OS cache).

## Experiment A: user-visible CLI response

Fixed 12 workload cases selected by ID from the 96-case frozen manifest SHA `46808e2aae204fb8f6247a24fb0e9ae0fa5cd6e3c82c0bbde26578520b21f3bd`:

- Decimal: `decimal-2`, `edge-decimal-forty-two`, `decimal-1587`, `decimal-3999`.
- Reverse: `reverse-upper-9`, `reverse-upper-499`, `reverse-lower-2025`, `reverse-mixed-2911`.
- Edge: `edge-no-args`, `edge-ignored-trailing`, `edge-multi-argv`, `edge-above-classic`.

Same literal argv on both commands (no shell, no pipeline), input closed, output/stderr captured, same empty working directory and fixed locale/timezone/environment, same resource budgets. Source command uses the worker's pinned interpreter + approved isolated flags + verified source; native invokes the exact frozen ELF directly. Record commands (no private host paths or secrets). Start timer immediately before creating process and end after its final exit and channel capture, using monotonic nanoseconds **inside the already running worker**, with no worker construction or tool startup outside the process interval. Check exact stdout/stderr/exit against frozen gold on every run. Do not separately start Python for a tiny target command or omit the Python baseline's normal interpreter startup: it is part of end-to-end CLI response.

Pre-register reproducible sample schedule: 3 fresh worker sessions of same setup, 5 untimed warm-ups per executable per session (fixed representative inputs); each session includes 30 paired repeats per workload (15 source-first and 15 target-first, shuffled with fixed documented seed). Randomize workload order in each session. Run one pair at a time; no concurrent jobs. There are 12 × 30 × 3 = 1080 pairs; 2160 timed process invocations in total plus 30 warmup process invocations. If CPU contention/resources block a full run, publish actual attempted counts and don't compare incomplete sessions or silently prune failures. If measurement under a common worker is unavailable, the correctness-only benchmark remains valuable.

Report separately per case and session: median, nearest-rank p95, sample count, all errors/timeouts, paired speedup ratios `src_ns/native_ns` (median of per-pair ratios; no average-of-means), paired bootstrap 95% confidence interval (predeclared seed, preserve each pair; 10k resamples). If aggregating across workloads use equal predeclared weighting per case and show distribution; avoid averaging unrelated file-size/workload units. Any correctness deviation invalidates speed claims for the affected profile. Report regressions as well as improvements. Timing noise from cloud co-tenancy is a limitation; do not call it a dedicated host if unverified.

## Experiment B: isolate the meaning of launch vs computation

Do not label Experiment A as algorithm throughput: it measures real CLI startup, parsing, computation and delivery. A separate launch control runs a pinned input-independent Python no-op process and an audited Blood no-op native executable built under matching flags, same environment and timer; report its results as **launch control**, not a subtraction from application medians. A difference of medians is not a reliable compute time estimate.

For compute throughput, only after independent functional checks expose equivalent functions on both sides, use dedicated trusted instrumentation drivers. Both run the same fixed input sequence, e.g. all canonical 1..3999 conversions forward and reverse (same number of calls), repeated 25 times for 199,950 conversions per batch, each result accumulated to an independently verified digest/checksum. Time only conversion loop with matched monotonic timing validated for both languages if supported; otherwise report end-to-end batch time distinctly. Build/run drivers in same sealed worker. Include warmup, pair randomization, exact sequence checksum validation and repeat counts. The driver's measured timing must not include source reading, fixture generation or oracle computation on just one side. No printing or process spawn per conversion in this microbenchmark; output one checked aggregate after loop. Preserve function code/semantics; do not add a lookup table just to the timed manual candidate. This is a new benchmark artifact, not CLI timings or evidence that the actual app supports batching. Until equivalent drivers exist, compute throughput is `not_run`.

## Raw pair samples

Emit JSONL under a bounded approved output path; no credentials or private inputs:

```
{"schema_version":1,"experiment":"cli-response","session":0,"pair":0,"order":"AB","case_id":"decimal-2","source_sha256":"...","target_sha256":"...","gold_sha256":"...","source":{"wall_ns":123,"exit_code":0,"stdout_sha256":"...","stderr_sha256":"...","status":"verified"},"target":{"wall_ns":123,"exit_code":0,"stdout_sha256":"...","stderr_sha256":"...","status":"verified"},"timed":true}
```

Persist all warmups separately with `timed:false`. Capture timeout/launch/signaled status and raw mismatch records for public synthetic cases; do not record terminal private output. Current correctness sample and exhaustive corpus are independent of this timing schedule. No performance number yet.
