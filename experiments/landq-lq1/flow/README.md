# Python body planning, not translation

Given module identities, exact UTF-8 bytes and qualified roots, `flow_plan.plan`
indexes declarations and bindings, walks function bodies as syntax, resolves
statically named calls, and returns dependency-first strongly connected
components. Nothing imports or interprets the supplied project. No execution,
behavior-equivalence or speedup claim is possible from this receipt.

On the pinned landq settlement/bisection slice, five roots have eight reachable
functions and four unique local call edges. There are 160 operation facts and 21
schema references. The working domain is **only** the input/output contract of
those roots; eight other functions and methods are not direct dependencies.
The 18 diagnostics on excluded bodies still matter if you expand the scope
(e.g. `named_files` calls a regular expression engine). Do not use the report
to declare the package, its policy constructors or its import side effects migrated.

## Reproduce

From this directory, in an isolated Python (tested on CPython 3.12.16):

```sh
python -I -S -B test_flow.py && python -I -S -B capture.py --check
```

The driver verifies five immutable source digests separately from the checked
receipt. It computes a fresh canonical JSON byte string and compares it exactly
with `plan.json`. Its stdout-only mode emits the same report. No install or
upstream Python import is used. Control/graph tests include an alternative
synthetic module, order-dependent boolean/condition regions, recursive calls,
UTF-8/CRLF spans, shadowed intrinsics, dynamic method receivers, mutable
writes, incorrect arguments, missing declarations, import-time calls,
and independent SCC checks for all 4,096 loop-free four-vertex digraphs.

## Consume

- `declarations` have 1-based line and 0-based UTF-8 byte column spans;
  `facts` additionally have absolute half-open byte ranges, including original
  CRLF bytes, and per-slice SHA-256 bound to the identity in `files`.
- `edges` only represents named direct calls or attached constructor post-init
  hooks. `components` orders callees before callers; recursion is a blocker,
  never a silent truncation. Unresolved higher-order calls are blockers.
- Facts are lexical/structural events in nested control regions, **not an
  executable schedule**. In particular a generator's body is deferred until
  its consumer; nested iterations/filters and boolean chains short circuit.
  A list/set comprehension materializes eagerly; a map default is an eager
  argument even on a hit. Return terminates the current path. A typed lowerer
  must enforce these facts together with source statement ordering.
- `target` is a qualified name for known calls, class patterns and selected
  typed mapping fields. For example `QueueFacts.lone_failures` identifies the
  declared receiver, not proof that arbitrary Python `Mapping.get` is pure.
  Accept only a bounded canonical immutable map at the wire boundary.
- Sources or graphs outside the supported grammar/shape are blockers; a
  resource overflow raises `FlowResourceLimit` rather than producing partial
  coverage. Caps: 256 modules, 256 KiB/module, 4 MiB total, 131,072 AST nodes,
  64 AST nesting levels. For larger inputs partition by validated boundaries;
  never truncate before checking coverage.
- Check every `blocker`, every `requires`, and the entire independent schema
  and wire contract. Even if `blockers` is empty, the report states
  `executable:false`. Class constructors and patterns require certified nominal
  layouts, class/enum validation and bounded field values. Source imports are
  modeled conservatively, not executed or proven equivalent. Presence/shape of
  a property or an overloaded operator is not modeled as purity.

## Steps before a real migration claim

1. Bind each source declaration to its schema/layout digest, including package
   initialization and constructor semantics for the admitted domain. Reject
   missing effects or arbitrary dispatch.
2. Lower each admitted expression and ordered control path from its *actual*
   AST, selecting operators by operand types, not by an application's function
   names. Bool operators can return operands; intersection, arithmetic,
   membership and union have different semantics by type. Preserve full
   structural equality, sequence order, branch priority and integer bounds.
3. Enforce bounds at every input and prove output-size/work limits; a
   placeholder tag, truncated value or empty payload is not an output.
4. Only after independent permission/isolation gates, build real Blood; run
   original and native binaries independently and compare complete outputs,
   errors and invocation receipts. Then measure end-to-end cold and warm
   translation, build, verification and execution separately.
