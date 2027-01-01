"""Explicit, static opt-in backend for proved dense nonnegative i32 vectors.

The existing V1 and V2 renderers, source profiles and evidence stay unchanged.
This backend admits no additional IR or source syntax and executes nothing.
"""
from dataclasses import dataclass
import hashlib

from . import blood_ts_array_project_emit as reference
from .data_ir import (
    Call, Let, MAX_VALUE_CELLS, MAX_VISITS, MAX_WORK, MembershipFilter,
    Program, Ref, StableDistinct, TsArrayCertificate, TsArrayDomain,
    Unsupported, VecConcat, _prove_ts_array_project,
)

BACKEND_ID = "blood/array-distinct-linear8-bitmap157/v1"
TARGET_COMPILER_VERSION = "0.0.28"
TARGET_COMPILER_COMMIT = "c3b7430d145ebedb7248e0b92a86780d14c8c211"
EXTRA_WORK_PER_DISTINCT = 4096
EXTRA_CELLS_PER_DISTINCT = 512

# Exact reviewed C2 helper from two completed native A/B experiments.
# These are source bytes, not a physical stack, heap or timing guarantee.
_DISTINCT8 = """priv fn m1_distinct(values: Vec<i32>) -> Vec<i32> fails { std.NotFound } {
    if values.len() > ARRAY_MAX_VECTOR { fail std.NotFound {} }
    let out = Vec.with_capacity<i32>(values.len())
    if values.len() <= 8u64 {
        for x in values {
            if !out.contains(x) { out.push(x) }
        }
        return out
    }
    let seen: [u64; 157] = [0u64; 157]
    for x in values {
        if x < 0i32 || x > 9999i32 { fail std.NotFound {} }
        let key = x.to_u64()
        let word = key >> 6u64
        if word >= 157u64 { fail std.NotFound {} }
        let mask = 1u64 << (key & 63u64)
        let previous = seen[word]
        if (previous & mask) == 0u64 {
            seen[word] = previous | mask
            out.push(x)
        }
    }
    out
}

"""
_LEGACY_DECLARATION_SHA256 = "0c19dde7ddcb78aa4965e17f7db89dbc61d7aaa3cd06dd877ab8e60a7582e1ea"
_DISTINCT8_SHA256 = "6dec2d0cd5eeac766d0ef229f976e6a97e9acd6cc264e1873cbbfa5771e5d347"


@dataclass(frozen=True, slots=True)
class Distinct8Certificate:
    """Backend-specific conservative abstract bounds, not runtime evidence."""
    reference: TsArrayCertificate
    expanded_distinct_evaluations: int
    max_work: int
    max_result_cells: int
    max_output_bytes: int
    max_materialized_cells: int


@dataclass(frozen=True, slots=True)
class Distinct8Emission:
    """Static emission metadata; never a source/native migration receipt."""
    backend_id: str
    target_compiler_version: str
    target_compiler_commit: str
    domain: tuple[int, int, int]  # argument count, max length, max value
    certificate: Distinct8Certificate
    reference_source_sha256: str
    source_sha256: str
    source: str


def _digest(source: str) -> str:
    return hashlib.sha256(source.encode("ascii")).hexdigest()


def _expanded_distinct_evaluations(program: Program, limit: int) -> int:
    # Called only after the complete existing exact-type/acyclic/whole-closure
    # proof. A callee's count is memoized, then added at *each* invocation.
    # Ref aliases do not evaluate their defining expression again. Let is eager
    # even when unused. The admitted IR has no branches or loops.
    memo: dict[int, int] = {}
    active: set[int] = set()
    visits = 0

    def add(*parts: int) -> int:
        total = 0
        for part in parts:
            total += part
            if total > limit:
                raise Unsupported("optimized distinct resource bounds exceeded")
        return total

    def function(ordinal: int) -> int:
        if ordinal in memo:
            return memo[ordinal]
        if ordinal in active:
            raise Unsupported("unexpected recursive optimized distinct graph")
        active.add(ordinal)
        result = expression(program.functions[ordinal].body)
        active.remove(ordinal)
        memo[ordinal] = result
        return result

    def expression(expr: object) -> int:
        nonlocal visits
        visits += 1
        if visits > MAX_VISITS:
            raise Unsupported("optimized distinct count exceeds proof visit bound")
        if type(expr) is Ref:
            return 0
        if type(expr) is Let:
            return add(expression(expr.value), expression(expr.body))
        if type(expr) is Call:
            return add(*(expression(arg) for arg in expr.args), function(expr.function))
        if type(expr) is VecConcat:
            return add(expression(expr.left), expression(expr.right))
        if type(expr) is StableDistinct:
            return add(expression(expr.value), 1)
        if type(expr) is MembershipFilter:
            return add(expression(expr.value), expression(expr.keys))
        raise Unsupported("unexpected expression in checked optimized distinct graph")

    return function(program.root)


def emit_blood_ts_array_project_distinct8(program: Program, domain: TsArrayDomain) -> Distinct8Emission:
    """Opt in to the fixed <=8 linear / >8 bitmap backend, or fail closed.

    The domain is detached before proof; all accepted values come from the
    declared dense input vectors and remain within 0..9999. The original
    proof, fresh-owner semantics and transport are required without change.
    The separate additional budget charges every potential evaluation even
    when the runtime length is tiny. No implicit fallback to linear backend.
    """
    if type(domain) is not TsArrayDomain:
        raise Unsupported("invalid TypeScript array-project domain")
    primitive_domain = (domain.arg_count, domain.max_vector_length, domain.max_arg_value)
    arity, length, maximum = primitive_domain
    if not (type(arity) is int and 1 <= arity <= 2 and
            type(length) is int and 0 <= length <= 32 and
            type(maximum) is int and 0 <= maximum <= 9999):
        raise Unsupported("invalid TypeScript array-project domain")
    snapshot = TsArrayDomain(*primitive_domain)
    _, old = _prove_ts_array_project(program, snapshot)
    # The reference certificate already charges the original linear helper.
    # Supplement it conservatively with 314 logical payload cells for the
    # 157 u64 words plus scalar/header margin (512 total) and extra abstract
    # work. This is cumulative proof accounting, not measured allocations.
    limit = min((MAX_WORK - old.max_work) // EXTRA_WORK_PER_DISTINCT,
                (MAX_VALUE_CELLS - old.max_materialized_cells) // EXTRA_CELLS_PER_DISTINCT)
    count = _expanded_distinct_evaluations(program, limit)
    if count == 0:
        raise Unsupported("no distinct evaluation in optimized distinct profile")
    work = old.max_work + count * EXTRA_WORK_PER_DISTINCT
    materialized = old.max_materialized_cells + count * EXTRA_CELLS_PER_DISTINCT
    if work > MAX_WORK or materialized > MAX_VALUE_CELLS:
        raise Unsupported("optimized distinct resource bounds exceeded")
    certificate = Distinct8Certificate(old, count, work, old.max_result_cells,
                                       old.max_output_bytes, materialized)

    # Reference generator is trusted code, not user-supplied target text.
    # It independently re-proves the original profile. Replace only its
    # exact versioned complete helper declaration; neighboring bytes, all
    # other helpers, transport, result schema and entry stay identical.
    old_block = reference._DISTINCT.strip("\n")
    if _digest(old_block + "\n\n") != _LEGACY_DECLARATION_SHA256 or _digest(_DISTINCT8) != _DISTINCT8_SHA256:
        raise Unsupported("unexpected generated distinct declaration template")
    linear = reference.emit_blood_ts_array_project(program, snapshot)
    if (type(linear) is not str or not linear.isascii() or "\r" in linear or
            not linear.startswith("namespace migrant\n\n") or
            linear.count("pub fn main()") != 1 or
            linear.count("priv fn m1_distinct(") != 1 or
            linear.count(old_block) != 1):
        raise Unsupported("unexpected generated distinct declaration")
    offset = linear.index(old_block)
    end = offset + len(old_block)
    if offset == 0 or linear[offset-1] != "\n" or end == len(linear) or linear[end] != "\n":
        raise Unsupported("unexpected generated distinct declaration boundary")
    # The reference generator has one or two separator newlines depending on
    # whether another helper follows. Do not absorb either separator.
    source = linear[:offset] + _DISTINCT8.strip("\n") + linear[end:]
    return Distinct8Emission(BACKEND_ID, TARGET_COMPILER_VERSION, TARGET_COMPILER_COMMIT,
                             primitive_domain, certificate, _digest(linear), _digest(source), source)
