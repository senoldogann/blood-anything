# Contributing to Blood Anything

We welcome reproducible improvements to migration correctness, evidence,
toolchain compatibility and performance. Before expanding supported syntax,
read the [architecture](docs/ARCHITECTURE.md) and the
[planned milestones](docs/ROADMAP.md).

## Local development

Use Python 3.12. The initial prototype uses the standard library only.

```sh
python3 -m unittest discover -s tests -v
```

For a trusted source example, use the actual CLI documented in
[README.md](README.md), and check its exit status and receipt. Running unit
tests without the Blood compiler is supported, but does not demonstrate a
native Blood build. Do not execute untrusted repository code. See the
[execution policy](docs/SECURITY.md) for requirements before running external
projects.

## Pull requests

- Keep the scope small and state the contract being changed.
- Add a focused regression or acceptance test that fails before the fix. Include
  rejected inputs, exact observable outcomes and handling of missing tools.
- Run the complete local suite and describe any check you could not run. Do
  not edit expected outputs merely to match the implementation.
- Disclose external code or data, the pinned source revision and applicable
  license. Do not commit generated outputs, credentials, private paths or
  source trees without distribution rights.
- Link the relevant architecture or research decision if one changes. State
  which source constructs remain unsupported.
- Let a reviewer independent of the implementer reproduce checks. Maintainers
  merge only after review and required CI on the exact candidate. A green
  synthetic suite is not a native-compiler or performance claim.

New benchmark cases need an independent oracle and the evidence specified in
[docs/BENCHMARK.md](docs/BENCHMARK.md), not just an implementation-generated
snapshot. For Blood compatibility changes, identify upstream version and
commit, cite official documentation and show the actual conformance result;
a proposed pin is not yet a tested pin.

For coordinated agent work, [AGENTS.md](AGENTS.md) defines file ownership,
verification and integration responsibilities.
