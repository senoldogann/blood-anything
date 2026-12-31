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
stdout, stderr and exit observations across multiple named argv cases. The
optional [TypeScript profile](docs/TYPESCRIPT_PROFILE.md) admits one whole
`console.log(<closed integer expression>)` program using the pinned official
TypeScript parser; it checks JavaScript-specific signed-zero and numeric bounds
before using the same Blood backend. The optional [ordered ASCII table CLI
profile](docs/TEXT_PROFILE.md) recognizes bounded greedy encoding and
ordered prefix scanning; it automatically migrated the independently reviewed
real [nano-roman](benchmarks/nano-roman/AUTOMATIC.md) command under its declared
input domain and matched all 96 frozen source/native observations. The optional
[Rust profile](docs/RUST_PROFILE.md) admits one whole Rust `main` with a closed
i32 `println!` expression, recognizes its source-language signed-min semantics,
and builds both actual original Rust and generated Blood native programs.
Arbitrary Python, TypeScript or Rust, frameworks, package dependencies,
databases, network APIs and graphical applications remain outside these profiles.

The tool generates readable Blood source and records what was verified. The
core is Python 3.12 and needs no third-party Python packages. The optional
TypeScript profile needs a trusted Node 24 installation and the explicitly
installed parser dependency. The optional Rust profile needs trusted pinned
rustc 1.85.1 and the explicitly built parser sidecar. A trusted Blood 0.0.28 compiler is needed to attempt native execution; see the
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

For the closed TypeScript example, explicitly install its locked parser first:

```sh
npm ci --ignore-scripts --no-audit --no-fund
python3 -m blood_anything migrate examples/typescript/calculation.ts \
  --profile typescript/closed-i32-log/v1 \
  --out typescript-native --blood /path/to/blood
```

For the real reviewed `nano-roman` entry point, generate the manifest from its
canonical frozen oracle and run the bounded automatic profile:

```sh
python3 benchmarks/nano-roman/prepare_automatic_cases.py --out nano-roman-cases.json
python3 -m blood_anything migrate benchmarks/nano-roman/app_min.py \
  --profile python/ordered-ascii-table-cli/v1 \
  --cases nano-roman-cases.json \
  --out nano-roman-native --blood /path/to/blood
```

For the closed Rust example, explicitly build the [trusted Rust parser
sidecar](rust_frontend/README.md), then use the pinned actual compiler:

```sh
python3 -m blood_anything migrate examples/rust/calculation.rs \
  --profile rust/closed-i32-print/v1 \
  --rustc /path/to/actual/rustc \
  --rust-frontend /path/to/blood-anything-rust-frontend \
  --out rust-native --blood /path/to/blood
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

The Python test suite exercises the transformations and evidence contracts;
TypeScript integration cases need the locked local Node/parser setup. Run the
separate parser conformance suite with `node --test tests/test_typescript_frontend.mjs`.
Rust cases need the reviewed [sidecar build](rust_frontend/README.md) and pinned
actual rustc; use the sidecar's locked offline Cargo tests as well. Native tests
require the trusted compiler. CI's native lane requires **all**
conformance tests to run; a local green run with skipped tests is not evidence
of a native Blood build or a performance improvement.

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
- [Closed TypeScript profile and its numeric boundaries](docs/TYPESCRIPT_PROFILE.md)
- [Closed Rust profile and its native source build](docs/RUST_PROFILE.md)
- [Ordered ASCII table CLI profile](docs/TEXT_PROFILE.md)
- [First automatic real-entry evidence](benchmarks/nano-roman/AUTOMATIC.md)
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
