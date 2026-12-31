# Closed Rust i32 print profile

The optional `rust/closed-i32-print/v1` profile admits one complete Rust source file with exactly one ordinary `main` and one `println!` arithmetic expression. It uses a trusted, explicitly built syntax sidecar pinned to `syn 2.0.98`, and verified `rustc 1.85.1`. It then compiles the original source and the generated Blood candidate into separate actual native programs. This is not a general Rust compiler, Cargo package migration, or a full-language equivalence claim.

## Setup and run

Build the repository's [trusted Rust frontend sidecar](../rust_frontend/README.md) using the reviewed `Cargo.lock` and pinned Rust/Cargo 1.85.1. Fetch the locked dependencies explicitly; subsequent build/test/lint operations are offline. No source project Cargo build, package installation, implicit download or global tool installation is performed by the migration CLI. Selecting a source compiler and parser executable is a distinct trust decision.

From the repository root, with the [pinned trusted Blood compiler](TOOLCHAIN.md):

```sh
python3 -m blood_anything migrate examples/rust/calculation.rs \
  --profile rust/closed-i32-print/v1 \
  --rustc /path/to/actual/rustc \
  --rust-frontend /path/to/blood-anything-rust-frontend \
  --out rust-native --blood /path/to/blood
./rust-native/migrant    # 42
```

Instead of the two flags, explicitly set `BLOOD_ANYTHING_RUSTC` and `BLOOD_ANYTHING_RUST_FRONTEND` to trusted executable paths. Resolve the real compiler binary (for example `rustup which --toolchain 1.85.1 rustc` on a machine that already has the trusted toolchain), not a rustup shim. The CLI checks the exact reviewed rustc release and commit and the sidecar's identity response; it does not search arbitrary projects or implicitly install tools. Both the official compiler version line and the reviewed Debian source-tarball build suffix are accepted only with the full pinned release/commit. For the privately extracted Debian rustc used in local validation, `BLOOD_ANYTHING_RUST_LIBRARY_PATH` can explicitly name its trusted absolute shared-library directory. The ordinary official compiler needs no such override; it is not inherited by the source or target runtime.

Missing or malformed parser/compilation prerequisites give `not_run` without source compilation or candidate emission. When those are present but Blood is missing, an admitted candidate can be emitted and the actual original Rust source built/run; native target verification still reports `not_run`.

## Admitted semantics

```rust
fn main() {
    println!("{}", 6 * (9 - 2));
}
```

- One inherited-visibility, attribute-free `fn main()` with an empty signature and exactly one unqualified, parenthesized `println!` macro statement. The literal token is exactly `"{}"`, a trailing macro comma is optional, and the semicolon required. Ordinary ASCII comments are allowed, attributes/doc comments, imports, additional macros/items, calls and other effects are not.
- Canonical decimal integer literals (zero or nonzero-leading digits) with optional exact `i32` suffix, parentheses, unary minus and binary `+`, `-`, `*`. No unary plus, other integer suffixes, underscore/alternate-base spellings, floats, variable bindings or casts.
- Every literal and intermediate must be representable as signed i32. Rust allows its directly/grouped negated minimum spelling `-2147483648` and `-(2147483648i32)` even though a standalone positive `2147483648` is not an i32. The sidecar emits a neutral safe signed-min expression and rejects an attempt to negate the already evaluated minimum. Integer `-0` is representable as 0 in Rust; unlike JavaScript Number, it has no distinct sign. The independent wrapper checks the normalized arithmetic again.
- Input is limited to 4096 bytes of printable ASCII plus tabs/line breaks. Conservative preflight caps punctuation at 96 (including in comments), source expression depth at 32 and normalized expression depth at 32. A construct outside these limits is explicitly unsupported even if the full Rust language accepts it.

## Actual observation and evidence

The sidecar reads bounded input bytes, parses the entire AST and macro token sequence without execution, and returns a finite typed normalized integer expression. The Python wrapper independently validates the exact protocol, parser pin, integer range of every intermediate and computed expected value. After admission, `rustc` compiles the same raw source snapshot in a private directory with fixed flags:

```sh
rustc --edition=2021 -C overflow-checks=yes -C opt-level=0 \
  -D arithmetic_overflow -D overflowing_literals --crate-name fixture \
  /private/snapshot/fixture.rs -o /private/build/rust-native
```

The snapshot is byte-checked before and after compilation; the private original binary is hashed before and after running it in its own fresh working directory. No source Cargo project or build script is read. A known source build/behavior mismatch does not pass and is not hidden by a missing Blood compiler. After the original actual native stdout, stderr and exit match the independently checked expected observation, the generated Blood source is built and its private executable observed. Only matching source and target observations and an intact exported artifact produce `verified`.

Original and generated native executions use a minimal deterministic process environment (`PATH` empty, `LC_ALL=C`, Windows system root only where applicable). The trusted Rust compiler has a separate clean environment with system linker PATH and the explicitly configured compiler loader search only. The Blood compiler uses its separate documented trusted toolchain environment. These process settings and private directories are **not a security sandbox**; run only reviewed fixtures as described in the [execution policy](SECURITY.md).

Receipt schema 1 records the selected profile, exact source and generated-source/package hashes, source adapter identity, actual source compiler version/commit, `source_compiled` and `source_executed` independently, private original-native binary hash after successful source compilation, target compiler/compilation/execution evidence and verified target binary hash. `runtime_isolation_verified` remains false. The source compiler and parser identities are provenance checks, not attestation of any user-provided executable. The native lane has been verified on Linux x86-64; no Rust package, dependency, arbitrary macro, universal equivalence or performance gain is claimed.
