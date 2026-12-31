# Exact one-off hosted baseline runner contract — review draft, not launched

This is the isolated experiment implementation and workflow draft for the
release coordinator. No workflow has been placed in a repository or triggered.
Do not execute any external original source. Final exact code and workflow
require independent review and root GO; the driver is not yet compiled.

## Workflow skeleton and pins

One public standard `ubuntu-24.04` Linux x86-64 job, `permissions: contents: read`,
`timeout-minutes: 12`, branch-only `push` on a newly created exact dedicated
experiment branch. No normal PR/main push, workflow_dispatch (a new branch-only
workflow is not present on the default branch), secrets, paid/larger runner,
model calls, Mac, Rust setup or broad test discovery. The job checks exact repo,
ref, event, creation boolean and event immutable SHA. Root/release reviews that
commit/tree/modes/bytes before one authorized push; no self-referential SHA,
arbitrary input or auto retry. If the branch-creation method does not emit a
matching push event, report the blocker; do not mutate the branch to force it.
The following two-checkout pattern avoids contamination of the exact source tree:

1. `actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1` (v7.0.1),
   `ref: github.sha` (the immutable reviewed push event commit),
   `path: experiment`, `persist-credentials: false`. The external preauthorizing
   coordinator verifies the event commit/tree/modes and all bytes; script
   manifest inside the branch pins executable content, not itself or Git SHA.
2. Same pinned checkout action, `ref: 8f877de0e2ac9252738d86fc60509d247882e7af`,
   `path: source`, `persist-credentials: false`. Exact Git tree
   `8450fef1b3e9e37b14689c002664edd05ece406f`, 262-file canonical content
   manifest `547c740d452408197af4dad8c4636418a0f28e589334e8dbccd2dba783466d69`.
   Confirm experiment and source roots are distinct, no symlinks or nested repos.
3. `actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` (v7.1.0),
   Python 3.12 x64; `actions/setup-node@8fccf151e3ba8038c300f83b40c8fd1e94f9c5ce`
   (v7.2.0), Node 24.24.0 x64, package-manager-cache false. Verify executable
   versions, actual architecture, and experiment script SHA manifest generated
   by the final independent review. Logs only bounded approved metadata.
4. From verified experiment cwd (not the source tree), run
   `python3 -I -S -B test_host_observation.py` (5 methods),
   `test_host_runner.py` (14 methods) and
   `verify_record.py --self-test` (13 synthetic outcomes),
   exact observed counts/normal OK, no skips.
   Run
   `python3 -I -S -B prepare.py --repo "$GITHUB_WORKSPACE/source" --check-pre-npm`.
   Require no preexisting node_modules, ignored pycache or unknown empty dirs.
   Then in the source checkout run pinned
   `npm ci --ignore-scripts --no-audit --no-fund --cache "$RUNNER_TEMP/owned-npm-cache"`
   with no inherited preloads or lifecycle scripts. Registry tarball/integrity
   comes from checked lock, not dynamic dependency selection. Use no other installs.
5. Run the exact same 15 authored host-guard tests, no private paths or test
   modifications: `BLOOD_BASELINE_NPM_FIXTURE="$SOURCE" python3 -I -S -B "$EXPERIMENT/test_host_guard.py"`.
   Require 15 actual pass, zero skip; positive npm fixture is the freshly locked
   source checkout. Run `python3 -I -S -B "$EXPERIMENT/prepare.py" --repo "$SOURCE" --out "$RUNNER_TEMP/prepared"`.
   This verifies fresh TypeScript installation local bytes and package lock **before
   loading its parser**. Compare prepared plan SHA
   `a66b4cf9bffafb55e6fef744153215adc0045c7d39bc2c4cae916fd957ae0ffc`, exact
   generated/driver/package identities for each fixture. Read approved experiment
   scripts only from the reviewed checkout. Do not run external source.
6. Reuse released source CI's exact "Fetch and verify the pinned Blood release"
   step (existing v0.0.28 download size149681457, SHA
   `6722f48ec0407017595c0539682077132385607710f1657e3766884a6483365b`,
   HTTPS-only curl bounds, strict archive type/extract filter, same std-store,
   preinstalled Clang16+, expected full version
   `blood 0.0.28 (#de7e0ab5, store vintage #b6a0044a)`).
   Check >2 GiB free before setup and >512 MiB before sequential owned builds;
   fail explicitly, no deletion of shared/user data or cache. Owned compiler
   cache outside any checkout and TMPDIR; minimal compiler environment plus
   BLOOD_OFFLINE=1; do not call blood update or fetch/install unapproved deps.
7. Invoke the reviewed private orchestrator from experiment cwd under
   `python3 -I -S -B` with exact source and prepared root, verified compiler path,
   and **new owned** experiment runtime/output directory via host_runner.py.
   This is scratch-only experiment code, not an authorized trigger, and no
   compiler/actual hosted results have yet been observed.

## Trusted orchestrator semantics

- Entry point only on Linux x86-64 with exact known base/pins/plan, no general
  input project, fixture names fixed to sum_squares, rolling, count, scalar.
  Explicitly append exact verified source path (not user-controlled search paths)
  to trusted Python import path after verification. Tool execution via that
  released `blood_anything.cli._run` bounded observation and existing
  `runtime_environment()` / `blood_compiler_environment()` only. No shell for
  fixture, compiler, driver, native or profiler launches. No arbitrary user
  executable/log paths. All output under own new temp, no overwrite.
- Stage correctness before timing. Use the fixed existing authored oracle bytes
  and independent mathematical gold. Observe all 607 original authored fixture
  cases using fresh per-case Node process and same frozen raw file in private
  directory, exact raw wire/stderr/exit; compare actual source hash pre/post.
  Run reviewed authored semantic mutants, requiring exact independent changed
  values 2, 3, 0, 6 at the frozen respective witnesses; arbitrary divergence or
  missing/malformed output is failure. A deliberately wrong first expected seed
  must produce the exact released source-only reason and mismatch
  `case-000.source.stdout`, all five source observations (first failed, four
  not_run because target not run), no native execution or binary/hash. The
  released path already exports source/manifest, whose exact bytes are checked;
  only those and the receipt may exist. No external upstream source. For each fixture write exactly
  the first five frozen independent seed rows; use the actual released CLI
  migrate API with explicit profile, function/domain, verified compiler; check
  full verified receipt provenance, expected five ordered records, actual
  target binary and generated source/package digest, all pre/post identities.
  Then run all frozen holdouts directly on tested private copy of that artifact.
  Also optionally observe the five seeds directly for a complete independent
  607-row target table, clearly not a new unique case count.
- Use pre-existing authored independent target invalid transport list:
  empty token, 5 digits, max+1, -0, +1, decimal, exponent, leading/trailing
  whitespace, non-ASCII Arabic/Fullwidth digits, tab, and excessive vector
  length/wrong scalar arity. Expect exact b"" stdout, exact
  b"outside declared integer transport\n" stderr and normal exit126. These are
  **target-only** invalid inputs; never execute inadmissible original source.
  Keep explicit source and target observations independent. Do not substitute
  the proof predictor for actual source or target.
- For each original exact generated package and then derivative driver package,
  run actual check/lint and targeted smoke/build per PLAN. Copy original source
  and package byte-identically into controlled cwd; no changes or compiler
  source rewrites. Capture bounded raw diagnostic streams and return codes in
  the ephemeral private job ledger. For --dead lint, record documented status;
  never autofix or suppress warning. Unknown diagnostic text is not public; do
  not claim a warning-free run or enumerate findings from a status or digest
  alone. Actual smoke selection must identify exactly one
  native test and pass, zero skip. Build driver via explicit entry
  migrant.baseline_kernel, no altered generated FNs. Any compile/lint/diagnostic
  unavailable/invariant failure blocks telemetry, not a reason to weaken tests.
- Produce private immutable artifact inventory for each fixture: exact raw and
  target/manifest/driver SHA256; real seed manifest/receipt digest; executable
  SHA, exact file size; actual compiler/flags and work-relative identity.
  Before/after each sample assert tested binary identity/hash/mode and expected
  generated source/driver bytes, regular files and no new unexpected effects.
  Read only known owned artifacts, no symlinks or TOCTOU-adversary guarantee.

## Exact recorded sample boundary, no timing-file abuse

The reviewed orchestrator creates a fresh **single-purpose Linux monitor process
per sample**. Use trusted Python spawn (stdlib multiprocessing spawn with an
explicit top-level target and args from parent, or equivalent one-shot
`python3 -I -S -B` reviewed monitor entry). The monitor is not a public generic
runner; it accepts only a parent-approved fixture/mode/gold index and owned
verified artifact identity, derives argument tuple from pinned prepared plan,
and runs no Git, parser, compiler, or other child processes before the sample.
The parent verifies actual checkout/prepared plan/artifact bytes before creating
the monitor and rechecks after results.

For each warm or measured sample the monitor calls, from verified code:

```python
# Actual bounded runner and frozen plan case, not a synthetic file read.
from blood_anything.cli import _run
from blood_anything.process_environment import runtime_environment
from host_observation import collect
raw_attempts = []
sample = collect(
    _run, verified_artifact_path, tuple(frozen_case["argv"]), fresh_owned_cwd,
    runtime_environment(), mode=approved_mode, measurement_case=frozen_case,
    emit_raw=raw_attempts.append,
)
```

This binds the exact argv, checks that the fresh monitor has zero earlier
reaped-child resource use, records monotonic parent wall around the actual
bounded `_run` 5-second invocation, captures the actual in-memory streams and
exit/error, preserves raw attempt, then verifies them. For the driver:
strict 11-count ASCII LF record, no stderr, exit0, independent warm/result
checksums, uint64 counters, elapsed>0 within 5 seconds and observed parent
wall +10 ms. For the exact CLI: its single exact i32 JSON wire, no stderr,
normal exit0. No generic user log path or manufactured telemetry. Read Linux
ru_maxrss for this direct reaped child only, plus child user/system CPU;
heap_bytes is cumulative internal allocation, distinct from RSS. Keep parent
and child resource claims separate.

The monitor returns fixed bounded UTF-8/ASCII JSON via an owned bounded socketpair, including
raw stdout/stderr hex, exact exit/error, actual wall/CPU/RSS, measured mode,
fixture/gold index, artifact hash and verified numeric metrics. Raw attempt is
returned even on verification failure; catch only to report explicit failure
and stop, not to manufacture a successful result. Parent validates strict
envelope and raw field types even on failure, and repeats `verify_record.verify` in memory against its own
plan, never trusts monitor JSON alone. Bound total frame (e.g. 300 KiB, enough
for two 65536-byte streams hex plus fields), exact one frame and status,
no arbitrary temp log path. Parent waits fixed watchdog > child deadline+abort
grace (12 sec), no unbounded read/wait or ignoring child exits. Exceptional
monitor hang: terminate only that owned monitor process, report cleanup
uncertain if direct child state cannot be proved, stop the experiment (no
unrelated process signals or new sample). Actual successful/direct ordinary _run is required to reap its own direct
process and close pipes; failures with uncertain cleanup are explicit, not
verified.

Record 7 driver samples ×15 frozen rows; driver warms 2k, times20k, then separate
per-call counter20k. Record five exact-CLI warm launches (not measured) and
21 measured fresh CLI launches per selected row, actual raw observations retained
in the private job-local ledger and matched safe records logged publicly. Do
not combine driver elapsed with CLI fresh response duration.
Stop immediately on any failed/timeout/unavailable/impossible sample and
retain completed raw records in the job-local ledger and publish safe matched
records or failure digest/status, not filtered medians or substitute retries.

Optional standalone exact-CLI binary profile only on fixed max row, deterministic
stdout checksum ON, bounded output and timeout; --alloc separate instrumented
diagnostic. No driver checksum bypass, no arbitrary profiler privileges, no
forced inline or alternate optimizer settings. A baseline is only baseline,
not a speedup or approval to alter generated artifacts. On future separately
approved optimization same host, same driver/flags/args, interleaved old/new
and exact correctness before measuring.

Deliver only approved public-safe authored evidence: exact immutable pins,
all strictly matched expected authored-case byte streams/statuses (including
the fixed mutant and transport-error wires), checked wrong-gold negative
summaries, validated numeric samples, scope/caveats and aggregate counts.
Unexpected source/native/monitor output is never public by a printable/path
heuristic: publish only fixed failure status and digest, not raw text or
malformed fields. Compiler/profile diagnostics always provide status, byte
counts and digests only; do not infer cleanliness from missing text. No raw
previews of arbitrary compiler output. The private raw ledger is job-local
and ephemeral: `raw_retained:true` means written and flushed during the job,
with `raw_retention:"ephemeral-runner-job"`; it does **not** promise later
access to raw receipts/unknown diagnostics after the hosted runner terminates.
Standard job logs retain only the approved records and digest/status subject
to service retention/truncation. There is no durable private artifact upload;
if logs are truncated or required records are missing, the evidence is
incomplete. No paid artifact storage dependency, native binaries, compiler
caches, raw host env or credentials. No public archive changes or branch push
without independent final audit and parent/root approval.
