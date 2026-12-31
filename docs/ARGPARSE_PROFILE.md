# Threaded state and finite declarative argparse

The `python/argparse-state-cli/v1` profile is a separate, bounded complete-CLI
research slice for ordinary literal Python argument declarations and explicitly
owned typed state passed through statically admitted helper calls. It compares
actual source process output and exit status with native Blood and independent
expected cases. It is not a general `argparse` replacement, arbitrary Python
mutable object model, or proof of behavior outside its declared input domain.

The separately verified [owned local state CLI](STATE_PROFILE.md) and
[declared pure-function closures](CLOSURE_PROFILE.md) retain their original
scope.

## Authored example

```sh
python3 -m blood_anything migrate examples/argparse/warehouse.py \
  --profile python/argparse-state-cli/v1 --arg-count 1 --max-arg-value 63 \
  --cases examples/argparse/cases.json --out argparse-native --blood /path/to/blood
```

Choose a fresh output directory and [pinned trusted compiler](TOOLCHAIN.md).
This example is an authored synthetic CLI, not an upstream command migration. Its five named cases were checked with actual CPython and native Blood.
For example, `1 --review` has an attention result and exits 3, while
`--release --review 1` has a clear result and exits 0: helper execution
order is preserved independently of flag token order.

The independent [argparse-state CLI conformance test](../tests/test_argparse_state_independent.py)
verified **1,086 / 1,086** completed-process observations over two authored
complete CLIs (four supplied to migration, 1,082 additional), including a
64-value by sixteen-flag-combination matrix, repeated aliases, interleaved
positionals and exact output/status through stateful helpers. These are
synthetic correctness results, not a second migrated upstream CLI.

## Exact valid-domain argument schema

The whole authored input is a bounded ASCII source file (up to 4,096 bytes)
with the admitted ordinary `sys` and `argparse` imports, one literal owner
declaration, all reachable plain functions and an explicit main guard.
The source constructs an ordinary `argparse.ArgumentParser()` in a plain
zero-argument parser helper, declares arguments with literal
`add_argument(...)`, then returns its exact `parse_args()` result. The
extractor reads those declarations without executing the parser or using
asserted case answers. Admitted declarations:

- At most four required named positional arguments with `type=int` and
  optional literal help/metavar.
- At most four distinct `action="store_true"` destinations, each with
  one to four exact literal aliases (including multi-character short aliases)
  and optional literal help. Normal destination-name derivation is checked,
  collisions, leading-underscore destinations and the reserved help aliases are rejected.
- The caller explicitly declares positional count and upper bound (0–9,999);
  each positional token contains 1–4 ASCII decimal digits. Leading zeroes
  denote the same integer. The entire vector contains at most sixteen
  tokens. Declared flags may appear before, after or between positionals;
  repeating an exact alias for the same store_true destination is idempotent
  within the transport bound.
- Only exact admitted aliases are accepted. Option abbreviations, combined
  short options, `--`, `--help`, signed/Unicode/oversized integer spellings,
  unknown options, missing or surplus positionals, parser defaults/actions,
  dynamic declarations and arbitrary argument-parser methods are outside
  this profile.

The source retains genuine Python boolean flag semantics. A flag is not an
integer expression, printable integer or integer exit; bool arithmetic/print/exit is outside
this slice. The native
transport converts the checked flags to canonical 0/1 slots before calling
the proved root. It does not imitate unspecified argparse error/help output;
outside-domain native transport exits 126 with a distinct diagnostic.

## Explicit state and effects

One fresh module-local literal vector of immutable typed elements may be updated through
admitted helper functions. Ownership and the ordered print trace are threaded
through value-level helper calls explicitly: an effectful helper receives
the current owner/trace, returns the updated state/trace and, where declared,
its scalar result. A read-only helper receives only the necessary immutable
state snapshot. Unknown effects, unsafe aliases, escaped owner/namespace,
dynamic calls, hidden mutable nested rows or ambiguous call/evaluation
behavior block admission. This is deliberately not a replacement for Python
object identity or arbitrary mutable globals.

The frontend statically derives the selected main path (exact entry guard and terminal sys.exit) and required helper
closure, checks row indexing and replacement, bounded typed data operations (including checked i32 +, - and *),
finite ordered print iteration, and integer status 0–125. The lowered root
returns the bounded stdout line trace and status. Native output is the
original completed-process stdout bytes, not a pure-function JSON wrapper.
A detected internal invariant failure exits 127; neither 126 nor 127 is a
successful in-domain status. The proof constrains work, value materialization
and total stdout to the established resource limits. It does not prove
interactive timing or interrupted-process equivalence.

The schema-2 receipt records `observation: "argparse-state-cli-process/v1"`,
the source-derived `cli_schema`, explicit positional domain, flag count and
token limit, proof bounds, source/case/target hashes, per-case process
outcomes and artifact hash on success. A normal nonzero exit can be the
expected correct result. A false oracle, failed or unavailable compiler,
unsupported path or observation mismatch cannot verify.

Use only reviewed trusted sources and the [execution policy](SECURITY.md).
The local runner is not a security sandbox. Full unadmitted program or
module behavior must not be inferred from this profile's valid-domain
results.
