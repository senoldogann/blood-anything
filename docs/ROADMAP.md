# Implementation and evidence plan

The first target is a whole, deliberately tiny CLI, not a universal rewrite. This roadmap is a plan, not a list of supported features. Only the README's tested support matrix and actual receipts should drive adoption.

1. **A controlled vertical slice.** Admit one complete Python script consisting of a literal/closed integer expression printed once. Reject unsupported constructs and out-of-range intermediates before executing the source. Emit standalone Blood; compare actual source and native-target exit/stdout/stderr, or clearly report the native gate not run. Use the same user-facing entry point in tests.
2. **Independent acceptance.** Change the source operands without changing the path, check expected results including negatives and boundaries, and reject deliberate wrong output. Test unsupported statements and numeric domains, nonempty output paths, and unavailable/failed compiler separately. Publish both passed and not-run cases. Do not call a fake compiler a native check.
3. **One small input-dependent CLI.** Support a documented argv/stdin protocol; cover empty, ordinary and invalid input, stderr and nonzero exits. Show after translating that the same binary responds differently to different inputs. Compare exact observable outcomes, not a replay table. Assert zero legacy runtime and no original binary in a target-only worker.
4. **Second and third source adapter.** Add TypeScript and Rust only when real toolchains and a frozen independent corpus can check the same public behavior. Include cases that distinguish the original languages (Unicode, coercion/overflow, handling of errors). List unsupported syntax and applications in the denominator of published scorecards.
5. **First real repository.** Select a small, version-pinned permissively licensed CLI, inventory all files and dependencies, document license obligations and test the original untouched. Identify missing semantics before promising a port. Add one filesystem effect and verify both successful writes and unchanged state on rejected input. Separate packaging/build time from execution latency and peak memory.
6. **Services and larger programs.** Add synthetic HTTP/DB test profiles only after clean target-only runs. Capture status, headers/body under declared normalization, and durable effects; forbid live customer traffic by default. Keep held-out cases fixed before candidate repair. Publish a failed example and its smallest counterexample with every new capability claim.

## Measuring real programs

Freeze the upstream revision, license, entry points, fixture data and reviewer-selected holdouts before porting. Start from the unmodified upstream repository rather than a hand-reduced excerpt; an excerpt is a separate benchmark. Run upstream tests plus external CLI observations, including invalid input and file effects. Report total attempted projects, full/partial/unsupported/failed outcomes and the reasons.

Benchmark correctness first. Compare *both* implementations on the same fixtures, hardware, process limits and output contract. Record compiler/runtime versions and flags, prebuild each candidate, alternate original/target order, and publish repeated cold-start process latency separately from warm steady-state throughput and memory. Report raw samples, p50/p95 when meaningful, uncertainty and counterexamples. A relative speedup is not meaningful when outputs differ or test startup dominates the computation. Lack of speedup is a valid result.

## Milestone review

The implementer supplies the label, inputs, compiler identity and replay command. An independent reviewer runs supported CLI cases, a deliberate wrong port and at least one failing unsupported case, then compares the result to the README. A missing prerequisite remains visible until a later native run actually closes it. Publish actual demonstration evidence rather than estimated speedup or a promise to trend. No social posting is part of the build.
