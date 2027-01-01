# Static three-root Blood body emission

This lane accepts a reviewed narrow typed IR and ABI, validates source-byte spans,
parameter identity/types, nominal fields/tags, arithmetic ranges and guaranteed
returns, then renders a Blood source fragment. No compiler or source behavior is
run by this lane.

```sh
cd native_functions
python3 -B -m unittest -v test_render && python3 -B check_native_functions.py
```

The check requires the separately generated **static** schema admission receipt
for the exact source/flow/layout/ABI/wire artifacts. It refuses to generate a
verified-result claim. Comparing source and target executable behavior, all
constructor invariants, the actual compiler's diagnostics and timing still
belong to independent gates.

The shared `render.py` exports `Renderer`, `RenderError`, `native_type`,
`function_name`, `argument_name`, and `canonical`. The output namespace is
`migrant.logic`, declarations in `migrant.layout`. Function and data names include
qualified-identity-derived deterministic hashes; fields retain source indices.
Borrowed input arguments use documented Blood default read access. Scalar
fields/tags are copied; owned results from borrowed noncopy data use explicit
cloning. The bounded primitive arithmetic profile rejects unknown/overflowing
integer intervals and negative/nonpositive division domains rather than assuming
Python floor division equals target signed truncation.

Only admitted pure expressions are reordered. Nominal union injection preserves
the source class identity and full owned payload, while unit payloads remain unit
tags. Borrowed pattern tests dispatch on cases without taking ownership. The
first implementation deliberately does not optimize ownership beyond simple
borrowed reads and explicit owned boundaries; target compiler confirmation and
before/after measurements remain pending.

The generic candidate emitter and extension hooks are not a general untrusted
IR parser. The actual checked entry point seals complete immutable IR/ABI bytes
and source layout identity. A successful static render is not an executable.
