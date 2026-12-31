# nano-roman: manually implemented Blood baseline

This is **manual feasibility evidence**, not a result produced by Blood Anything's automatic profiles. The purpose is to establish a controlled real-program target for future automation and testing. This result is independent of the guarded integer demo shipped in Blood Anything.

## Source and target

The reviewed program is [ozgunlu/nano-roman v0.1.1 at commit eb9d9e51d3e53e709e2da712752a31df3e74676b](https://github.com/ozgunlu/nano-roman/tree/eb9d9e51d3e53e709e2da712752a31df3e74676b), a 21-line, dependency-free Python command-line converter. The unmodified 580-byte [app_min.py](https://github.com/ozgunlu/nano-roman/blob/eb9d9e51d3e53e709e2da712752a31df3e74676b/app_min.py) was read by a reviewer end to end; only this entry point was run, never the package installer or workflow. Its license is MIT, Copyright (c) 2025 OZGUN UNLU. The included original and Blood derivative retain the same full upstream license in this directory's single LICENSE file. The independently authored evidence helpers and documentation belong to Blood Anything under its repository MIT license.

| Material | SHA-256 |
| --- | --- |
| Original app_min.py (Git blob 4a1e59e13dba23935e71fb9f6d3eee42c17e295f) | `da906268fffe4ba021989168d87895c9b09b7418f1983e30449bd43ae7e146cf` |
| Single published LICENSE (verified identical upstream notice; Git blob 82cd950d09dc11346e4f9643be1e13a8e507bd8d) | `26d6023aa29464b9dd2d6915d5413c0040e622620422bf5c783f9bbbd15b846e` |
| target/main.blood | `8c7173daaeb13038eeaa08a6e1f78ce4740434840aa63eaba23fd0013a9ca73f` |
| target/package.blood | `b192f3ef621cb1b66c28ca37585eb5fb5e13320cb6366f103e230f800c4c9b08` |
| Tested ELF (not redistributed) | `37043630003842a44cbff0dbcf810480c442021d1d110a563dee099b1f142857` |
| Frozen independent 96-case gold JSONL | `46808e2aae204fb8f6247a24fb0e9ae0fa5cd6e3c82c0bbde26578520b21f3bd` |
| Exact observed source/target JSONL | `bde092e2e17fb5ecd5a134700703740c54e6246facf085962a5e22d6514976e6` |

The manually written Blood port retains the original greedy token processing, including noncanonical Roman prefixes, leading zeros, zero and blank arguments. It adds an explicit bounded input contract: 0–4 argv entries, each at most 64 printable ASCII characters, joined length at most 128, and decimal values at most 999999. Out-of-domain behavior is **not** claimed equivalent; the port rejects such inputs. Unicode digits/case handling, arbitrary-size integers and package/console-script installation are not covered. The underlying runtime libraries are not part of this source license.

## Independent observation

| Evidence | Result |
| --- | --- |
| Unique frozen argv cases | 96 |
| Original CPython vs expected stdout/stderr/exit | **96/96** |
| Native Blood vs expected stdout/stderr/exit | **96/96** |
| Exact original vs native process channels | **96/96** |
| Mismatches | 0 |

An independent agent selected the case set and froze expected results; the manual implementation and native artifact were pinned before the reviewer ran it. The 96 cases comprise 80 representative canonical/mixed selections and 16 earlier independently checked edge cases (not 96 secret holdouts). They cover both canonical directions, upper/lower/mixed case, and malformed, zero, sign, empty and multi-argument variations. Every expected and observed stream and exit code is recorded in `observations-96.jsonl`, using hex for raw bytes. The source, license, Blood source, manifest, native ELF and oracle hashes were checked before and after the run. Positive worker preflights are not counted as additional cases.

## Environments and exact replay

Observed platform: Linux x86-64 kernel 6.18.64; glibc 2.41; CPython 3.13.5; Bubblewrap 0.12.0 and util-linux unshare 2.41.5. The candidate was built with reviewed Blood 0.0.28, archive SHA-256 `6722f48ec0407017595c0539682077132385607710f1657e3766884a6483365b`, compiler reply `blood 0.0.28 (#de7e0ab5, store vintage #b6a0044a)` and trusted Debian clang 19.1.7. Consult the Blood Anything pinned toolchain guide. The original source was run as `python3.13 -I -S -B /input/app_min.py <argv>`, not imported into the harness.

A fresh reconstruction was also independently tested on the matching Linux toolchain. It reproduced the frozen ELF **byte for byte** (SHA-256 `37043630003842a44cbff0dbcf810480c442021d1d110a563dee099b1f142857`) and all 96 exact observations (JSONL SHA-256 `bde092e2e17fb5ecd5a134700703740c54e6246facf085962a5e22d6514976e6`). See `rebuild_receipt.json`.

The executable is **not redistributed**. Obtain the [pinned official Blood release archive](https://github.com/anomalyco/blood/releases/tag/v0.0.28) separately. For this reproducible Linux toolchain, obtain these exact Debian amd64 binary packages from the trusted Debian package archive and verify their signed repository metadata:

| Debian package filename | SHA-256 |
| --- | --- |
| [clang-19_19.1.7-3+b1_amd64.deb](https://packages.debian.org/trixie/clang-19) | `bbb74458d782b7792b61b0eed92746df5e6d033778c045cf8c2b3835b7c4efc4` |
| [libclang-cpp19_19.1.7-3+b1_amd64.deb](https://packages.debian.org/trixie/libclang-cpp19) | `a7d2b6df51050834f6ea5c0d5e34869c2298b0bcdaa91eff17ba3db2cd545c47` |
| [libclang-common-19-dev_19.1.7-3+b1_amd64.deb](https://packages.debian.org/trixie/libclang-common-19-dev) | `4018e40e2d4144fe38c45822e68cca63c1bf6c7872c3073ebb262ad4b2f9b8bc` |

This recipe additionally requires a compatible trusted Linux x86-64 system with Python 3.13, Bubblewrap, util-linux, GNU core utilities, dpkg-deb, binutils/readelf, libLLVM 19, GCC development files and libc headers already installed. No package install scripts are run. From this evidence directory, choose a writable cache parent outside all source checkouts and TMPDIR:

```sh
mkdir -p "$HOME/.cache/blood-manual-rebuild"
python3.13 -I -S -B rebuild_and_replay.py \
  --archive /path/to/blood-0.0.28-linux-x86_64.tar.gz \
  --clang-debs /path/to/reviewed-debian-packages \
  --scratch-parent "$HOME/.cache/blood-manual-rebuild" \
  > rebuild-observations.jsonl
sha256sum rebuild-observations.jsonl
```

The helper verifies archive sizes and hashes before extraction; runs only the exact pinned compiler against the reviewed source and manifest inside a fresh additional offline worker with read-only inputs, private cache/output directories, 120 s command deadline, 90 s CPU limit, 4 GiB per-process address-space limit and 256 MiB per-file limit; checks the generated ELF metadata and then passes its exact bytes to the target-only worker. It does not accept a user-supplied executable. The fresh binary digest is reported separately from the original frozen digest and hash equality is recorded, not assumed. Different environment builds may produce different ELF hashes; if the freshly rebuilt reviewed candidate passes, that is a new bounded receipt, not a rewrite of the frozen observation. If namespace setup, archive validation, compilation or observation fails, stop and investigate; do not lower platform restrictions.

The separate `replay.py` exactly replays the original observed binary only if the matching ELF is already locally available at `target/nano-roman`; a hash mismatch fails closed. It is not necessary to download an unreleased binary to reproduce the experiment, because the fresh rebuild recipe above executes from verified toolchain archives.

The observed worker recipe uses a fresh unprivileged user/network namespace and a nested Bubblewrap filesystem/PID/IPC namespace, sharing **only the newly isolated network**. It clears the environment, drops all capabilities, disables further user namespaces, rejects failed setup, binds the exact pinned source or executable from sealed memory read-only, remounts root read-only, and gives each process an 8 MiB private tmpfs. There is no host home, repository, credential socket, or network access. Per-process wall deadline 3 s (outer harness 4 s), CPU 2 s, address space 256 MiB, file size 1 MiB, 64 open file descriptors and 4096-byte stdout/stderr caps; normal and deadline child cleanup were independently checked with a synthetic detached child. Input code had been manually reviewed to have no subprocess/filesystem/network effects. These controls are defense in depth on an already sandboxed cloud executor, **not** a general arbitrary-code sandbox; no separate aggregate process/memory cgroup quota was established, so unknown project execution remains disabled.

The target-only worker contains just the pinned ELF, `/lib64/ld-linux-x86-64.so.2`, libc.so.6 and a trusted env launcher, with private tmpfs and stdio. ELF metadata showed only the dynamic loader and libc, no RPATH/RUNPATH. No Python, original script, source tree, Blood compiler, shell or host filesystem is mounted into this target worker. This is actual standalone execution evidence for the frozen **manual** candidate and observed 96 cases, not certification for every possible target or for Blood Anything's current automatic runner.

## Full CLI process-response timing (manual baseline only)

After the target-only correctness gate, an independent team benchmarked the exact same original script and frozen native executable inside **three fresh, common sealed workers**, one session at a time. Both implementations shared the same worker, cwd, clean subprocess environment and limits. The monotonic timer spans process launch through wait and capture of both streams, including interpreter startup, parsing and computation. Worker/namespace initialization, building and correctness-oracle computation were outside the timed interval. Page caches were not forcibly cleared.

Fixed workload: 12 named inputs from the independent 96-case gold, 30 pairs per input per session, 15 AB and 15 BA in each input/session group, pseudorandom order. Five warmup pairs per session were checked but excluded from timing. All 1,080 timed pairs (2,160 timed invocations), plus 15 warmup pairs (30 invocations), matched expected stdout/stderr hashes and normal exits. There were no dropped, timed-out or failed samples.

| Metric | Original CPython | Manual Blood |
| --- | ---: | ---: |
| Median CLI process response | 7.788 ms | 0.854 ms |
| Nearest-rank p95 CLI process response | 14.661 ms | 1.690 ms |

Median **per-pair** source/target time ratio: **9.285×**. A 10,000-resample paired bootstrap, stratified within fixed input/session groups, gives a conditional 95% interval of **9.162–9.396×**. The individual session median ratios were 9.089×, 9.222× and 9.495×. Two of 1,080 individual pairs favored the Python process; all samples remain in the denominator. The pooled figure weights the same 12 fixed inputs equally, with 90 pairs per input. The interval quantifies uncertainty conditional on this observed workload and three sessions, not variation across machines or all applications.

Hardware observed: shared cloud Linux x86-64 on AMD EPYC 9V74, nine affinity-visible CPUs and approximately 10 GiB visible memory. CPU quota, sustained machine load, peak RSS and compute-only throughput were **not** established. The comparison is not a dedicated-machine test, not a byte-for-byte source language benchmark for all software, and not a performance result for automatic migration. In particular it includes CPython process startup and does not establish a 9.285× faster conversion algorithm.

### Raw measurements and independent recalculation

All recorded rows (including warmups) are retained, without private terminal output:

- `paired-session-0.jsonl`: SHA-256 `81ab2a5a48107dbe1995a960f26215b4d09da72cdeea200d0ccb9971fec0342f`
- `paired-session-1.jsonl`: SHA-256 `43f34b0f4075c23ea470e7363085e5747b3977f5ff2ad149f95ea9bf8fd6911b`
- `paired-session-2.jsonl`: SHA-256 `bcae19e7c4095584b29f6f936fab0334e9ccaa4ae5d74c0be07acbc4c851855e`
- `paired-summary-three-sessions.json`: SHA-256 `cd8faf3b352277a5dda5cd7ab8c8d20217db0b23a97688449cc3a599467e6b78`. It includes per-case and per-session latency distributions and paired ratios. The corresponding .stderr files are empty.
- `protocol-plan.md` is the historical pre-run plan, not an additional completed result.

A separate reviewer recomputed every raw observation against the gold manifest, unique case/repeat pairs, warmup count, AB/BA counts, medians, nearest-rank p95 and paired ratios. A separate 10,000-resample conditional bootstrap with seed 811247 produced the same interval. See `independent-timing-review.json`. To verify and summarize the archived measurements:

```sh
python3.13 -I -S -B verify_timing_summary.py manual 0 1 2 > checked-summary.json
sha256sum checked-summary.json
```

This should reproduce the archived summary hash. The archive's exact timing-driver SHA-256 was `0d4ed6ba7c6b76750068631ef7ffc1e774213543dc93d2a3936c024beda6c909`; the published driver hardcodes the already enforced original-source digest and requires exact read-only sealed worker paths, and its launcher uses relative evidence paths rather than private scratch paths. They measure the same process boundaries, input schedule, and observation channels. The archived driver/launcher/verifier hashes and published replay script hashes are recorded in `metadata.json`.

Use the supported data-only verification entry `verify_timing_summary.py manual` for archived or new results. The strict snapshot verifier requires POSIX directory-descriptor and no-follow support (the documented Linux/CPython timing environment; no weaker fallback) and refuses Python optimization (`-O` or `-OO`) before reading evidence. It takes one bounded regular-file capture of each fixed JSONL input, the corresponding empty `.stderr`, and the pinned canonical gold. It rejects duplicate or unknown JSON fields, booleans in integer fields, floating/nonfinite values, invalid identities, channel digests or statuses, incorrect warmup or exact seeded pair order, and intervals exceeding the serial 120-second worker envelope. It summarizes only the captured verified records with the pure statistics function from the exact digest-pinned historical summary script, never its original data reader or main. It rejects final-component symlinks, nonregular files and oversized inputs; these local capture checks are not a sandbox or protection against a hostile concurrent writer. Replay is tested on CPython 3.12/3.13; if a future runtime changes the pinned schedule algorithm, the validator fails closed rather than loosening the schedule. The earlier `summarize_roman_timing.py` remains unchanged solely for published provenance; direct invocation is historical and unsupported for new data. The original driver, launcher, metadata, gold, measurement archives and published summary bytes are unchanged. “Verified” fresh timing records are structurally and mathematically consistent with the pinned protocol and expected channel digests; this is **not** attestation that supplied measurements occurred, that reported hardware is authentic, or that a new speedup has been observed.

A fresh timing reproduction uses the same pinned compiler/toolchain archives as correctness reconstruction. The launcher constructs a fresh binary from the exact reviewed source/manifest and **refuses timing** unless its SHA-256 matches the archived tested ELF. It never accepts a user-supplied executable. An additional common offline worker receives only the exact pinned source, native ELF, gold, timing driver and read-only Python/runtime resources. Its timing loop runs serial processes, individually constrained to a 3 s timeout; worker deadline 120 s, CPU limit 60 s, 256 MiB per-process address-space limit and 1 MiB per-file limit. All worker setup is outside the stopwatch. The fixed source and target are manually reviewed; this is not a generic untrusted workload runner.

```sh
python3.13 -I -S -B run_sealed_timing.py \
  --archive /path/to/blood-0.0.28-linux-x86_64.tar.gz \
  --clang-debs /path/to/reviewed-debian-packages \
  --scratch-parent "$HOME/.cache/blood-manual-rebuild" \
  --output-dir /path/to/new-timing-output
python3.13 -I -S -B verify_timing_summary.py manual \
  --results-dir /path/to/new-timing-output 0 1 2
```

The hardened public replay was also independently exercised for one new 360-pair session, all observations matched; this validation run is excluded from the archived 1,080 timing pairs. A direct nonsealed-path invocation was rejected. New runs produce new measurements, not guaranteed reproduction of nanosecond samples. The common worker includes Python and source for fair comparison; it is **not** the target-only proof. That proof is the separate exact 96-case run above. Rebuild and timing failures must be reported, not omitted.

## Claims not made

No automatic translation result or speedup from Blood Anything is established by this **manual** candidate. No universal cross-language or full-package equivalence, arbitrary-project safety, full-domain proof, compute-only speedup, throughput, memory improvement or monetary saving is established. The narrow, full-process CLI response ratio above is the only performance measurement; any future automatic candidate must be verified and measured independently.
