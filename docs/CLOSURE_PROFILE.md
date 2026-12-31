# Exact declaration closures from larger Python source files

The `python/declared-function-closure/v1` profile is deliberately **partial
migration**. It finds a selected pure declaration closure in an original
Python source file, produces its exact selected bytes and complete inventory,
rechecks that inventory independently, and uses the existing
[bounded typed function profile](DATA_PROFILE.md) to verify that closure.
It never imports or initializes the complete original module.

This profile is useful when an original command contains a small, pure
data computation among unrelated argument parsing, mutable configuration and
I/O. It does not show that the full command or library works in Blood.

## Exact selection, not hand rewriting

- Original input must be bounded ASCII bytes with UTF-8 source encoding, LF line endings and a final
  LF; up to 65,536 bytes, 4,096 lines, 256 top-level declarations. The bounded
  pure candidate must still satisfy the smaller existing data-profile limits.
- A complete original declaration catalog permits inert literal assignments,
  plain definitions, named imports, an initial module docstring, and the final
  explicit main guard. A future directive is supported only for
  `print_function`, which is already the Python 3 behavior. Executable
  top-level statements outside this narrow form, ambiguous names, wildcard
  imports, decorators and definition-time evaluation outside the admitted
  contract are rejected. Imports and the main guard are not executed.
- Select the root and recursively identify its required functions and literal
  bindings using lexical dependencies, rejecting unknown, imported, cyclic
  or otherwise unsupported selected dependencies. A selected declaration
  must independently pass the immutable typed data checker. An excluded
  function may contain effects but cannot run during declaration extraction.
- Every original byte is covered by the ordered, non-overlapping source
  inventory, including comments and whitespace. The candidate is the selected
  original physical-line spans in original order separated by one LF; no
  arithmetic, string, function body or name is rewritten. A separate verifier
  independently checks catalog/dependencies, byte spans, selected records,
  digests and reconstructed syntax, and must agree with the typed program.

The result is the **as-declared initial-literal closure**. It proves nothing
about later changes to globals, effects of excluded imports or calls,
initialization side effects, arbitrary callers, or public CLI behavior.

## Reproduce the reviewed example

The [pinned MIT-licensed pylint-exit benchmark](../benchmarks/pylint-exit/README.md)
retains its complete original source and license. These commands exercise
only three selected declared roots in the initial table state over the
integer transport domain 0–63:

```sh
work="$(mktemp -d)"
for root in decode get_messages get_exit_code; do
  python3 -m blood_anything migrate benchmarks/pylint-exit/pylint_exit.py \
    --profile python/declared-function-closure/v1 --function "$root" \
    --arg-count 1 --max-arg-value 63 \
    --cases "benchmarks/pylint-exit/$root-all64.json" \
    --out "$work/$root" --blood /path/to/blood || exit
done
```

As in the typed data profile, native stdout is compact typed JSON representing
a function return. It is not expected to match the original full program's
stdout or its process exit status. For example, `get_exit_code` may return
the integer 1 while the native typed transport itself exits successfully.

Only reviewed source and trusted toolchains may be used. The [execution
policy](SECURITY.md) still applies: this is not a sandbox or permission to run
arbitrary downloaded software. The extractor does not copy external licenses
automatically; redistribution of original declarations, generated derivatives
or binaries must retain applicable upstream notices. The reviewed example
preserves the full [MIT notice](../benchmarks/pylint-exit/LICENSE).

## Artifacts and evidence

- `closure.py` contains the exact selected declaration spans separated by the
  declared LF join. It is a derived source artifact, not the original file.
- `closure.json` is the schema-1 static inventory: original/selected hashes,
  root, ordered spans with zero-based half-open byte offsets, physical line
  ranges, SHA-256, kind, declared names, dependencies, selected flag and reason.
  Its `source_executed: false` describes extraction itself, not the subsequent
  function observation. `module_initialized` is always false.
- The schema-2 `receipt.json` records full original `source_sha256`, selected
  `declared_closure_sha256`, `closure_manifest_sha256`, explicit selected
  `function`, observation kind `declared-function-closure-result/v1` and
  `source_executed_scope: "selected-declarations-only"`. Only the exact
  privately observed declaration bytes enter the actual isolated CPython
  subprocess. The full file never enters that execution. Results are compared
  with native Blood and independent expected typed records.
- The exported `closure.py` and `closure.json` are checked against the exact
  admitted snapshots before native binary publication. A changed artifact,
  missing compiler, unsafe/unsupported closure or mismatch cannot establish
  a verified migration.

Report these receipts as selected function evidence. A subsequent whole-project
migration requires separately admitting remaining argument parsing, mutable
state, effects and dependencies and verifying their observable behavior.
