# Prior art and reuse decisions

The project name already appears in independent repositories. This project is not affiliated with those authors or with the Blood compiler team. It should earn its place through executable application-level evidence, not by claiming to be the first. The comparison below is based on the projects' own published material, not independent benchmark runs.

| Primary source | What it already offers | Decision for this project |
|---|---|---|
| [lw-xiong/blood-anything](https://github.com/lw-xiong/blood-anything) | MIT CLI for supported functions in 13 source languages, a JSON adapter boundary, recording freshness and held-out verification. Its whole-project mode operates on recordable functions. | Do not rebuild its function catalogue as our product. Evaluate importing/exporting explicit units in a later milestone; for now, compare an entire admitted executable boundary. |
| [haalp/paint2blood](https://github.com/haalp/paint2blood) | MIT function-level tool for Python, Go, TypeScript and Rust; drafts unsupported ports as stubs and tests against the original. Its documentation distinguishes inferred type coverage and failures. | Preserve explicit unsupported states. Prefer evaluating an upstream adapter before adding our own broad translator. Never promote a partial/stubbed port to a complete CLI. |
| [erkamyaman/rust-anything](https://github.com/erkamyaman/rust-anything) | MIT project for Rust, with incremental migrations, CLI/HTTP behavior recording and separate reporting of matches that used the source runtime. | Independent comparison and a target-only gate are core acceptance criteria. The architecture is a precedent, not a claim that switching targets alone is novel. |
| [Anomaly's Blood language](https://github.com/anomalyco/blood) and [v0.0.28 release](https://github.com/anomalyco/blood/releases/tag/v0.0.28) | Upstream warns the compiler is early pre-alpha with no promised backward compatibility before 1.0; it supports native code and WebAssembly. | Pin and report an exact tested compiler. Run compatibility checks on a candidate release before changing the supported pin. Do not infer native execution from a successful source-generation test. |
| [MLIR dialect conversion](https://mlir.llvm.org/docs/DialectConversion/) | Explicit legality targets distinguish partial and full conversion. | Use the distinction, not the implementation. A small supported subset does not need the LLVM toolchain to reject a partial conversion. |

## Three alternatives

- **Ask a language model to rewrite a repository.** Good for proposing a candidate after a boundary is understood; expensive and untrustworthy as its own oracle. No model or credential is needed in the first experiment.
- **Map all languages through a common universal IR.** Attractive for future reuse but loses source semantics unless explicit and requires large up-front work. Start with a deliberately small typed IR and extend only with tested contracts.
- **A deterministic admitted subset plus process-level comparison (selected).** Small and falsifiable. It can say exactly what it did *not* port. It does not evaluate arbitrary user apps or imply product-market fit. The priority is to earn the next larger example.

These are clean-room design references, not bundled code. Before incorporating upstream implementation, review a pinned revision, license and notice requirements. Reuse an existing implementation where it demonstrably reduces risk; do not copy code or claims on the strength of a README.
