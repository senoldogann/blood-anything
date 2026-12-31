# Automated nano-roman migration: bounded correctness proof

This evidence is independent from the manually implemented baseline and its separate timing measurements. Blood Anything's `python/ordered-ascii-table-cli/v1` profile admitted the unmodified, reviewed `nano-roman` CLI at upstream commit `eb9d9e51d3e53e709e2da712752a31df3e74676b`. The automatic frontend extracts ordered table tokens and weights, data-flow plans, output/progress certificates and argv behavior from the complete admitted AST. Neither the source filename nor known input/output cases choose the emitted candidate. The original source and full upstream MIT notice (Copyright (c) 2025 OZGUN UNLU) are canonical in the parent benchmark directory; they are not duplicated here.

The supported domain is bounded: 0–4 arguments, each at most 64 printable ASCII characters, the joined text at most 64 ASCII characters, decimal value <=999999. The generated plan has 13 rows, encoded output bound 1023 bytes (excluding newline) and decoded score bound 64000. Non-ASCII, larger values, package installation and arbitrary Python are outside the profile.

The public migration CLI built one candidate using the pinned Blood 0.0.28 compiler and verified all 96 independently specified manifest cases. A separate reviewer used exactly that CLI-exported native ELF, without another migration, in a target-only worker. In each of 124 unique argv cases (96 manifest cases plus 28 additional later cases), separate original-source and native-only worker results matched independently frozen stdout/stderr/exit observations: **124/124 original, 124/124 native, 124/124 exact pairs; zero mismatches**. Every expected and observed byte stream is recorded in hex in `automatic-observations-124.jsonl`. The 28 additional cases were not supplied to the migration manifest or emitter.

The exported artifact was a Linux x86-64 ELF with dynamic interpreter /lib64/ld-linux-x86-64.so.2 and only libc.so.6 (no RPATH/RUNPATH). SHA-256 `808feb06fb85e88b08727f4005795c8afff3a7e99ac7b39e459bf7103406ebc3`, not redistributed. The source-only worker had exact PIN source and minimal trusted CPython 3.13.5/runtime; the standalone native worker had the exact sealed ELF, trusted loader/libc/env helper, private tmpfs and stdio, no Python, original source, compiler, shell or host home/repository. The user/network/PID/filesystem namespaces, no capabilities, read-only inputs/root, minimal environment and output/deadline limits were as in the parent baseline's reviewed worker recipe. Each invocation used a fresh worker, 3-second wall deadline, 2-second CPU limit, 256 MiB address space, 1 MiB file limit, 64 FD limit, 8 MiB tmpfs and 4096-byte stream caps. Positive preflight cases are not counted. This is separate target-only evidence for this exact artifact; the original automatic CLI receipt correctly reports `runtime_isolation_verified: false`.

## Canonical input and archived proof

The canonical parent directory contains the one [original source](../app_min.py), [MIT notice](../LICENSE), [96-case oracle](../roman-gold-96.jsonl), [manifest converter](../prepare_automatic_cases.py) and [actual migration receipt](../automatic-receipt.json). They are not duplicated here. This directory contains the 28 additional records only, `automatic-extra-gold-28.jsonl` SHA-256 `c12886e29b99a90e7123fc9a02b803c3ab9aaac2bdc76c34af235624c31f3e7f`. Concatenating the canonical 96 JSONL bytes and these 28 bytes produces the exact frozen combined oracle SHA-256 `006c078024f03885b55914334f7c944dfb48e16f831e20403db96c7898979b64`. The converted original manifest SHA-256 is `c7a4ab68a33b95b87db74cbef5c5d74623b9eb2c7329d3e57958bb94956af387`. The original migration receipt SHA-256 is `c5c95ad548167be7a90606a7490c4cd2e66a763bd079e493b253c808469890b8`. Automatically emitted source and package manifest in this directory have SHA-256 `6cf51e5ea158c1003f297b85acf5750d3ca04ac574e73d007ef6e3f01068a8b4` and `21e3d18b0585c61c61ae0e05d059677c60c79d310cdda09e6bef398e0918ae79`, respectively.

The actual independent source/native observation JSONL hash is `de6209fd8ab7b2619835630437aff0a650dec320df7b92e366a3866fdf2f8405`. A separate reviewer matched all channels to the independent gold and original receipt; see `independent-correctness-verification.json`. Both source and derived Blood code retain the upstream MIT notice in the parent directory. Original evidence tooling belongs to Blood Anything under its root repository MIT license.

Verify the archived exact receipt, generated source, combined gold, manifest conversion and all 124 raw observations without executing any project:

```sh
python3.13 -I -S -B verify_automatic_evidence.py
```

This data-only verifier should report 124/124 matched. It verifies archived observations; it is not itself a new program run.

## Independent full CLI response timing (automatic artifact only)

The exact automatically generated ELF was measured separately from the manually implemented ELF. The fixed 12 inputs and paired schedule are the same as the manual protocol, but these are **new** measurements on the automatic artifact. Three fresh common sealed workers ran serially. Each session used 30 timed pairs per input (15 AB and 15 BA, pseudorandom order), plus five warmup pairs excluded from timing. All 1,080 timed pairs (2,160 timed invocations), plus 15 warmup pairs, matched independently expected stdout/stderr/exit. No failed, dropped or timed-out samples.

| Metric | Original CPython | Automatically generated Blood |
| --- | ---: | ---: |
| Median CLI process response | 8.496 ms | 0.930 ms |
| Nearest-rank p95 CLI process response | 12.580 ms | 1.630 ms |

Median per-pair source/target ratio: **9.172×**. The predeclared 10,000-resample paired bootstrap, stratified within fixed input/session groups, gives a conditional 95% interval **9.043–9.272×**. Individual session median ratios were 9.104×, 9.194× and 9.325×. Every individual timed pair favored the native process in this run; that does not guarantee future speedup. The independent recalculation reproduced all point estimates and obtained a separate bootstrap interval **9.037–9.272×** using seed 811247, consistent with Monte Carlo variation. See `independent-timing-review.json` and `paired-summary-three-sessions.json`.

This measures complete CLI process launch through wait and both channel captures, including Python startup, parsing and computation, with both sides sharing the same already-started common sealed worker. Worker setup, build and oracle computation were excluded. The common worker contains both original and target for fair timing and is not the independent target-only correctness proof. Page caches were not forcibly cleared.

Observed environment: Linux x86-64 kernel 6.18.64, glibc 2.41, CPython 3.13.5 for timing and independent source observations, AMD EPYC 9V74 shared-cloud environment, nine affinity-visible CPUs and approximately 10 GiB visible memory. The initial automatic CLI verification used CPython 3.12.16 and Blood 0.0.28 with Debian clang 19.1.7. CPU quota, dedicated-host load, peak RSS, compute-only throughput and cost were not measured. The conditional bootstrap interval describes this fixed workload/these sessions, not all machines/applications.

### Raw measurements and replay

- `paired-session-0.jsonl`: SHA-256 `547d282d3411e8db1e12ee4f9ad15454447cf01fa23b823330cd636658a66fce`
- `paired-session-1.jsonl`: SHA-256 `3774b9ff02dc6c479de87775a4e0a4e89ab5376eefcbb709613717bac7dc99e4`
- `paired-session-2.jsonl`: SHA-256 `63f9b6f44f2e537b7d53b7f3b89a273a05726535a36f87494ed733f6c291d7dc`
- `paired-summary-three-sessions.json`: SHA-256 `647cf0c531039b1e9440ab714a4536ac4062d7d6d8641daefdfb3d8699e963f8`. All corresponding .stderr files are empty. All 1,080 timed and 15 warmup pair rows are retained.

Data-only summary replay:

```sh
python3.13 -I -S -B ../verify_timing_summary.py automatic 0 1 2 > checked-summary.json
sha256sum checked-summary.json
```

The measured original timing driver, launcher and summary verifier SHA-256 values are retained in `metadata.json`; the public driver now requires exact read-only sealed paths and source/target/gold pins, the public launcher takes a fresh verified automatic output directory rather than an internal path, and the published summary verifier takes an optional new results directory without assigning archived machine data to a new run.

Use the supported data-only verification entry `../verify_timing_summary.py automatic` for archived or new results. The strict snapshot verifier requires POSIX directory-descriptor and no-follow support (the documented Linux/CPython timing environment; no weaker fallback) and refuses Python optimization (`-O` or `-OO`) before reading evidence. It takes one bounded regular-file capture of each fixed JSONL input, the corresponding empty `.stderr`, and the pinned canonical gold. It rejects duplicate or unknown JSON fields, booleans in integer fields, floating/nonfinite values, invalid identities, channel digests or statuses, incorrect warmup or exact seeded pair order, and intervals exceeding the serial 120-second worker envelope. It summarizes only the captured verified records with the pure statistics function from the exact digest-pinned historical summary script, never its original data reader or main. It rejects final-component symlinks, nonregular files and oversized inputs; these local capture checks are not a sandbox or protection against a hostile concurrent writer. Replay is tested on CPython 3.12/3.13; if a future runtime changes the pinned schedule algorithm, the validator fails closed rather than loosening the schedule. The earlier `summarize_roman_timing.py` remains unchanged solely for published provenance; direct invocation is historical and unsupported for new data. The original driver, launcher, metadata, gold, measurement archives and published summary bytes are unchanged. “Verified” fresh timing records are structurally and mathematically consistent with the pinned protocol and expected channel digests; this is **not** attestation that supplied measurements occurred, that reported hardware is authentic, or that a new speedup has been observed.

To obtain a new **automatically generated** candidate, follow the parent directory's [automatic migration reproduction command](../AUTOMATIC.md) using the reviewed pinned toolchain and canonical input/manifest. The timing launcher rejects mismatched source, manifest, emitted source, package, receipt or native artifact identity; it executes only the exact frozen ELF digest above from a sealed memfd in the isolated worker. A locally rebuilt binary with a different digest requires a new separately reviewed correctness and timing experiment, never a rewrite of these pins. No binary is redistributed.

From this directory, with a matching fresh verified migration output and a compatible preconfigured Linux environment:

```sh
python3.13 -I -S -B run_sealed_timing.py \
  --native-output /path/to/fresh/nano-roman-native \
  --output-dir /path/to/new-auto-timing
python3.13 -I -S -B ../verify_timing_summary.py automatic \
  --results-dir /path/to/new-auto-timing 0 1 2
```

An independent validation of the hardened public replay completed one new 360-pair session on the exact artifact with all observations matched; it is excluded from the archived 1,080 timing pairs. The nonsealed-path negative control was rejected. The common timing worker uses the same restricted profile as the manual timing replay: fresh namespace, read-only verified source/ELF/oracle/driver and runtime mounts, private tmpfs, no network/credentials/host home/shell; 3-second individual process timeout, 120-second worker deadline, 60-second CPU limit, 256 MiB per-process address-space limit and 1 MiB per-file limit. These were trusted, manually reviewed source/artifacts; no arbitrary project execution is promised.

## Claims not made

The original 96-case public CLI receipt and 124-case standalone worker observations are finite correctness evidence, not proof for all inputs or whole package APIs. The 28 extra cases were frozen after the original manifest and were not used for emission, not a secret blind benchmark. The only speed measurement is full process response for this exact automatically generated ELF and the fixed 12-case timing workload, **not** algorithm-only throughput, general Python-to-Blood speed, memory or cost savings. The separate manual 9.285× result is from another artifact and measurement series; these data are not a controlled direct performance comparison of manual versus automatic implementations.
