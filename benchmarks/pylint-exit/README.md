# Pylint-exit: original valid-domain CLI and selected function evidence

Two distinct automatic migration milestones use the same pinned upstream
file and MIT notice. The newer whole-original CLI result tests actual
module initialization and the complete admitted command path over a
finite integer/flag domain. The older selected-function result remains
separately archived, with its narrower scope.

## Whole original valid-domain CLI

The [whole-original CLI profile](../../docs/WHOLE_CLI_PROFILE.md) admits the
complete original 7,449-byte file, including inert metadata, reviewed
stdlib initialization, all function declarations and the exact main guard.
The static inventory covers all 34 original physical spans, including the
19 top-level declarations. Eight function bodies are reachable, while
`show_workings` and `test` are inactive declarations, not lowered API
functions. Both the primary and an independent checker verify initialization,
the exact selected declaration spans, dependencies, schema, typed state and
bounded process output. The entire original must compile without diagnostics.

The independent gold is a table/subset-derived oracle for all 64 possible
masks and every one of the 16 combinations of the four declared flags. It
models flag-driven severity changes and ordered messages, preserving exact
spaces, blank lines, stderr and process exit. Eighteen additional distinct
argv spellings exercise exact aliases, ordering, duplicate flags and bounded
decimal spelling. The gold never enters code generation.

| Frozen input | SHA-256 |
| --- | --- |
| [Canonical 1,024 expected observations](cli-canonical-1024.jsonl) | `2baf3509568da590f9b7e49419efe148cb2c52d41baa06b3de728045ecf96853` |
| [Additional 18 expected observations](cli-extra-18.jsonl) | `aa28fdf3b5fd2e133a158640a22e8558f722325bcc64997edb4f6b8c97693d61` |

Actual CPython and pinned Blood 0.0.28 matched **1,042/1,042** independently
expected completed-process outcomes: four named seed cases entered migration,
then 1,038 further observations checked the exported native executable.
The source observation uses the exact original byte snapshot, not the
6,611-byte analysis projection. The separate independent acceptance test
observes the pinned complete original file from a private working directory.
Exact target-only refusals for 20 outside-domain transport examples were
checked (status 126); the original was not executed on those invalid inputs.

| Artifact identifier | SHA-256 |
| --- | --- |
| Original source | `0ca1cbd0fd287a5cc93f425835f02e70e2dd10c2d3a200e96f8d9986587e8d71` |
| Original-byte inventory | `41af881d2f86a5f194e2f00861535d507e9846c73cb929f77eb5a3cf6d7c7812` |
| Analysis projection (not executed) | `4bcc37f76ee62ebff7ca0930e59e3e4338a520b530f3df5fd9b464eee6b6464a` |
| Generated Blood source | `993ef6753a93424e18706f5fcaf265355a649581ae1e52e2af5fe9b5569a683e` |
| Tested native binary (not distributed) | `b506b356536db28c75e71aa3378dd2885b078569094a988db375561ff38ebd9c` |

This is valid-domain complete CLI comparison, not equivalent argparse
help/errors, full package migration, arbitrary input behavior, all library
functions or target-only sandbox verification. No timing comparison was
performed. Keep the upstream MIT notice with derivatives.

### Inspect and reproduce the whole-CLI result

The [data-only whole-CLI archive](cli-evidence/manifest.sha256) identifies
six payload files; the manifest's own SHA-256 is
`8e2224e900e642de8fe9f071ebdf575942023c0ff2677175f445da649bcffd43`.
It includes the original static module inventory, actual migration receipt,
four-case seed, 1,042 expected/source/native observations, 20 native-only
refusals and summary. The archived binary hash identifies the tested artifact;
no executable, executable projection or duplicate original file is included.

Check the archived records without running either program:

```sh
python3 -m unittest discover -s tests -p test_pylint_exit_cli_archive.py -v
```

For the exact reviewed original only, configure the
[pinned trusted compiler](../../docs/TOOLCHAIN.md), then reproduce the
four-seed migration from the repository root:

```sh
work="$(mktemp -d)"
python3 -m blood_anything migrate benchmarks/pylint-exit/pylint_exit.py \
  --profile python/argparse-whole-cli/v1 --arg-count 1 --max-arg-value 63 \
  --cases benchmarks/pylint-exit/cli-evidence/seed.json \
  --out "$work/native" --blood "$BLOOD_ROOT/blood"
```

The [independent acceptance test](../../tests/test_pylint_exit_cli_native.py)
checks the exact source/license pins, dual static proof, original input
and projection bytes before observation, all 1,042 frozen original/native
outcomes and the native-only refusals. Run it with the trusted
`BLOOD_ANYTHING_REAL_COMPILER` and toolchain environment configured:

```sh
python3 -m unittest discover -s tests -p test_pylint_exit_cli_native.py -v
```

A missing compiler causes the native test to skip locally; the required
native CI job must execute it with no skips. This test is intentionally
specific to the exact reviewed upstream source and declared domain. It is
not permission to execute arbitrary downloaded modules.

## Historical selected function closure

Scope: the initial literal table and three pure function roots on the exact
integer input domain 0–63. **This older milestone only** did not migrate,
run, or test the full pylint-exit CLI, its parser, flag-driven mutation,
doctests, module initialization, external callers, or arbitrary other input
domains.

## Source and independent expected cases

The upstream repository is [jongracecox/pylint-exit](https://github.com/jongracecox/pylint-exit).
The [v1.2.0 release source pin](https://github.com/jongracecox/pylint-exit/tree/b369e9d655beb9ea74d3228decf611804d9b76f4)
is commit `b369e9d655beb9ea74d3228decf611804d9b76f4`. Its source's
internal version string is literally `1.1.0`; it is not rewritten here.
The upstream MIT license and copyright notice are preserved verbatim.

| Artifact | SHA-256 |
| --- | --- |
| `pylint_exit.py` | `0ca1cbd0fd287a5cc93f425835f02e70e2dd10c2d3a200e96f8d9986587e8d71` |
| `LICENSE` | `8180820a55420f040fa2524461cc9f7b816f23683514b808e08c0f50dfd8d487` |
| `decode-all64.json` | `8b0d7e496659c632f95c793841161a1aa7c39b63aaa788e6f998e92e83b3ae09` |
| `get_messages-all64.json` | `e788bbe5757af5b0f5da7169ec24e9901432bd2ff5f9ee87878216c20fd23ff6` |
| `get_exit_code-all64.json` | `f3ad61f82c0535f48f9810b203104aac1c7da6464b65c21790b9b60b68252bb3` |

The expected data was frozen independently before native migration. The
oracle enumerates all 64 distinct subsets of the six literal table bit
weights (1, 2, 4, 8, 16, 32), orders selected entries by weight, preserves their
integer policy flags, and marks a failure policy result precisely when weight
1 or 32 is selected. It never uses the upstream implementation's binary
formatting, reversal or zip comprehension. These are 64 expected observations
per root, for 192 total; 48 of the 64 `get_exit_code` return values are 1.
The latter integer is a function return value in JSON, **not** the process
exit status of the migration transport.

The native acceptance test supplies only masks 0 and 63 to each migration.
The other 62 distinct cases per root are exercised independently on the
exported binary. All cases are public regression data, not secret holdouts or
proof of process sandboxing. These fixtures record correctness, not a speed
comparison. The canonical original is kept here once; no generated binary is
checked in.

## Observed correctness

The independently reviewed and byte-pinned closures were compiled with the
actual pinned Blood compiler and observed in separate fresh subprocesses with
a minimal runtime environment. Each admitted closure's exact reconstructed
SHA-256 was checked before source observation; the full module was not
initialized. The independent acceptance test matched the original selected
declaration results and native Blood results against the expected typed wire
for **192/192** observations (64 per root; **186** not supplied to migration).

| Selected root | Extracted declaration SHA-256 |
| --- | --- |
| `decode` | `85056983b3045002ac6e72c4e8048d55a5bc28a6c0d593ec0570d5db1c378193` |
| `get_messages` | `0167876a0664edc3f4dace814a375beae44682f2eb3d6296a03f728cfd4e3d55` |
| `get_exit_code` | `653832456ba6be1a380c60288301f078f9a2867fac9c7634168abe92451c68c9` |

This is a finite-domain selected-function result, not a complete application
migration. No timing or acceleration conclusion follows from this result.

## Archived observations

The [data-only evidence manifest](evidence/manifest.sha256) identifies the
13 retained payload files (manifest SHA-256
`1402e7f9829e8663aa9e2b6af6699e8273c36394a2ab97d1bf7740ac41bd5f25`).
For each root, the exact two-case seed, actual migration receipt, selected
closure inventory and 64 source/native/expected observations are retained
alongside a [summary](evidence/summary.json). The binary hashes identify
observed native artifacts; those binary files are not included. No raw
external source execution is needed to inspect the archive. From the repository
root, the data-only archive check is:

```sh
python3 -m unittest discover -s tests -p test_pylint_exit_archive.py -v
```

To reproduce the selected native observations, configure the [pinned trusted
toolchain](../../docs/TOOLCHAIN.md) and run the reviewed
[`test_pylint_exit_independent.py`](../../tests/test_pylint_exit_independent.py)
native acceptance test.

