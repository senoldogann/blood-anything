# Blood Anything

**Translate a program to Blood. Check what it actually does.**

Blood Anything migrates small Python, TypeScript and Rust programs to native
[Blood](https://github.com/anomalyco/blood) and checks the result. It rejects
programs it cannot translate. The goal is whole-project migration; the
[current profiles](#what-can-i-migrate) are much narrower.

## One real migration: nano-roman

The input was an [unmodified Python CLI](benchmarks/nano-roman/app_min.py);
the output was [generated Blood](benchmarks/nano-roman/automatic/main.blood).
For example, the native program converts `1587` to `MDLXXXVII` and
`MmCmXi` back to `2911`. Its converter was generated from the source
structure, not from a list of expected answers.

| What was measured | Result |
| --- | ---: |
| Inputs for which both programs matched the expected output, errors and exit status | **124 / 124** |
| Paired CLI process-response measurements | **1,080** |
| Median response, CPython → native Blood | **8.496 ms → 0.930 ms** |
| 95th-percentile response, CPython → native Blood | **12.580 ms → 1.630 ms** |
| Median of paired speed ratios | **9.172×** (conditional 95% bootstrap interval: 9.043–9.272×) |

The migration CLI checked 96 named cases. An independent check tested the
same binary against those 96 plus 28 additional cases that did not enter the
migration. Timing used 12 fixed inputs over three sessions on Linux x86-64.
It includes starting a new process and waiting for its output, **not** build
time or just the conversion algorithm. It is not a general Python-to-Blood
speedup, memory comparison or cost estimate.

[Reproduce the example](docs/DEMO.md) ·
[Inspect the CLI receipt](benchmarks/nano-roman/automatic-receipt.json) ·
[Read the raw evidence and timing protocol](benchmarks/nano-roman/automatic/README.md)

## A second real CLI: pylint-exit, a declared domain

The unmodified, MIT-licensed [pylint-exit original](benchmarks/pylint-exit/pylint_exit.py)
now has an automatic native migration of its admitted complete CLI entry.
The original file includes metadata, its parser, a mutable policy table and
stateful helper calls. All original initialization and reachable CLI code
are checked before the exact original bytes are run.

| Completed-process observations | Result |
| --- | ---: |
| 64 integer values × 16 flag combinations | **1,024 / 1,024** |
| Additional alias/order/duplicate/decimal-spelling cases | **18 / 18** |
| Total independent CPython/native/expected comparisons | **1,042 / 1,042** |

Only four named cases entered the migration; 1,038 more were independently
checked on the exported native target. The original source was initialized
and observed, unlike the earlier selected-function migration (which remains
separately archived with 192/192 typed observations). The native CLI rejects
20 tested outside-domain transports; no original error/help parity is claimed.

The result covers the declared mask domain 0–63 and exact admitted flags,
not the package/library API, unselected function bodies, arbitrary inputs
or every Python project. [Inspect scope, provenance, cases and evidence](benchmarks/pylint-exit/README.md).
No new speed claim is made.

## A real TypeScript function: es-toolkit sum

The [exact original MIT-licensed function](benchmarks/es-toolkit-sum/sum.ts)
from es-toolkit v1.39.10 is a separate, bounded typed-function benchmark.
The original file was observed in Node 24.24.0, using the exact admitted
bytes as an ESM module. Its independently specified integer-vector domain
has length 0–64 and elements 0–9999.

| Archived source-only observations | Result |
| --- | ---: |
| Named seed cases | **4 / 4** |
| Additional independent cases | **293 / 293** |
| Actual original source vs expected typed value, stderr and status | **297 / 297** |

The archived session did not compile or run a native executable. A separate
native conformance test checks the same valid case set and 25 target-only
invalid transports; source-only evidence cannot certify a native migration.
This is one unmodified exported function over its declared domain, not the
es-toolkit package or general JavaScript number semantics.
[Inspect provenance, license, goldens and source-only evidence](benchmarks/es-toolkit-sum/README.md).
No TypeScript speedup is claimed.

## Try it

From a checkout, configure the [pinned trusted Blood 0.0.28 toolchain](docs/TOOLCHAIN.md).
Use a reviewed input and a fresh output directory. The local verifier is
**not a security sandbox**; do not point it at arbitrary downloaded software.

```sh
work="$(mktemp -d)"
python3 benchmarks/nano-roman/prepare_automatic_cases.py --out "$work/cases.json"
python3 -m blood_anything migrate benchmarks/nano-roman/app_min.py \
  --profile python/ordered-ascii-table-cli/v1 --cases "$work/cases.json" \
  --out "$work/native" --blood "$BLOOD_ROOT/blood"
"$work/native/migrant" 1587   # MDLXXXVII
```

A successful run produces readable source, a native executable and a
`receipt.json` recording what was tested. To check the archived correctness
evidence **without installing Blood or executing either program**, run:

```sh
python3.13 -I -S -B benchmarks/nano-roman/automatic/verify_automatic_evidence.py
```

## What can I migrate?

| Source profile | Admitted scope |
| --- | --- |
| Python (default) | One `print` of a closed signed i32 arithmetic expression |
| [Python argv](docs/ARGV_PROFILE.md) | Guarded, bounded integer-input CLI with terminal branches |
| [Python table CLI](docs/TEXT_PROFILE.md) | Bounded greedy encoding and ordered ASCII prefix scanning |
| [Python bounded integer CLI](docs/BLOCK_PROFILE.md) | Pure functions, integer locals, branches and provably bounded loops over explicitly declared decimal inputs; includes a [team-authored runnable example](examples/block/weighted_flags.py) |
| [Python pure typed function](docs/DATA_PROFILE.md) | Selected pure function closure in a fully admitted declaration file; bounded typed tuples, strings and vectors; new typed JSON result transport (not original CLI equivalence) |
| [Python declared closure](docs/CLOSURE_PROFILE.md) | Exact selected pure declaration bytes from a larger admitted original source inventory; explicitly partial function migration, not full module/CLI equivalence |
| [Python owned-state CLI](docs/STATE_PROFILE.md) | Guarded positional integer CLI, checked unique local vector owner and row replacement, finite output fold and bounded original stdout/exit |
| [Python argparse-state CLI](docs/ARGPARSE_PROFILE.md) | Source-derived finite integer/store_true argument schema, explicit shared owner and ordered effects through checked helpers, valid-domain ordinary process output and exit |
| [Python whole-original CLI](docs/WHOLE_CLI_PROFILE.md) | Audited complete original initialization and compile-only diagnostics, independently proved reachable CLI with inert unused declarations; exact original source process on a finite declared integer/flag domain |
| [TypeScript](docs/TYPESCRIPT_PROFILE.md) | One `console.log` of a closed signed i32 arithmetic expression; signed-zero cases outside the profile are rejected |
| [TypeScript bounded data function](docs/TYPESCRIPT_DATA_PROFILE.md) | One admitted named export with pure scalar helpers and a bounded readonly dense integer-vector fold; exact original module function observation through a typed result protocol |
| [Rust](docs/RUST_PROFILE.md) | One `fn main()` with a `println!("{}", expr);` for a closed i32 expression; both the original and the generated program are compiled and run |

The Python core uses the standard library. The TypeScript profile requires
Node 24.12 or later within major 24 (CI pins 24.24.0) and the explicitly
installed TypeScript 6.0.3 parser. Rust
requires trusted rustc 1.85.1 and the explicitly built
[syntax frontend](rust_frontend/README.md), pinned to `syn` 2.0.98. These
profiles do not handle arbitrary source, packages, frameworks, databases,
network APIs or GUI applications.

For larger Python codebases, the [static project inventory](docs/PROJECT_INVENTORY.md)
and [Python project-plan diagnostic API](docs/PYTHON_PROJECT_PLAN.md) help
inspect a captured source root and separately reviewed selected graph. Neither
is a migration profile, CLI command, translator, or source/native runner.

## What does “verified” mean?

The translator admits the whole source before emitting Blood. Expected cases
are not input to the emitter. The verifier runs the original and native
candidate and compares stdout bytes, stderr bytes and exit status. The
receipt distinguishes an emitted file from a tested executable:

| Status | Exit | Meaning |
| --- | ---: | --- |
| `verified` | 0 | Both programs matched every named expectation |
| `failed` | 1 | Verification was attempted and did not pass |
| `unsupported` | 2 | The source is outside the profile |
| `not_run` | 3 | Adequate execution evidence is unavailable |

A successful verified export requires exit 0, a complete `receipt.json` and
a matching binary SHA-256. The executable and receipt are staged in the new
output directory and published without replacing existing names; the
filesystem must support same-directory hard links. A publication failure
returns exit 1 and may leave no receipt. If rollback itself fails, the
command reports the error and may leave files from the unsuccessful run.
Two separate final names are not a crash-atomic or power-loss-durable
transaction. Do not edit the output directory concurrently with migration.

Matching finite cases is not proof of equivalence for every input. Nor does
a local CLI receipt certify runtime isolation. For the archived nano-roman
binary specifically, a separate reviewer ran it in a target-only worker with
no Python or original source. The [manual baseline](benchmarks/nano-roman/README.md)
was a different artifact, not this automatic migration.

## Development

Start with `python3 -m unittest discover -s tests -v`. For full conformance,
set up [native compilers, the Node parser and the Rust frontend](docs/TOOLCHAIN.md);
run the separate Node and locked Cargo suites as documented. The
[native CI lane](https://github.com/senoldogann/blood-anything/actions/workflows/ci.yml)
requires actual compiler execution and no skips. Portable-only success is
not evidence of a native build.

[Architecture](docs/ARCHITECTURE.md) · [Roadmap](docs/ROADMAP.md) ·
[Benchmark protocol](docs/BENCHMARK.md) · [Execution policy](docs/SECURITY.md) ·
[Contributing](CONTRIBUTING.md)

## Attribution

This independent research preview is not affiliated with Anomaly's Blood
team or with other projects named Blood Anything. See the [research notes](docs/RESEARCH.md)
for prior art, including [lw-xiong/blood-anything](https://github.com/lw-xiong/blood-anything),
[Paint2Blood](https://github.com/haalp/paint2blood), [Rust Anything](https://github.com/erkamyaman/rust-anything)
and [Blood Web](https://github.com/anomalyco/blood-web). The [MIT license](LICENSE)
covers original repository code. External source and derivatives retain their
applicable upstream notices: [nano-roman](benchmarks/nano-roman/LICENSE) and
[pylint-exit](benchmarks/pylint-exit/LICENSE).
