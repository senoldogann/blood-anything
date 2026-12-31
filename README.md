# Blood Anything

**Migrate software to Blood. Keep its behavior. Measure the result.**

Blood Anything is an experimental, independent migration and verification tool.
Its long-term goal is to move complete programs, from any source language, to
[Blood](https://github.com/anomalyco/blood) while preserving observable behavior
and measuring performance. It is not a universal transpiler today.

## Current scope

The default profile deliberately handles a whole, single-file, dependency-free
Python program consisting of `print(<closed integer expression>)`. It accepts
integer literals, parentheses, unary `+`/`-` and binary `+`, `-`, `*`,
with each intermediate and literal in signed 32-bit range. Source is limited
to 4,096 characters at expression depth 32.

The optional [argv profile](docs/ARGV_PROFILE.md) admits a second narrow Python CLI
shape: exact argument-count and decimal guards, checked integer arithmetic, and
terminal branches. It builds one candidate and compares independently supplied
stdout, stderr and exit observations across multiple named argv cases. Arbitrary
Python, TypeScript, Rust, frameworks, package dependencies, databases, network
APIs and graphical applications remain outside these profiles.

The tool generates readable Blood source and records what was verified. The
core is Python 3.12 and needs no third-party Python packages. A trusted Blood 0.0.28 compiler is needed to attempt native execution; see the
[pinned toolchain guide](docs/TOOLCHAIN.md). Blood is evolving rapidly, so a
new compiler version is not presumed compatible.

## Try it locally

From the repository root, create a small, trusted example:

```sh
printf '%s\n' 'print(18)' > example.py
python3 -m blood_anything migrate example.py --out example-blood
```

With a trusted, locally available Blood compiler, use the same command with a
fresh output directory:

```sh
python3 -m blood_anything migrate example.py \
  --out example-native --blood /path/to/blood
```

For an input-dependent, team-authored example with a separate case manifest:

```sh
python3 -m blood_anything migrate examples/argv/quantity.py \
  --profile python/argv-small-int/v1 \
  --cases examples/argv/quantity.cases.json \
  --out quantity-native --blood /path/to/blood
```

Choose a new, nonexisting output directory under an existing parent. A
successful translation writes `main.blood` and `package.blood`; inspection of
`receipt.json`
distinguishes generation from execution evidence. Do not treat generated source
as a working native application solely because it was emitted.

| Receipt status | Exit code | Meaning |
| --- | ---: | --- |
| `verified` | 0 | Source and target observations match every named expected case. |
| `failed` | 1 | The migration attempted verification and did not pass. |
| `unsupported` | 2 | The input lies outside the implemented contract. |
| `not_run` | 3 | Adequate execution evidence is unavailable, e.g. no compiler. |

A nonzero exit is intentional for an unverified outcome. A passing named case
is not a proof of equivalence for all possible inputs, and the initial local
harness does not certify target-only runtime isolation. Do not supply untrusted
executables or run downloaded projects through the local harness.

## Development and validation

```sh
python3 -m unittest discover -s tests -v
```

The standard-library tests exercise the supported transformations and evidence
contracts without requiring the native compiler; the native lane skips unless
explicitly configured with a trusted compiler. A green run with skipped tests is
not itself evidence of a native Blood build or a performance improvement.

The intended release standard is conservative:

- Separate translation, native build, execution and independent comparison.
- Reject unsupported semantics explicitly; never relabel fallback execution
  of the source as a full migration.
- Compare observable output and exit behavior, not source-code resemblance.
- Test real, licensed projects in isolated environments with pinned toolchains,
  independent cases and recorded limitations.
- Publish reproducible before/after correctness, latency, throughput and memory
  measurements. Report regressions and missing coverage as well as improvements.

## Project documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Input-dependent CLI profile and case manifests](docs/ARGV_PROFILE.md)
- [Pinned toolchain and native test command](docs/TOOLCHAIN.md)
- [Research and reuse decisions](docs/RESEARCH.md)
- [Roadmap](docs/ROADMAP.md)
- [Benchmark method](docs/BENCHMARK.md)
- [Execution and security policy](docs/SECURITY.md)
- [Contributing](CONTRIBUTING.md)

## Attribution and license

This independent project is not affiliated with the Blood language team or with
other projects named Blood Anything. The following projects inform the broader
design and comparison:

- [Blood language](https://github.com/anomalyco/blood)
- [Blood Anything (lw-xiong)](https://github.com/lw-xiong/blood-anything)
- [Paint2Blood](https://github.com/haalp/paint2blood)
- [Rust Anything](https://github.com/erkamyaman/rust-anything)
- [Blood Web](https://github.com/anomalyco/blood-web)

The [MIT license](LICENSE) covers this repository's original code. Any external
source or benchmark data retains its own license and attribution requirements.
