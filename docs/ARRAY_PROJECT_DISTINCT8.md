# Opt-in bounded-array distinct8 backend

**Status:** explicit library API for already supplied, proved vector IR. The
ordinary array-project emitter is still the reference linear implementation.
There is no automatic backend selection, CLI flag, source-to-source migration
claim, or fallback from an explicitly refused distinct8 emission.

## API and admission boundary

`emit_blood_ts_array_project_distinct8(program, domain)` returns a frozen
`Distinct8Emission`. Its backend identifier is
`blood/array-distinct-linear8-bitmap157/v1`. The target compiler pin is Blood
0.0.28, commit `c3b7430d145ebedb7248e0b92a86780d14c8c211`.

For example, the following constructs a closed, authored IR program, not a
TypeScript source snapshot. It emits Blood source; it does not run either
language or produce a provenance receipt.

```python
from blood_anything.data_ir import (
    Function, I32, Program, Ref, StableDistinct, TsArrayDomain, VecConcat, VectorT,
)
from blood_anything.blood_ts_array_project_distinct8_emit import (
    emit_blood_ts_array_project_distinct8,
)

vector = VectorT(I32)
program = Program(
    (Function((vector, vector), vector, StableDistinct(VecConcat(Ref(0), Ref(1)))),),
    0,
)
emission = emit_blood_ts_array_project_distinct8(program, TsArrayDomain(2, 32, 9999))
print(emission.source, end="")
```

The API accepts the existing bounded vector-project IR and domain only: one
or two length-prefixed dense integer vectors, at most 32 elements per argument,
values from zero through the declared maximum (at most 9999), and a vector
result within the reference proof's 64-element limit. It does not admit a
boolean root or a program without an evaluated distinct operation. It does not
infer a TypeScript call convention, packed-rest expansion, package entry,
license provenance, source identity, or source runtime behavior from an IR
graph. The caller must establish those independently when needed.

Full reference admission is repeated before reference emission. A separate
backend certificate charges an additional 4096 abstract work units and 512
logical materialization cells per expanded distinct evaluation, including
repeated evaluation through calls and expression occurrences, rather than
merely counting unique AST objects. A reference use of an already materialized
value does not itself repeat an operation. The total must fit the existing
200,000-work and 4096-materialization-cell limits. The reference result cell
and output byte caps are unchanged. These are conservative logical bounds,
not measured memory usage or machine instruction counts.

The returned object records the detached primitive domain, reference and
backend proof metadata, compiler pin, reference source SHA-256, exact emitted
source SHA-256 and source bytes as text. Unsupported shape, domain or backend
budget is an explicit refusal. The old emitter, proof, serialization,
transport status and existing generated source identities remain unchanged.

## Target-native implementation

A fresh output vector preserves the first occurrence of each value in input
order, leaving the input unchanged. For at most eight input elements the
backend uses the reference linear membership path. Above eight it uses a
zero-initialized fixed bitmap of 157 64-bit words. The admitted integer range
fits the bitmap; the helper checks the admitted value class before unsigned
index conversion. It does not sort, change ordering, leak mutable input aliases
or replace other IR operations. Capacity, checked indexing and ownership
remain subject to the pinned Blood compiler and native conformance tests.

This is a target-side implementation choice, not a claim about a
TypeScript-to-Blood speedup. It deliberately keeps the default unchanged
because the tradeoff depends on workload size, distribution and runtime.

## Evidence and limits

Two hosted A/B runs executed the same preregistered experiment at immutable
commit [c58164e7017d0a410fc9eca72700640ba0b94da8](https://github.com/senoldogann/blood-anything/commit/c58164e7017d0a410fc9eca72700640ba0b94da8):

- [Run A](https://github.com/senoldogann/blood-anything/actions/runs/53123064315/job/164502477369)
- [Run B](https://github.com/senoldogann/blood-anything/actions/runs/53123682428/job/164504450905)

Both used Blood 0.0.28 and matching compiled source/binary identities across
runs. Each completed 58 pilot and 600 measured rows. All seven preregistered
large distinct-leaf cohorts met the paired-median ratio floor of 1.15 in
both runs; all primary and startup cohorts met their respective floors
of 0.95 and 0.90. This permits small slowdowns within the gate. The measures
below are from the experiment and are not an unrestricted performance
guarantee.

| Authored target workload | Run | Reference p50 (ns/call) | distinct8 p50 (ns/call) | Median paired reference / distinct8 ratio |
| --- | --- | ---: | ---: | ---: |
| Composed root, disjoint contiguous 32+32 inputs | A | 496.696 | 304.580 | 1.631x |
| Same root | B | 428.896 | 276.789 | 1.552x |
| Distinct leaf, contiguous 64 unique values | A | 342.927 | 136.246 | 2.517x |
| Same leaf | B | 310.508 | 150.980 | 2.053x |
| Distinct leaf, sparse 64 unique values | B | 313.920 | 110.206 | 2.851x |

The per-arm p50 values and the median of paired A/B ratios are separate
statistics. The in-process call measurement includes opaque input writes and
checksum work. The experiment also checked contiguous, sparse, overlapping,
duplicate-heavy, descending, tiny and empty inputs, including the boundary
between length eight and nine. It did not execute original TypeScript or
compare source-language runtime performance.

The 264 measured kernel pairs in each run satisfied the charged heap
allocation, allocated-byte and buffer-copy checks. These are runtime counters,
not an assertion about peak physical memory. The CLI executable grew by
320 bytes (130,984 to 131,304). Observed external peak RSS maxima were 1,708
and 1,836 KiB; the experiment does not establish a memory reduction.
External CPU fields were whole-centisecond quantities and are too coarse
for fine-grained kernel claims.

Tiny input cohorts were near parity, including a few slower medians. Startup
was essentially unchanged at the median, and tail latency was not uniformly
improved. In run A the duplicate-heavy root Q had a sampled p95 increase of
36.8%; in run B the startup M cohort had an isolated p95 increase of 195.3%
(0.543 to 1.604 ms while its median was 0.504 to 0.498 ms). These tails are
reported rather than hidden by the typical-case gains. They are not a
production percentile guarantee.

For the previously pinned composed F5 IR, the experimental reference and
candidate source SHA-256 values were respectively
`9467d2764becc52326bec4916558fa463b18da909a7d948232d466efee71a17e` and
`551d143b7374da61022632e03310cfaf473f7e91a592ec880775ac6f61289adf`.
The distinct8 certificate records one expanded distinct evaluation,
21,208 work units, 2,593 logical materialization cells, 65 result cells and a
358-byte wire bound. The historic reference source identity is not rewritten.

**Risk: medium for explicitly opting in.** The added native helper and
bounded proof need continued compiler and adversarial testing. Keeping the
linear emitter as the unchanged explicit reference avoids silently selecting
a strategy for unsupported domains, tiny arrays or unmeasured workloads.
No claim is made of a universal 2x/10x gain, lower resource usage for every
call, a faster fresh CLI, source-language runtime equivalence, or a full
library/project conversion.

## Conformance

The two new unittest modules are
[`test_blood_ts_array_project_distinct8_emit.py`](../tests/test_blood_ts_array_project_distinct8_emit.py)
and [`test_blood_ts_array_project_distinct8_native.py`](../tests/test_blood_ts_array_project_distinct8_native.py).
The portable gate requires all six proof/emission tests and the independent
harness inventory test. The native gate additionally requires actual compiler
conformance for the exact F5 and multi-evaluation programs, including valid
transport, malformed transport, result ownership, linear/bitmap threshold
and private invariant probes. The native gate must run without skips. Use the
existing pinned toolchain and native CI infrastructure; no benchmark archive
or preexisting required test is replaced.
