# Input-dependent Python CLI profile

The optional `python/argv-small-int/v1` profile translates a complete, deliberately small Python 3.12 script. It does not interpret arbitrary Python or translate a surrounding package. The default `python/closed-i32-print/v1` profile and its single-case receipt schema remain available.

## Run the authored example

From the repository root, with the [pinned trusted compiler](TOOLCHAIN.md):

```sh
python3 -m blood_anything migrate examples/argv/quantity.py \
  --profile python/argv-small-int/v1 \
  --cases examples/argv/quantity.cases.json \
  --out quantity-native --blood /path/to/blood
```

The input and case manifest are independent files. The same candidate is built once, then invoked with five named argument vectors. A successful receipt verifies only those cases. The native executable can be invoked directly (with no Python wrapper):

```sh
./quantity-native/migrant 7       # 21
./quantity-native/migrant 11      # 27 (not in the case manifest)
./quantity-native/migrant -1      # stderr: invalid quantity, exit 65
```

The last invocation intentionally returns nonzero. The harness is not a security sandbox; use only reviewed, trusted fixtures, as in the repository example. It does not yet attest runtime isolation.

## Admitted complete source grammar

The canonical start is equivalent in Python's AST to the following structure; Python comments and ordinary formatting are allowed. The two guard messages and exit codes may vary. The single integer binding can have a different unshadowed name. A terminal statement is a single integer `print(...)`, or a conditional with one comparison of two integer expressions and one terminal statement in **each** branch (nested branches are allowed).

```python
import sys
if len(sys.argv) != 2:
    print("expected an argument", file=sys.stderr)
    sys.exit(64)
if not sys.argv[1].isdigit() or len(sys.argv[1]) > 4:
    print("invalid decimal", file=sys.stderr)
    sys.exit(65)
n = int(sys.argv[1])
if n < 100:
    print(n * 2)
else:
    print(n - 3)
```

- Guard messages: printable ASCII (including spaces), up to 80 characters; exit: literal integer 1–125.
- Argument vectors: zero to four arguments, each up to 64 printable ASCII characters. Exactly one argument containing 1–4 ASCII decimal digits reaches the integer body, including leading zeroes. Other in-domain vectors have the source's guard diagnostic and normal nonzero exit. Unicode, control characters, longer arguments and larger vectors are outside this profile.
- Expressions: integer literal or bound variable, unary `+`/`-`, binary `+`, `-`, `*`, parentheses. Comparisons: `==`, `!=`, `<`, `<=`, `>`, `>=`, one comparison per branch. Boolean literals, coercion, extra effects and unknown syntax are unsupported. Interval checks conservatively require **every** integer intermediate in signed i32 across 0–9999, including unchosen branches; an unsupported source remains unsupported even if a few cases would pass. This may reject a mathematically safe expression where the interval analysis cannot establish a bound.
- Size/depth: source up to 4,096 characters; expression and branch depths up to 32. No loops, arbitrary imports, stdin reading, exception handlers, functions, file writes, package migration or general Python syntax.

The source adapter constructs frozen typed nodes; the Blood emitter does not consume any input case, expected output or source filename. Native code performs its own digit parsing and branch logic. There is no case lookup table. The process harness uses the exact admitted source bytes; it does not execute a downloaded repository.

## Case manifest and receipt

Manifest schema 1 is a UTF-8 JSON object with exactly `schema_version` and `cases`. `cases` contains 1–256 records of shape:

```json
{"id":"example","argv":["1"],"expected":{"stdout":"2\n","stderr":"","exit_code":0}}
```

Use the actual expected **bytes** represented by UTF-8 strings, including trailing newline, whitespace and empty streams. Expected exit must be an integer 0–125. Each stream is at most 256 bytes; manifest at most 256 KiB. IDs are unique short ASCII identifiers (1–64 characters, first alphanumeric, later letters/digits/underscore/period/hyphen). Duplicate argument vectors, duplicate JSON object keys, omitted fields and out-of-domain vectors fail admission before execution. Preserve the original case manifest for replay. It is not embedded in the binary.

Receipt schema 2 records `case_count`, `cases_manifest_sha256`, the source snapshot hash, target source and package-manifest hashes, compiler version if identified, per-case statuses, and the final binary hash only after verification. Per-case `source_executed` and `native_executed` indicate whether a process returned an exit result; top-level flags summarize **all** cases, not success. `target_compiled` is independent of case outcomes. No raw streams or argument contents are copied to the receipt; mismatch labels identify affected fields. `runtime_isolation_verified` stays false.

The original and independently supplied expected observations are checked first. A known mismatch fails even if the native compiler is absent or another observation is incomplete. Incomplete evidence without a known mismatch is not-run. The target is built once only after the source cases match; the same private native binary is run on every case. Only all matched cases and an intact exported artifact produce `verified`. Missing or failed compilation, timeouts, observation mismatch or changed export cannot produce a passing receipt. The flags and case verdicts do not prove the tool or its execution environment safe.
