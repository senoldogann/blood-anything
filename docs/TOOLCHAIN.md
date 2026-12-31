# Reproduce the Blood toolchain checks

This research preview targets **Anomaly Blood 0.0.28**, not every project called Blood. Upstream explicitly makes no pre-1.0 compatibility guarantee. Treat a new release as a new target until the differential suite passes.

## Pin and provenance

- [Official immutable release, 30 December 2026](https://github.com/anomalyco/blood/releases/tag/v0.0.28); tag commit [`c3b7430d145ebedb7248e0b92a86780d14c8c211`](https://github.com/anomalyco/blood/tree/c3b7430d145ebedb7248e0b92a86780d14c8c211).
- Linux x86-64 asset: [`blood-0.0.28-linux-x86_64.tar.gz`](https://github.com/anomalyco/blood/releases/download/v0.0.28/blood-0.0.28-linux-x86_64.tar.gz), **149681457 bytes**. Expected SHA-256: `6722f48ec0407017595c0539682077132385607710f1657e3766884a6483365b`. Cross-check with the release's [asset metadata](https://api.github.com/repos/anomalyco/blood/releases/tags/v0.0.28) / `SHA256SUMS.txt`. This pin is platform-specific.
- Observed Linux binary reply: `blood 0.0.28 (#de7e0ab5, store vintage #b6a0044a)`. Those two short identifiers are compiler-reported build/store IDs, **not** substitutes for the release tag commit or archive digest.
- Platform exercised: Linux x86-64, glibc 2.41 and Debian clang 19.1.7. Upstream lists glibc 2.27+, clang 16+ and Haswell/Zen-class CPUs for this platform. macOS/Windows/ARM/Wasm are not validated by these results. See [target profiles](https://github.com/anomalyco/blood/blob/v0.0.28/docs/targets.md).

## Local verification, no credentials required

Download the linked official release asset into a fresh temporary directory. Before extracting or executing it, run in that directory:

```sh
printf '%s  %s\n' 6722f48ec0407017595c0539682077132385607710f1657e3766884a6483365b blood-0.0.28-linux-x86_64.tar.gz | sha256sum --check --strict -
```

Only after it says `OK`, unpack it into an empty directory you own; install nothing globally. Keep `blood` and `std-store/` from **the same archive** together. Use an installed trusted clang; for an isolated setup the [Debian clang-19 package](https://packages.debian.org/trixie/clang-19), `libclang-cpp19`, and `libclang-common-19-dev` were extracted locally (no package installation scripts). The Debian package SHA-256 values were checked against `Packages.xz`, whose SHA-256 was checked against Debian's signed `InRelease` using the system `debian-archive-keyring`. Additional prerequisites already installed here included libLLVM 19, GCC development files, libc headers and binutils. A normal system clang does not require the following private library path.

From the Blood Anything checkout, set paths to **your** verified installation:

```sh
export BLOOD_ROOT=/absolute/path/to/unpacked-blood
export BLOOD_STD_STORE="$BLOOD_ROOT/std-store"
export BLOOD_CC=/absolute/path/to/clang
mkdir -p "$HOME/.cache/blood-anything"
export BLOOD_CACHE_DIR="$(mktemp -d "$HOME/.cache/blood-anything/run.XXXXXX")"
export BLOOD_OFFLINE=1               # disallow package downloads
# Only for a locally extracted Debian clang with non-system libclang-cpp:
# export LD_LIBRARY_PATH=/absolute/path/to/extracted/usr/lib/x86_64-linux-gnu
# export PATH=/absolute/path/to/extracted/usr/lib/llvm-19/bin:$PATH
"$BLOOD_ROOT/blood" --version
BLOOD_ANYTHING_REAL_COMPILER="$BLOOD_ROOT/blood" python3 -m unittest discover -s tests -v
```

Keep the cache outside **all** source checkout roots and outside `TMPDIR`: a temporary input or compiler workspace can inherit a Git root from its parent. The compiler rejects a cache inside that root. If your home directory itself is a checkout, select another writable, non-checkout location for `BLOOD_CACHE_DIR`. Do not work around this guard by turning a failed build into a pass.

A successful **native** run executes the real-compiler tests; check that they did not skip. No credentials, remote model calls or third-party installer scripts are necessary. Never commit the compiler bundle, cache, source transcripts, private repository paths, or raw environment logs.

## What the proof covers

A generated `main.blood` belongs to the `migrant` namespace; the package manifest sets `entry: "migrant.main"`. From its fresh project directory, `blood build migrant.main -o /absolute/path/to/executable --offline` builds a native executable. Running the output, not `blood run` or the source interpreter, is the target observation. Compare stdout **bytes** (including newline), stderr and exit code. This is not a general equivalence proof; a clean `PATH` alone does not prove runtime isolation. Do not mix this fixture's results with whole-project port or performance claims.

The upstream [language](https://github.com/anomalyco/blood/blob/v0.0.28/docs/guide/language.md), [known traps](https://github.com/anomalyco/blood/blob/v0.0.28/docs/guide/traps.md), [standard I/O example](https://github.com/anomalyco/blood/blob/v0.0.28/skills/blood/examples/hello.blood), and [upgrade guide](https://github.com/anomalyco/blood/blob/v0.0.28/docs/guide/upgrading.md) are version-specific. In particular, default signed arithmetic traps on overflow, strings are UTF-8 rather than JavaScript UTF-16, and WebAssembly does not imply a native Node or CPython runtime.

## Continuous native verification

The `Native Blood 0.0.28` CI job is separate from the fast
standard-library lane and runs on pull requests and pushes to `main` on
GitHub's Ubuntu 24.04 x86-64 hosted runner. Its
[image manifest](https://github.com/actions/runner-images/blob/main/images/ubuntu/Ubuntu2404-Readme.md)
currently lists Clang 16, 17 and 18; the job uses a preinstalled compatible
Clang and records its version, failing if unavailable. No system package
installation, model API, secret or global tool installation is used.

Both CI lanes also use
[Node.js 24.24.0 LTS](https://nodejs.org/en/blog/release/v24.24.0), through the
[pinned setup-node v7.2.0 release](https://github.com/actions/setup-node/releases/tag/v7.2.0).
They explicitly install the TypeScript 6.0.3 parser from the checked-in
`package-lock.json`. Its resolved registry URL and integrity digest are
fixed; npm's lifecycle scripts, audit and funding requests are disabled.
Missing Node.js, npm, or a parser version mismatch fails the setup step rather
than disabling TypeScript conformance. Both lanes run the Node frontend suite
and reject skips or cancellations. Local contributors can reproduce this
setup and the frontend tests from the repository root:

```sh
node --version
npm ci --ignore-scripts --no-audit --no-fund
node -p 'require("typescript").version'
node --test tests/test_typescript_frontend.mjs tests/test_typescript_data_frontend.mjs
```

This explicit setup may fetch the pinned parser from the public npm registry.
The migration CLI does not install it or any other dependencies implicitly.
Do not commit `node_modules/`.

Both CI lanes also build the repository's [Rust frontend](../rust_frontend/README.md)
with the official [Rust 1.85.1 release](https://blog.rust-lang.org/2025/03/18/Rust-1.85.1.html)
and pinned Cargo.lock. The runner's preinstalled rustup installs that exact
x86-64 Linux toolchain (minimal profile plus release-matched rustfmt and
Clippy), with self-updating disabled. The job checks the compiler release,
full commit, platform and Cargo version using the actual toolchain binaries,
not rustup's dispatch shim. The fresh scratch sidecar build uses explicit
Cargo/Rustup directories and a clean environment: no inherited compiler
wrappers or Cargo credentials from a home directory. Only the reviewed
sidecar's manifest, lock, source and tests are copied, not a migration input
project. Setup explicitly fetches locked registry packages, then formatting,
offline Clippy, tests and a release build must pass. The sidecar's exact version
and required test execution are checked; the portable job rejects missing or
skipped required actual Rust source tests, and the native job also requires
Rust-to-Blood conformance with no skips.

For reproducible local Rust setup and the corresponding no-implicit-install
commands, see the [sidecar instructions](../rust_frontend/README.md) and
[dependency/compiler provenance](../rust_frontend/PROVENANCE.md). Keep all
compiler bundles, crate archives/cache and compiled artifacts out of Git.
This setup is a build of reviewed locked dependencies; a successful CI
lane is not evidence that arbitrary Cargo build scripts or untrusted Rust
projects can be safely executed.

The native job downloads the exact pinned release archive over HTTPS, checks both
size and SHA-256 before extraction into runner scratch, and uses a fresh
compiler cache in the runner's home directory. The native test step sets
`BLOOD_OFFLINE=1`, discovers the expected real-compiler conformance tests and
requires all tests to execute without skips. A missing compiler, pin mismatch,
missing native test or skipped test fails that lane. These tests run reviewed
synthetic fixtures; the hosted runner is **not** a network-isolated sandbox or
a performance benchmark. The workflow retains read-only repository permission
and does not persist checkout credentials.
