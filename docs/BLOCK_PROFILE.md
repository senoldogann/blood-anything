# Bounded integer CLIs with functions and loops

Use `python/bounded-cli/v1` for a small complete Python CLI whose behavior
depends on its arguments. The source does not have to match a known algorithm;
the translator lowers ordinary assignments, branches and calls. The included
weighted-flags example is **team-authored**, not a port of an upstream package.

```sh
python3 -m blood_anything migrate examples/block/weighted_flags.py \
  --profile python/bounded-cli/v1 --arg-count 1 --max-arg-value 63 \
  --cases examples/block/cases.json --out flags-native --blood /path/to/blood
```

Choose a fresh output directory and a [trusted Blood 0.0.28](TOOLCHAIN.md).
Inspect `receipt.json`; `verified` means actual CPython and native Blood matched
the expected stdout, stderr and exit code for **every named argument vector**.
It does not mean every in-domain input was tested. The bundled manifest has
five named cases. For an input outside those five, `./flags-native/migrant 1`
prints `6`; `./flags-native/migrant 64` is outside the declared domain and
exits 126.

### What the caller declares

The exact argument count (0–4) and maximum value per argument (0–9,999) are
required, even for zero arguments. The domain is never inferred from examples.
Each argument is 1–4 ASCII decimal digits; leading zeroes are allowed. The
program cannot observe how the number was spelled. A manifest entry outside
this domain rejects the entire migration **before** running either program.
On an exported native executable an out-of-domain vector is rejected (exit
126), not treated as an equivalence case for what Python would have done.

### What the profile can express

- A single source snapshot of up to 4,096 ASCII bytes: `import sys`, zero or
  more plain positional, unannotated functions, then an explicit
  `if __name__ == "__main__":` entry. No module-level work outside this form.
- At most 16 pure functions on an acyclic call graph; each needs a reachable
  checked call and must return an integer on all reachable paths. The entry
  can read `int(sys.argv[k])` at literal, in-domain positions, print integers
  with newline, and call `sys.exit(n)` with a proven status from 0 to 125.
- Integer locals (at most 32 per scope), single/parallel assignments, supported
  augmented arithmetic assignments, unary signs and binary `+ - * // %`.
  Parallel assignments evaluate all right-hand sides before changing any local.
  Every reachable intermediate must fit signed i32. Division and remainder
  require a provably nonnegative dividend and a strictly positive divisor.
- `if` branches on a single integer comparison. A `while` needs a supported
  nonnegative local rank guard (e.g. `while b > 0:`); all continuing paths
  must prove a nonnegative, strictly smaller rank. A `for` can iterate
  `range(N)` for a literal from 0 through 64. Empty ranges retain any prior
  value of the loop variable; a nonempty loop preserves its last body write.
  Syntactically nested loops, recursion, exception handlers, arbitrary
  containers/imports, file/network effects and stdin are not admitted.

### Why some safe programs are rejected

The checker validates node types and allowed effects even in dead branches,
then tracks each reachable local's definite assignment and interval. The
analysis must converge within fixed budgets. It can reject a safe program
when it cannot prove the facts it needs; it does not guess. For example,
`n // n` fails if `n` can be zero, even when every supplied example is
nonzero. A loop with an unchanged rank on one reachable backedge is rejected
even if none of the examples takes that branch.

`static_bounds` in the schema-2 receipt records the declared argument domain
and conservative upper bounds in **IR steps** (at most 200,000) and **stdout
bytes** (at most 4,096). These are not timing, memory or sandbox guarantees.
The separate schema-1 [case manifest](ARGV_PROFILE.md#case-manifest-and-receipt)
allows up to 256 named cases and 4,096 expected UTF-8 bytes per stream for
this profile. The emitter does not consume any oracle, source name or input
case. Native status 127 indicates a violated internal invariant; it is not a
successful translated exit.

A missing compiler is `not_run`, never a native pass. A known mismatch is
`failed` even if later steps cannot run. There is no performance claim or
general project migration claim for this profile; see the [execution
boundaries](SECURITY.md) before running reviewed local fixtures.
