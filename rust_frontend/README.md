# Rust frontend sidecar

This is the syntax-only frontend for `rust/closed-i32-print/v1`. It does not
compile, expand macros, or execute the input. The migration CLI must compile
the **same admitted source bytes** with a separately trusted Rust compiler,
build the generated Blood candidate, and compare both native processes to an
independent expected observation. Parser acceptance is not verification.

## Admitted profile

```rust
fn main() {
    println!("{}", 6 * (9 - 2));
}
```

Only one inherited-visibility, attribute-free `fn main()` with an empty
signature and exactly one unqualified, parenthesized `println!` macro statement
is allowed. The format token is exactly `"{}"`; a trailing macro comma is
optional and the statement semicolon is required. The argument contains only
canonical decimal integer literals (optional exact `i32` suffix), parentheses,
unary minus, and binary addition, subtraction and multiplication. Every
intermediate is checked as signed i32. Rust's direct/grouped negative minimum
literal is representable, but negating an already evaluated minimum is not.
Other suffixes, underscores, alternate bases, leading-zero literal spellings,
imports, attributes, arbitrary macros, calls and other syntax are unsupported.

The input is at most 4,096 bytes of printable ASCII plus tabs and line breaks.
Conservative preflight limits all ASCII punctuation to 96, even in comments,
and both source AST depth and normalized arithmetic IR depth to 32. These bounds intentionally reject some
otherwise valid Rust. This is a restricted source profile, not a full Rust
compiler or a sandbox for arbitrary Rust.

## Build the trusted parser explicitly

Use Rust/Cargo **1.85.1** for the supported compiler lane. Verify the actual
compiler binary, not a rustup shim or a compiler discovered in the input
project. `rustc --version --verbose` must report release `1.85.1` and commit
`4eb161250e340c8f48f66e2b929ef4a5bed7c181`. The sidecar is built from this
trusted directory, never from an input Cargo project. Use a private
`CARGO_HOME`/`CARGO_TARGET_DIR`, a trusted PATH and no inherited compiler
wrappers, flags, preload variables or untrusted Cargo configuration.

For a machine that already has the pinned trusted toolchain, run from this
`rust_frontend/` directory. First fetch locked dependencies explicitly; the
subsequent build/test/lint operations are offline. There is no implicit fetch,
installation or parser build in migration execution.

```sh
# Use absolute paths to the actual trusted executables.
export RUSTC=/path/to/rustc
export RUSTDOC=/path/to/rustdoc
export CARGO_HOME="$(mktemp -d)"
export CARGO_TARGET_DIR="$(mktemp -d)"
CARGO=/path/to/cargo
"$RUSTC" --version --verbose
"$CARGO" --version
"$CARGO" fetch --locked
"$CARGO" test --locked --offline
"$CARGO" build --release --locked --offline
"$CARGO_TARGET_DIR/release/blood-anything-rust-frontend" --version
```

If the pinned Rustfmt and Clippy components are available, also run:

```sh
"$CARGO" fmt --check
"$CARGO" clippy --locked --offline --all-targets -- -D warnings
```

The trusted toolchain's `bin` directory must be on PATH for its Cargo
subcommands. If an extracted distro toolchain needs a shared-library directory,
set only that known directory rather than inheriting an arbitrary loader path.
Never add an input repository's Cargo configuration or build hooks. No vendor
archives, extracted crates, toolchain files, compiled executables or target
caches belong in this repository.

Hosted CI can use an existing trusted rustup installation to explicitly acquire
Rust 1.85.1 with the minimal profile (and optional Rustfmt/Clippy) under isolated
`RUSTUP_HOME`/`CARGO_HOME` in the runner's temporary directory. Resolve actual
executables with `rustup which --toolchain 1.85.1 rustc` and `cargo`, verify the
version and commit, then perform the same locked fetch and offline checks. Do
not use a `curl | sh` bootstrap. The hosted runner's installation is separate
from migration execution; the user's computer is not needed for this lane.

## Protocol

The parser executable accepts no arguments other than the explicit version
query. It reads a bounded byte snapshot from stdin, not a file path. On success
it writes exactly one JSON line, for example:

```json
{"schema_version":1,"profile":"rust/closed-i32-print/v1","parser_version":"syn/2.0.98","value":42,"expression":"(6 * (9 - 2))"}
```

- Exit 0: a bounded, typed arithmetic IR and expected value. Stdout is the
  protocol only, stderr empty. The caller must independently validate the
  grammar, arithmetic value and parser identity before using these fields.
- Exit 2: unsupported source/profile, no stdout, a bounded ASCII reason on
  stderr. Do not compile or run the input.
- Exit 1: I/O failure, not a profile rejection. Treat an unavailable/malformed
  result as not run; never reinterpret it as a valid IR.
- Exit 64: invalid sidecar invocation, no protocol output.

`--version` reports `blood-anything-rust-frontend 0.1.0 (syn 2.0.98)` and exits
0. This is an identity check, not an attestation; the caller must select a
trusted local binary. Record the compiler/sidecar identity, source digest,
artifact digests, independent gold and actual process observations in the
migration evidence.

For the source process, compile the admitted private snapshot directly with
trusted `rustc`, not Cargo or an input build system:

```sh
"$RUSTC" --edition=2021 -C overflow-checks=yes -C opt-level=0 \
  -D arithmetic_overflow -D overflowing_literals --crate-name fixture \
  /private/snapshot/source.rs -o /private/build/rust-native
```

Use a clean execution environment and a private output directory. Unexpected
source compiler/runtime failure prevents verification. The actual generated
Blood native binary must still be compiled and independently run; the sidecar
is not an interpreter or fallback target.

See [dependency provenance](PROVENANCE.md) for immutable pins and trust notes.
