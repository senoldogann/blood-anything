# Pylint-exit selected function closure benchmark

Scope: the initial literal table and three pure function roots on the exact
integer input domain 0–63. This does **not** migrate, run, or test the full
pylint-exit CLI, its parser, flag-driven mutation, doctests, module initialization,
external callers, or arbitrary other input domains.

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

