"""Verify strict captured timing records; preserve historical summary math.

Only fixed repository verifier snapshots may supply the pure statistics
function. The original source, target, timing worker and historical data
reader/main are never run. This checks internal consistency, not authenticity.
"""

import argparse
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import random
import re
import stat
import sys
from types import MappingProxyType

ROOT = Path(__file__).resolve().parent
VERIFIERS = {
    "manual": (ROOT / "summarize_roman_timing.py",
               "0bdb4f74d7464de9e1a5c1e208641487136019f4b50d1cf326debb9cc28191b6"),
    "automatic": (ROOT / "automatic" / "summarize_roman_timing.py",
                  "0e4bd5474fa4c307d5faa3d0bd04440bcf80243717fb67fcc297dae993e90d82"),
}
SOURCE_SHA = "da906268fffe4ba021989168d87895c9b09b7418f1983e30449bd43ae7e146cf"
GOLD_SHA = "46808e2aae204fb8f6247a24fb0e9ae0fa5cd6e3c82c0bbde26578520b21f3bd"
TARGETS = {
    "manual": "37043630003842a44cbff0dbcf810480c442021d1d110a563dee099b1f142857",
    "automatic": "808feb06fb85e88b08727f4005795c8afff3a7e99ac7b39e459bf7103406ebc3",
}
ARCHIVED = {
    "manual": ("81ab2a5a48107dbe1995a960f26215b4d09da72cdeea200d0ccb9971fec0342f",
               "43f34b0f4075c23ea470e7363085e5747b3977f5ff2ad149f95ea9bf8fd6911b",
               "bcae19e7c4095584b29f6f936fab0334e9ccaa4ae5d74c0be07acbc4c851855e"),
    "automatic": ("547d282d3411e8db1e12ee4f9ad15454447cf01fa23b823330cd636658a66fce",
                  "3774b9ff02dc6c479de87775a4e0a4e89ab5376eefcbb709613717bac7dc99e4",
                  "63f9b6f44f2e537b7d53b7f3b89a273a05726535a36f87494ed733f6c291d7dc"),
}
FIXED_CASES = (
    "decimal-2", "edge-decimal-forty-two", "decimal-1587", "decimal-3999",
    "reverse-upper-9", "reverse-upper-499", "reverse-lower-2025", "reverse-mixed-2911",
    "edge-no-args", "edge-ignored-trailing", "edge-multi-argv", "edge-above-classic",
)
TIMER = "perf_counter_ns before process launch through wait+capture"
MAX_VERIFIER_BYTES = 65536
MAX_FILE_BYTES = 1048576
MAX_RECORD_BYTES = 4096
MAX_SESSION_NS = 120_000_000_000  # existing serial worker's 120s wall deadline
HEADER_FIELDS = frozenset(("schema_version", "kind", "session", "seed", "source_sha256",
    "target_sha256", "gold_sha256", "source_version", "source_executable_sha256", "sysname",
    "kernel_release", "machine", "cpu_affinity_count", "timer", "repeats_per_case", "case_count"))
PAIR_FIELDS = frozenset(("schema_version", "kind", "session", "pair", "case_id", "order", "timed", "source", "target"))
OBSERVATION_FIELDS = frozenset(("status", "wall_ns", "stdout_sha256", "stderr_sha256", "exit_code"))
COMPLETION_FIELDS = frozenset(("schema_version", "kind", "session", "artifact_hashes_match", "working_directory_empty", "all_observations_verified"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


@contextmanager
def open_directory(path):
    # The reviewed timing runner is POSIX/Linux. No weaker portable fallback.
    require(os.name == "posix" and os.open in os.supports_dir_fd and
            hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW"),
            "strict timing verification requires POSIX directory and no-follow support")
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        require(stat.S_ISDIR(os.fstat(fd).st_mode), "timing input must be a directory")
        yield fd
    finally:
        os.close(fd)


def read_regular_at(dirfd, name, limit):
    """Capture one fixed leaf's bytes once; refuse links and special files."""
    fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=dirfd)
    with os.fdopen(fd, "rb") as stream:
        require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), "timing input must be a regular file")
        raw = stream.read(limit + 1)
    require(len(raw) <= limit, "timing input exceeds its byte limit")
    return raw


def reviewed_stats(variant):
    path, pin = VERIFIERS[variant]
    with open_directory(path.parent) as directory:
        raw = read_regular_at(directory, path.name, MAX_VERIFIER_BYTES)
    require(digest(raw) == pin, "historical verifier digest mismatch")
    # The fixed reviewed module only defines helpers and imports stdlib at
    # top level. Never call its historical read_session or main, and never
    # present any argument-selected path to that old code.
    scope = {"__name__": "historical_timing_statistics", "__file__": str(path)}
    exec(compile(raw, str(path), "exec", dont_inherit=True, optimize=0), scope)
    return scope["stats"]


def unique_object(items):
    result = {}
    for key, value in items:
        require(key not in result, "duplicate timing JSON key")
        result[key] = value
    return result


def unsigned_integer(token):
    require(len(token) <= 15 and re.fullmatch(r"(?:0|[1-9][0-9]*)", token, re.ASCII),
            "timing integers must use bounded nonnegative decimal spelling")
    return int(token)


def reject_number(_token):
    raise ValueError("timing JSON must not contain floats or nonfinite numbers")


def strict_jsonl(raw, count):
    require(raw.isascii() and raw.endswith(b"\n") and b"\r" not in raw,
            "timing records require ASCII LF JSONL")
    lines = raw[:-1].split(b"\n")
    require(len(lines) == count and all(0 < len(line) <= MAX_RECORD_BYTES for line in lines),
            "timing record count or size differs from the declared format")
    return [json.loads(line, object_pairs_hook=unique_object, parse_int=unsigned_integer,
                       parse_float=reject_number, parse_constant=reject_number) for line in lines]


def fields(row, expected):
    require(type(row) is dict and row.keys() == expected, "unexpected timing record schema")


def exact_integer(value, expected):
    return type(value) is int and value == expected


def bounded_text(value, limit):
    return type(value) is str and 0 < len(value) <= limit and all(32 <= ord(ch) <= 126 for ch in value)


def read_gold(directory):
    raw = read_regular_at(directory, "roman-gold-96.jsonl", MAX_FILE_BYTES)
    require(digest(raw) == GOLD_SHA, "canonical timing gold digest mismatch")
    rows = strict_jsonl(raw, 96)
    gold = {}
    for row in rows:
        fields(row, {"id", "argv", "stdout", "stderr", "exit_code"})
        name = row["id"]
        require(bounded_text(name, 128) and name not in gold and type(row["argv"]) is list,
                "canonical timing gold schema mismatch")
        require(type(row["stdout"]) is str and type(row["stderr"]) is str and
                type(row["exit_code"]) is int and row["exit_code"] >= 0,
                "canonical timing gold observation mismatch")
        gold[name] = (row["exit_code"], digest(row["stdout"].encode("utf-8")),
                      digest(row["stderr"].encode("utf-8")))
    require(set(FIXED_CASES) <= gold.keys(), "canonical timing cases missing")
    return MappingProxyType(gold)


def schedule(session):
    """Exactly the pinned timing driver's protocol, including five warmups."""
    rng = random.Random(20261231 + session)
    orders = {name: ["AB"] * 15 + ["BA"] * 15 for name in FIXED_CASES}
    for order in orders.values():
        rng.shuffle(order)
    for index, name in enumerate(FIXED_CASES[:5]):
        yield index, name, "AB", False
    for index in range(30):
        names = list(FIXED_CASES)
        rng.shuffle(names)
        for name in names:
            yield index, name, orders[name][index], True


def check_header(header, variant, session):
    fields(header, HEADER_FIELDS)
    require(header["kind"] == "session" and exact_integer(header["schema_version"], 1)
            and exact_integer(header["session"], session)
            and exact_integer(header["seed"], 20261231 + session)
            and exact_integer(header["repeats_per_case"], 30)
            and exact_integer(header["case_count"], len(FIXED_CASES)), "timing session header mismatch")
    require(header["source_sha256"] == SOURCE_SHA and header["target_sha256"] == TARGETS[variant]
            and header["gold_sha256"] == GOLD_SHA and header["timer"] == TIMER,
            "timing source, target, gold or timer identity mismatch")
    runtime_sha = header["source_executable_sha256"]
    require(type(runtime_sha) is str and re.fullmatch(r"[0-9a-f]{64}", runtime_sha),
            "timing runtime digest must be SHA-256")
    for name, limit in (("source_version", 256), ("sysname", 64), ("kernel_release", 128), ("machine", 64)):
        require(bounded_text(header[name], limit), "invalid bounded timing header text")
    cpu = header["cpu_affinity_count"]
    require(cpu is None or (type(cpu) is int and 1 <= cpu <= 65536), "invalid timing CPU affinity count")


def check_observation(row, expected):
    fields(row, OBSERVATION_FIELDS)
    exit_code, stdout, stderr = expected
    require(row["status"] == "verified" and exact_integer(row["exit_code"], exit_code)
            and row["stdout_sha256"] == stdout and row["stderr_sha256"] == stderr,
            "timing observation differs from expected status, exit or channel digest")
    wall = row["wall_ns"]
    require(type(wall) is int and 1 <= wall <= MAX_SESSION_NS, "timing interval must be a bounded positive integer")
    return wall


@dataclass(frozen=True, slots=True)
class VerifiedSession:
    session: int
    raw_sha256: str
    header: MappingProxyType
    groups: tuple


def check_session(raw, variant, session, gold):
    rows = strict_jsonl(raw, 367)
    check_header(rows[0], variant, session)
    completion = rows[-1]
    fields(completion, COMPLETION_FIELDS)
    require(completion["kind"] == "completion" and exact_integer(completion["schema_version"], 1)
            and exact_integer(completion["session"], session)
            and all(completion[name] is True for name in ("artifact_hashes_match", "working_directory_empty", "all_observations_verified")),
            "timing completion incomplete or malformed")
    groups = {name: [] for name in FIXED_CASES}
    elapsed = 0
    for row, (index, name, order, timed) in zip(rows[1:-1], schedule(session), strict=True):
        fields(row, PAIR_FIELDS)
        require(row["kind"] == "pair" and exact_integer(row["schema_version"], 1)
                and exact_integer(row["session"], session) and exact_integer(row["pair"], index)
                and row["case_id"] == name and row["order"] == order and row["timed"] is timed,
                "timing pair deviates from the exact declared schedule")
        source = check_observation(row["source"], gold[name])
        target = check_observation(row["target"], gold[name])
        elapsed += source + target
        require(elapsed <= MAX_SESSION_NS, "serial timing intervals exceed the worker wall-time envelope")
        if timed:
            # Keep only verified case identity and wall values used by the pure
            # historical stats function. No mutable input object or path escapes.
            groups[name].append(MappingProxyType({"case_id": name,
                "source": MappingProxyType({"wall_ns": source}),
                "target": MappingProxyType({"wall_ns": target})}))
    require(all(len(group) == 30 for group in groups.values()), "timing case count mismatch")
    return VerifiedSession(session, digest(raw), MappingProxyType(dict(rows[0])),
                           tuple(tuple(groups[name]) for name in sorted(groups)))


def capture_sessions(variant, sessions, results_dir, canonical_dir):
    archive_dir = VERIFIERS[variant][0].parent
    with open_directory(canonical_dir) as canonical, open_directory(results_dir) as results:
        gold = read_gold(canonical)
        archived_location = os.path.samestat(os.fstat(results), archive_dir.stat(follow_symlinks=False))
        verified = []
        for session in sorted(sessions):
            raw = read_regular_at(results, f"paired-session-{session}.jsonl", MAX_FILE_BYTES)
            read_regular_at(results, f"paired-session-{session}.stderr", 0)  # must be empty
            snapshot = check_session(raw, variant, session, gold)
            if archived_location:
                require(snapshot.raw_sha256 == ARCHIVED[variant][session], "archived timing observations changed")
            verified.append(snapshot)
    return tuple(verified)


def summarize(variant, verified, stats):
    # Every byte used for the summary has already been checked and frozen.
    # Preserve the historical bootstrap RNG order and public output schema.
    all_groups, sessions = [], []
    case_groups = defaultdict(list)
    rng = random.Random(921305)
    for snapshot in verified:
        groups = snapshot.groups
        evidence = {"session": snapshot.session, "raw_sha256": snapshot.raw_sha256,
                    "metadata": dict(snapshot.header), "timed_pairs": 360, "warmup_pairs": 5}
        sessions.append({**evidence, "stats": stats(groups, rng)})
        for records in groups:
            case_groups[records[0]["case_id"]].append(records)
        all_groups.extend(groups)
    case_stats = {name: stats(groups, rng) for name, groups in sorted(case_groups.items())}
    archived = all(snapshot.raw_sha256 == ARCHIVED[variant][snapshot.session] for snapshot in verified)
    cpus = {snapshot.header["cpu_affinity_count"] for snapshot in verified}
    manual = variant == "manual"
    profile = ("manual nano-roman CLI process-launch comparison" if manual else
               "automatically migrated bounded nano-roman CLI process-launch comparison")
    scope = ("manual Blood port; fixed 12 inputs; one shared-cloud hardware class; not automatic migration, compute-only speed, or general language speed" if manual else
             "automatically generated native artifact for this admitted nano-roman profile; fixed 12 inputs; one shared-cloud hardware class; not compute-only speed or general language speed")
    return {"schema_version": 1, "profile": profile, "status": "verified paired observations",
            "all_expected_bytes_and_exit_matched": True, "scope": scope,
            "cpu_model_observed": "AMD EPYC 9V74 80-Core Processor" if archived else None,
            "available_affinity_cpus": next(iter(cpus)) if len(cpus) == 1 else None,
            "visible_memory_kib": 10206448 if archived else None, "cpu_quota": None, "peak_rss": None,
            "sessions": sessions, "case_stats": case_stats, "pooled": stats(all_groups, rng),
            "per_case_order": "15 AB / 15 BA per session, pseudorandom order",
            "timing": "monotonic ns from immediately before process launch through wait and both channel captures, inside already-started common sealed worker; worker setup excluded"}


def main(argv=None):
    if sys.flags.optimize != 0:
        print("Python optimization (-O/-OO) is unsupported for timing verification", file=sys.stderr)
        return 2
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("variant", choices=VERIFIERS)
    parser.add_argument("sessions", type=int, nargs="+", choices=range(3))
    parser.add_argument("--results-dir", type=Path)
    parser.add_argument("--canonical-dir", type=Path, help="automatic variant only")
    args = parser.parse_args(argv)
    if len(set(args.sessions)) != len(args.sessions):
        parser.error("duplicate requested session")
    if args.variant == "manual" and args.canonical_dir is not None:
        parser.error("--canonical-dir is supported only with automatic")
    try:
        stats = reviewed_stats(args.variant)
        result_dir = args.results_dir or VERIFIERS[args.variant][0].parent
        verified = capture_sessions(args.variant, args.sessions, result_dir, args.canonical_dir or ROOT)
        result = summarize(args.variant, verified, stats)
        print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    except (AssertionError, OSError, ValueError, TypeError, KeyError, IndexError, ArithmeticError, RecursionError) as error:
        detail = str(error) or "timing record validation failed"
        print(f"Timing evidence verification failed: {detail}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
