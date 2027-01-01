# LQ1 target-only conformance experiment

This is a bounded, independently reviewable experiment for the user's own
Apache-2.0 landq source at commit 50a1921b5702da0e5eadf7767ff9c0642e196942.
It is not a packaged translator, does not execute the original Python
project, and claims no native correctness or performance until a separate
native target receipt is produced.

The 34 upstream-derived expected values are pinned static expectations, not
observed Python outputs. Fifteen additional authored rows test branch
precedence, full duplicate record identity, repeated IDs, escaped text,
lookup-only maps and boundary policies/windows. All 49 inputs are in two
separate sanitized input-only files. The generated driver never receives
gold results. Host comparison uses exact canonical typed output frames and
complete record fields. Malformed input tests are host admission tests,
not tests of a dynamic native input parser (none is implemented).

## Freeze, verify, run

The explicit path allowlist in bundle.py excludes work logs, benchmarks,
probe files, caches, private paths and unrelated repositories. It retains
the original Apache-2.0 LICENSE, exact source and tests as inert data,
static reproduction checks, native generators, candidate output files,
input-only fixtures and independently authored expectations.

1. Run python3 -B native_harness/bundle.py freeze to produce an **unreviewed**
   canonical native_harness/experiment-lock.json; it is not permission
   to compile. Independently audit each listed byte, including all emitted
   Blood, then bind the approved lock digest in the separate workflow.
2. Run python3 -B native_harness/check_static.py REVIEWED_DIGEST --strict-tree --work-root /approved/scratch
   to verify the exact experiment-only tree and rehearse authored static
   tests and generators. No source or target runtime starts.
3. After separate hosted execution approval, supply the already downloaded
   and verified Linux x86_64 Blood 0.0.28 archive and its exact extraction,
   system Clang 16+, a fresh scratch root and receipt path to
   bundle.py run-approved-hosted REVIEWED_DIGEST. Only six reviewed
   Blood package files enter the compiler workspace. The source fixture
   and expected values stay outside the package. Shell is never used by
   the harness; environment is a fixed allowlist with offline flags,
   temporary HOME and cache, no inherited tokens or auth sockets. The
   target package permits only Stdio and Env. This is not OS network isolation.

Compiler --version, check, lint, release build and the actual ELF target
are separate fail-fast stages. The compiler archive SHA/size, exact
extracted-file identity and std-store digest are verified. No raw compiler
output, absolute host paths, secrets or native payloads enter the receipt.
It contains status, bounded output byte counts/hashes, fixed diagnostic
categories and permitted generated source basenames plus integer locations
if available, exact case IDs, full-value frame hash matches and an observed
ELF digest. No performance samples or original runtime certification are
reported.

The original source runtime is **HOLD** pending isolation proof. A harmless
local namespace capability check was denied before Python launched. Do
not use this harness to route around that denial.
