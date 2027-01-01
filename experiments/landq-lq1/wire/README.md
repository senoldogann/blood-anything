# LQ1 typed frame experiment

This is a scratch proof for the pinned, inert landq source fixture, not a released translator. It does not import or execute the project's source; it does not emit, compile, or execute Blood. Both measures are still required for any claim of migration or runtime equivalence.

## Reproduce

From this directory (Python standard library only):

```sh
PYTHONDONTWRITEBYTECODE=1 python -m unittest -q
PYTHONDONTWRITEBYTECODE=1 python run_static.py
PYTHONDONTWRITEBYTECODE=1 python run_admitted.py
PYTHONDONTWRITEBYTECODE=1 python bench_wire.py --pairs 12
```

The real-fixture integration reads only the captured `../schema/layout.json` and `../fixtures/expectations.json`. Its five call signatures and the experimental bounds are explicit profile inputs, not an implementation of those functions. Full input tuples and expected results round-trip for 34 static test expressions (68 frames). For 5 type-only assertions, 3 intermediate loop cases and 3 truthiness checks, the fixture's stronger full-value expectations must not be attributed to upstream tests.

## Typed frame

The body is plain, inert JSON: exact signed i32/boolean/printable ASCII string/null; records as `["r",qualifiedName,...orderedFieldValues]`; enums as `["e",qualifiedType,memberName]`; tuples/lists/sets as `["t",...]` / `["l",...]` / `["s",...]`; maps as `["m",[key,value],...]`. Callers supply all fields, including ones with source defaults. For collection annotations which accept a sequence, tuple vs list remains observable. Duplicate map keys and set members are refused rather than silently collapsed; maps and sets sort by canonical bytes. This map representation is **lookup-only**: it cannot preserve arbitrary source iteration order. Any lowering that observes map/set iteration must prove independence or be refused. Static schema descriptions, rules and fixture files are trusted authoring inputs, not a plugin interface for arbitrary objects. Incoming wire bytes are validated independently.

Schema compilation recognizes acyclic closed layouts, supported homogeneous hashable set keys, unambiguous tagged variants, and exact enum identity; unknown types (including float for now) or ambiguous unions fail closed. Cross-type enum/signed-int lookalikes and field loss cannot compare equal. Structural equality is typed wire equality, not a claim about all of Python's coercing equality rules. A wire refusal is not a source exception. The separate admission gate can predict a reviewed constructor error class, never represent it as an actual executed exception. Any observed exception must come from an independent allowed execution path.

Wire envelope: ASCII `["LQ1","<schema/root SHA-256>",<payload>]\n`. The SHA-256 binds reachable ordered field names, types, enum tags and values; it intentionally excludes spans and defaults (full fields required). Frames do not prove source identity. The separate domain fingerprint and origin/fixture digests belong in a run receipt. Reconstruct the verified codec before accepting a frame: a matching type ID is not equivalent to matching input domains or executable semantics.

Exact frame bytes include envelope, tag, commas, escape expansion, and newline. Semantic cells count values, not punctuation, record names or map-pair containers. Local safety ceilings are 4096 bytes, 256 semantic cells, depth 32, 32 items/container, 128 printable ASCII characters/string. They apply in addition to the narrower field rules; no project-global cap was changed. Decoding re-encodes and refuses noncanonical input. The encoder validates a value while writing bounded bytes; unordered nodes buffer keys locally for canonical sorting. Neither this bound nor cell counts are application memory or CPU measurements.

**Landq constraints:** members 1–12; each change ≤4 paths of ≤64 ASCII characters; selected member payload byte sum ≤3000 (encoded full member records, without collection delimiter); failures ≤8 in original order with duplicates preserved; named files ≤16; pre-red ≤16 IDs; lone-failure maps ≤8 keys with ≤16 IDs each; IDs nonnegative i32; windows and counters separately capped. Output unions and capped full input frames never silently truncate. Two equal numbers with different Change data remain different. Constructor invariants (e.g. minimum ≤ maximum) belong to the separate source-domain/constructor gate below. A typed frame alone does not establish an admissible source state.

`actions_proof()` tabulates conservative output bounds under explicit non-expansion assumptions: copied member sequences are subsets/permutations of admitted inputs, no added/copied occurrences beyond the input member multiset, dropped IDs at most 12, suspect ID set at most 12+16, and output scalar bounds are as declared. The largest conditional ceiling is 3268 bytes / 159 cells. This arithmetic neither proves that a lowerer obeys those assumptions, nor admits every possible Cartesian product of input bounds. Full tuple admission still needs the actual relational aggregate/frame checks.

## Source-state admission (additive, no typed frame changes)

`domain.admission_for(definitions, input_type, root_rule).admit(typed_value)` validates through the bounded typed codec, then checks reachable source-reviewed constructor predicates and returns detached canonical payload data. The generic predicate evaluator admits named schema records with no deferred methods, or only a reviewed constructor whose declaration SHA and integer field layout match the supplied guard. Unknown/deferred behavior, missing method metadata and stale specs fail closed. There is no import, eval, or execution of the source constructor. Current landq guard specs were manually reviewed: `1 <= minimum <= maximum` and `grow >= 0` for WindowPolicy, `max_infra_retries >= 0` for SettlePolicy. The static proof reports a predicate and its predicted `PolicyError` class, not an actual runtime error message or trace.

The strict frame domain is unchanged. For example, a typed WindowPolicy with minimum zero transports as data but cannot enter the source-state domain. A negative in-range i32 constructor field may be diagnosed through a second, lower-bound-relaxed codec, **only after all other transport requirements hold**; no value is admitted on that alternate diagnostic path. Outside the carrier (malformed types, excess caps, non-i32 or non-ASCII, etc.), refusal is transport, not a source exception. `PredictedSourceError.observed` is false. The detached policy snapshots contain only bounded immutable primitive tuples (no caller dataclass aliases), protecting the checked fingerprint from later mutation of an originally supplied Rule or FrameLimits.

The new admission fingerprint binds the strict frame domain plus reviewed constructor specs; `run_admitted.py` independently checks complete class and actual method span hashes against the pinned fixture bytes, verifies the existing 68-frame receipt remains identical and records 34 admitted input packets. `admitted-receipt.json` is a static admission receipt, not proof of executed constructors or full conversion. Its source/target execution fields remain false.

## Scope of the timing result

The local paired benchmark alternates two codec construction policies over exactly the same prebuilt, immutable typed values, checks identical per-frame bytes via a batch digest, and includes codec setup in both intervals. Caching by call signature within the batch reduces setup overhead. It does not time entire conversion, compilation, native execution, the original project, or prior production releases. The first paired result (`benchmark.json`) is from the earlier typed-only implementation; `benchmark-snapshot-v2.json` measures this immutable-snapshot implementation with the same workload. Neither includes source-admission checks. First TDD red logs are retained only as scratch receipts. Source tests and full-app operational parity are still outstanding.
