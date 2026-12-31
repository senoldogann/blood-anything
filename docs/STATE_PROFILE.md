# Owned local state and bounded CLI output

The `python/owned-state-cli/v1` profile adds local typed state changes and
ordered, bounded process output to the migration pipeline. The whole source
is admitted and actual CPython stdout, stderr and process exit status are
compared with the generated native Blood program and independent expected
cases. This is a separate profile from the [pure function JSON
protocol](DATA_PROFILE.md).

The new profile is deliberately narrow; it is not a general Python mutable
object translator or a full migration of the upstream pylint-exit command.

## Team-authored example

```sh
python3 -m blood_anything migrate examples/owned/warehouse_positional.py \
  --profile python/owned-state-cli/v1 --arg-count 4 --max-arg-value 15 \
  --cases examples/owned/cases.json --out warehouse-native --blood /path/to/blood
```

Choose a fresh output directory and the [pinned trusted
compiler](TOOLCHAIN.md). This is an authored fixture for typed ownership,
updates, output ordering and exit status; not a licensed upstream application
migration or a new speed claim. The five named manifest cases were
verified using actual CPython and native Blood. For example, the same native
program invoked with `1 1 0 0` prints an attention result and exits 3; invoked
with `1 1 1 0` it prints a clear result and exits 0 because the later owner
update reverses the earlier change.

The independent [owned CLI conformance test](../tests/test_owned_cli_independent.py)
verified 175 exact completed-process observations over four authored complete
programs (seven cases supplied to migration; 168 additional). It exercises
local update order, bounded dynamic indexing, literal maps, empty and
duplicate printed lines, and a zero-argument entry. These are synthetic
correctness results, not a second upstream whole-command migration.

## Explicit contract

- One Python source file of up to 4,096 ASCII bytes, ordinary `import sys`, pure helper
  definitions and an entry function selected structurally by the exact main
  guard `sys.exit(entry(int(sys.argv[1]), ...))`. The caller declares 0–4
  arguments with values from zero through an explicit maximum ≤9,999. Each
  transport argument is 1–4 ASCII decimal digits; leading zeroes denote the
  same integer. No original CLI parser or arbitrary flags are inferred.
- Typed local immutable scalar/tuple values and homogeneous finite vectors,
  with one explicit local owner for a mutated vector. A row is itself
  immutable; replacing it creates a new checked owner state. Distinct
  tuple unpack/repack and bounded integer vector indexing are admitted;
  every reachable index and replacement type must be proved valid.
- No alias to the mutated vector may escape. No arbitrary Python object
  identity, mutable nested row, global state, mutation through a helper or
  parameter, or external effects. Read-only data computations retain the
  bounded value model of the pure profile; literal finite string-key lookup
  must prove key membership. Unknown references or effect shapes reject.
- Bounded finite iteration, conditionals, ordered single-argument print
  lines (including empty `print()` and `print('')`), and integer status
  0–125 from the entry's explicit final return. Printable ASCII output
  strings, checked integer decimal formatting, concatenation and a literal
  prefix/suffix with exactly one `%s` substitution preserve their final bytes. A finite
  print-only iteration is lowered as a fold over a bounded materialized
  sequence; no arbitrary loop body, iterator escape or owner mutation
  during iteration. Blank printed lines remain a newline.
- Printable ASCII string length ≤128, vector members ≤64, abstract
  result/materialization cells ≤4,096 and work ≤200,000, plus at most 4,096
  completed-process stdout bytes. The target checks its derived output
  bound at runtime. Unsupported transport returns 126; a detected internal
  invariant error returns 127. Those are outside the admitted program
  status range, not successful source-equivalence cases.

## Why this differs from arbitrary mutable Python

Lexical bindings of ordinary immutable values can be reused. A mutable
Python list may have multiple aliases; blindly turning it into independent
Blood vectors would change what later reads see. The source gate therefore
requires a unique local owner for updates and rejects unsupported sharing.
Typed lowering represents each update as a checked immutable replacement;
all later reads see the current owner version. The finite fold collects
ordered print lines, and the native entry emits those exact lines and the
checked process status. With admitted operations proved total, the completed
process observation can be checked byte-for-byte; this does not establish
streaming-time, interactive or interrupted-process equivalence.

The schema-2 receipt records explicit argument domain, proof bounds, source,
manifest and target hashes, per-case process observations and native binary
hash on success. A normal nonzero status can be the correct expected result;
a known mismatch, unexpected fault, unavailable compiler or unsupported state
cannot verify. Cases do not enter emission. As with all profiles, the local
runner is not a sandbox; use only reviewed trusted fixtures and see the
[execution policy](SECURITY.md).
