# Whole original module, declared CLI domain

The `python/argparse-whole-cli/v1` profile extends the
[finite argparse-state CLI](ARGPARSE_PROFILE.md) to a larger, reviewed
source module with inert metadata and function definitions outside the
reachable CLI. It lowers the supported entry path; it does not translate
unused functions into a general-purpose library or execute a reconstructed
subset of the source as its correctness oracle.

## What must be proved before observation

The original is a nonempty canonical ASCII byte snapshot (UTF-8 source
encoding, LF-terminated) of at most 16 KiB, at most 4,096 lines and AST
nodes, and bounded AST depth and declaration count. The module must have:

- Exactly the ordinary `sys` and `argparse` imports, optionally the redundant
  Python 3 `from __future__ import print_function` directive, and inert
  module docstring. Any other top-level import or unknown initializer is
  rejected, even when it is not referenced by the CLI.
- One fresh literal vector owner with immutable elements. Other module
  bindings must be bounded inert metadata (ASCII strings, signed i32,
  bool or None), never read by reachable code. Literal scalar chained
  assignments are admitted; ambiguous/rebound/context names are not.
- Plain function declarations with no active defaults, decorators,
  annotations, or other executing headers. Unreachable bodies may remain
  outside the lowering, but the **entire original** must compile without
  errors or warnings. Compile-only validation creates a code object; it
  does not invoke that object or import the program.
- An exact terminal `if __name__ == "__main__": entry()` guard.
  The root must obtain the finite declared parser result and follow the
  admitted state-threaded, bounded stdout/exit grammar. Every reachable
  function, dependency and effect is checked; dynamic paths block admission.

The extractor inventories every original byte range, including comments and
unreachable function bodies. It derives a dependency closure and reconstructs
an analysis projection from the selected physical declaration spans. A second
verifier independently checks byte and line coverage, hashes, lexical
dependencies, the selected AST, initialization policy and lowered program.
The CLI requires both programs and schemas to agree before any original or
native process observation.

The projection is **analysis evidence only**. The source process receives the
exact original byte snapshot in its fresh working directory with the trusted
Python interpreter, isolated mode and minimal environment. Unselected
function declarations therefore initialize normally, but their unreachable
bodies are not invoked. No projection is executed and the source is unchanged.

## Finite valid-domain contract

The positionals, exact flag aliases, leading-zero digit spellings, token
bound, state ownership, work/data/output bounds and ordinary completed
stdout/exit semantics follow the
[argparse-state profile](ARGPARSE_PROFILE.md). The root CLI domain is
explicitly declared through `--arg-count` and `--max-arg-value`. Case gold
does not participate in schema extraction or lowering. Source observations
must match independent expected stdout, stderr and status before the native
build can verify.

The executable rejects transport outside the admitted domain with its
distinct status 126 and diagnostic. Arbitrary argparse help/errors,
unreviewed dependencies, imports by callers, library/doctest usage,
unselected functions, arbitrary OS/network effects and full-project
cutover are not covered. The original source is run only for admitted
manifest inputs. A receipt is not a security sandbox or an attestation that
the target needs no original runtime. Review the
[execution policy](SECURITY.md) before any process observation.

## Reproduction and receipts

The schema-2 receipt records
`observation: "argparse-whole-cli-process/v1"`, explicit domain and
`cli_schema`, source and case digests, proof bounds, and per-case outcomes.
The `source_executed_scope` field identifies
`"exact-original-file-valid-domain"`.
`module_initialized` is true only after all named original process
observations meet their expected completed results; it remains false if
admission, source execution or source comparison does not establish that
evidence. It is not a claim about whether a particular failing process
partly initialized.

The public `module.json` is static analysis evidence, not a process
log. Its own `source_executed: false` records that the inventory was created
without executing the original. The receipt binds
`module_inventory_sha256` to that exact inventory and
`analysis_projection_sha256` to the reconstructed analysis projection.
The original source hash and recorded physical byte spans identify every
included/excluded declaration; no duplicate source or executable projection
is exported. A changed public inventory cannot certify a native artifact.

Use only source you have reviewed and are entitled to run. The native
compiler is [pinned](TOOLCHAIN.md); absent tooling is not proof. For the
independently frozen pinned-source data, see
[the pylint-exit benchmark](../benchmarks/pylint-exit/README.md).
