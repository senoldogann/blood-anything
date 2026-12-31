# Bounded pure Python functions with typed data

`python/bounded-data-function/v1` is a **function-only research profile**.
It accepts a complete source file made entirely of admitted inert declarations:
a selected pure function, its complete acyclic helper closure and immutable
literal data. It does not translate an arbitrary Python module, execute its
unadmitted top-level code, implement its original CLI, or claim a full migration
of a real package. The separate [bounded integer CLI profile](BLOCK_PROFILE.md)
remains unchanged.

## Try a team-authored fixture

From the repository root with the [pinned trusted compiler](TOOLCHAIN.md):

```sh
python3 -m blood_anything migrate examples/data/inventory.py \
  --profile python/bounded-data-function/v1 --function overview \
  --arg-count 1 --max-arg-value 255 --cases examples/data/cases.json \
  --out inventory-native --blood /path/to/blood
```

This is a synthetic weighted inventory table, not a migrated upstream project.
The original function selects table rows, returns their names and determines
the maximum selected value. For zero input the exported executable returns:

```json
{"schema":{"tuple":[{"vector":{"tuple":["ascii","i32"]}},{"vector":"ascii"},"i32"]},"value":[[],[],0]}
```

It evaluates the functions at runtime; expected cases are not passed to the
emitter. Try an additional argument such as `1` on the exported native binary
in the fresh output directory. The receiver is a **new typed JSON protocol**
rather than the original program's stdout. Native integer transport outside the
declared domain exits 126; a detected internal invariant violation exits 127.

## Admitted source and value contract

- Source: up to 4,096 ASCII bytes with Python 3.12 grammar, ordinary docstrings,
  literal constant declarations and plain positional function definitions.
  Every defined function must belong to the selected root's closed call graph.
  No imports, decorators, annotations, defaults, executable initialization,
  mutation, external effects, arbitrary attribute access or recursion.
- Input: an explicit selected function, argument count 0–4 and a maximum value
  0–9,999, required even for zero arguments. The transport accepts exactly
  that many 1–4 ASCII decimal digits; leading zeroes denote the same integer.
- Values: signed i32, bool, printable ASCII strings (up to 128 characters),
  fixed heterogeneous tuples of 1–8 fields, and homogeneous vectors representing
  immutable uses of Python lists (up to 64 members). Lists may be empty as an
  inferred result of a bounded comprehension; an empty untyped literal cannot
  establish its item type.
- Ordinary lexical local binding, stable typed pure calls, conditionals and
  returns; local reassignment creates a new lexical value. Conditionals support
  bool, integer nonzero and vector emptiness; not general Python truthiness.
  Tuple projection uses only literal nonnegative indices.
- Operations include nonnegative integer `format(n, "b")`, printable-ASCII
  reversal `[::-1]`, immediate shortest `zip(a, b)` consumption, and a
  single-generator list comprehension with zero or one filter. Iterable values
  are finite strings/vectors or the permitted zip of such values. Tuple binding
  is flat with distinct names. `int(s)` requires a proven single decimal digit;
  `max(xs)` requires a proven nonempty i32 vector. Escaped iterators, arbitrary
  slicing, arithmetic operators, loops and calls outside this grammar are
  unsupported. The preceding scalar CLI supports a different set of constructs.

The type checker verifies the entire lowered graph, independent of input
examples. Abstract facts conservatively constrain sizes, element types,
nonempty operations and numeric domains. The receipt includes upper bounds
for materialization work (≤200,000 units), result cells (≤4,096), and the
whole serialized wire record including schema and newline (≤4,096 bytes).
This is a deliberately bounded proof, not general termination, latency or
memory measurement. A program lying outside what the checker can prove is
unsupported even if the sample cases happen to work.

## Typed result observations

The schema-1 [case manifest](ARGV_PROFILE.md#case-manifest-and-receipt) still
requires exact case IDs, argv and expected observations. For this profile
each admitted function case must expect exit 0 with empty stderr. Expected
stdout is a UTF-8 string containing **exactly one compact typed JSON object
and one newline**. The first field is `schema`; the second is `value`.
Scalar schema names are `"i32"`, `"bool"`, and `"ascii"`; tuples use
`{"tuple":[<field schemas>]}`, homogeneous vectors `{"vector":<item schema>}`.
The actual values use ordinary JSON numbers, booleans, strings and arrays.
Schema tags preserve distinctions that JSON arrays alone cannot express.

The independent source observer runs the exact admitted raw module snapshot
using actual isolated CPython, then invokes the selected function with the
declared argument values. It recursively checks each actual return value
against the proved structural schema (including exact bool/int and list/tuple
types), before serializing it using the standard JSON library. An empty vector
keeps its proved element schema; its emptiness does not invent an exemplar or
prove nonempty item behavior. The separately generated native Blood program
serializes its own computed typed result. Both byte streams must match the
independently supplied case record exactly. Unexpected source error, invalid
result shape, incomplete observation, failed build or a mismatch cannot verify.

The schema-2 receipt records `observation: "typed-function-result/v1"`,
selected `function`, `result_schema`, source and manifest hashes, static bounds,
toolchain identity, per-case process outcomes and binary hash on success.
It does not assert that the original file was a command-line executable or
that surrounding application behavior was verified. The harness is not a
sandbox; use only reviewed fixtures as described in [the execution policy](SECURITY.md).
