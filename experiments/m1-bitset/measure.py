"""M1 target-native A/B experiment only; never execute the upstream TS."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import stat
import statistics
import subprocess
import sys
import tempfile
import time
from collections import Counter

BASE_COMMIT = "6f2dbeb30dbebecf51b44484102cfc4d177b7679"
BASE_TREE = "fd1e54c6538143c4eee47e56ce101421c3587433"
BASE_FILES = 288
BASE_BYTES = 4694985
BASE_MANIFEST_PIN = "cedeb751611f2c3f2ac4147a95aa52b16d2f0526518413d8497f8bb24fb352b7"
EVENT_REF = "refs/heads/experiment/m1-bitset-timing-20270101"
EVENT_REPO = "senoldogann/blood-anything"
EVENT_MAX_BYTES = 2 * 1024 * 1024
F5_PIN = "720031f61d51c378ab439413a111723e5692f89d8275d8e4363f2575cc71e175"
A_PIN = "9467d2764becc52326bec4916558fa463b18da909a7d948232d466efee71a17e"
OLD_HELPER_PIN = "b725f2bc783c79be1a4542bf7dff884757109d207a76008790b373c2dff228d8"
SNIPPET_PIN = "7815576cbbd10338cfa3c9604375d286d6d433dfd93344608902d3d1b9f86ae4"
DRIVER_PIN = "2800707924844afac3fbc0d8bf23d2a1d4e758256b03037c9cfde30acd4212dd"
B_PIN = "855bd2cce9e4805a36fb4fc47cde9dcb1718aabba5a57bda98299ecb60fa77e2"
DRIVER_PINS = {
    "A": "68a4d8a5dcc19121a771d4a9dfb2c72c2e656523aaf1257c2414ce422b5d301e",
    "B": "f75174cbc54fd4c45d989ccdc57a830e6949dd4fd6b14f021e97b34a88cfd9b4",
}
ARCHIVE_PIN = "6722f48ec0407017595c0539682077132385607710f1657e3766884a6483365b"
VERSION = b"blood 0.0.28 (#de7e0ab5, store vintage #b6a0044a)"
HEADER = b"namespace migrant\n\n"
ENTRY = b"pub fn main() -> u8 needs {std.sys.Env,std.sys.Stdio} fails {std.sys.IoError} {\n"
TIME = "/usr/bin/time"
U64 = (1 << 64) - 1
MODE = {"root": 0, "distinct": 1, "present": 2, "absent": 3, "concat": 4}
CONTROLS = frozenset(("E", "T", "Q"))
PILOT_N = 2000
PILOT_WARM = 200
WARM = 1000
MIN_NS = 2_000_000
PILOT_TARGET_NS = 2 * MIN_NS
MEASURE_ITERATIONS = (64000, 128000)
MEASURE_BUDGET_NS = 300_000_000_000
PROJECTED_BUDGET_NS = 240_000_000_000
CORRECTNESS_BUDGET_NS = 240_000_000_000


class Gate(Exception):
    """Fixed diagnostic only; never print arbitrary process output."""


def need(condition, stage):
    if not condition:
        raise Gate(stage)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read_regular(path, maximum):
    need(path.is_file() and not path.is_symlink(), "regular-file")
    with path.open("rb") as stream:
        raw = stream.read(maximum + 1)
    need(len(raw) <= maximum, "file-cap")
    return raw


def exact(raw, n, pin, tag):
    need(len(raw) == n and digest(raw) == pin, tag)
    return raw


def record(kind, **fields):
    # Only callers constructing known public experiment fields call this.
    print(json.dumps({"kind": kind, **fields}, sort_keys=True,
                     separators=(",", ":"), ensure_ascii=True, allow_nan=False), flush=True)


def argv_vec(values):
    need(type(values) is tuple and len(values) <= 64
         and all(type(v) is int and 0 <= v <= 9999 for v in values), "vector-domain")
    return tuple(map(str, (len(values), *values)))


def bank():
    mixed = tuple(300 * i + 1 for i in range(32))
    mixed_right = tuple(x for pair in zip(mixed[::2],
                       (300 * i + 99 for i in range(16))) for x in pair)
    return {
        "E": ((), ()),
        "T": ((9999, 0), (9999,)),
        "Q": ((9999,) * 32, (9999,) * 32),
        "D": ((0, 9999) * 16, (9999, 0) * 16),
        "L": (tuple(range(32)), tuple(range(32, 64))),
        "H": (tuple(range(32)), tuple(range(9999, 9967, -1))),
        "O": (tuple(range(32)), tuple(range(16, 48))),
        "M": (mixed, mixed_right),
    }


def variants(name):
    a, b = bank()[name]
    need(len(a) <= 32 and len(b) <= 32, "root-domain")
    return (a, b), (a[::-1], b[::-1])


def operations(a, b):
    # Independent order by first position and set arithmetic; not IR prediction.
    aa, bb = set(a), set(b)
    joined = a + b
    common = tuple(x for x in a if x in bb)
    union = tuple(sorted(aa | bb, key=joined.index))
    return common, union, tuple(sorted(aa ^ bb, key=joined.index))


def operands(mode, a, b):
    common, union, root = operations(a, b)
    if mode == "root":
        return a, b, root
    if mode == "distinct":
        return a + b, (), union
    if mode == "present":
        return a, b, common
    if mode == "absent":
        # Actual root-derived union and intersection, not arbitrary 64-vectors.
        return union, common, tuple(x for x in union if x not in set(common))
    if mode == "concat":
        return a, b, a + b
    raise Gate("unknown-mode")


def cells():
    return tuple(("root", name) for name in bank()) + tuple(
        (mode, name) for mode in ("distinct", "present", "absent", "concat") for name in ("O", "M"))


def cell_vectors(cell):
    mode, name = cell
    (a0, b0, g0), (a1, b1, g1) = tuple(operands(mode, a, b) for a, b in variants(name))
    for value in (a0, b0, a1, b1, g0, g1):
        argv_vec(value)
    need(len(b0) <= 32 and len(b1) <= 32, "leaf-right-domain")
    need(mode in ("distinct", "absent") or max(len(a0), len(a1)) <= 32, "leaf-left-domain")
    need(mode != "distinct" or b0 == b1 == (), "distinct-right-domain")
    return a0, b0, a1, b1, g0, g1


def score(values):
    return len(values) * 100_000_000 + sum((i + 1) * x for i, x in enumerate(values))


def expected_checksum(cell, n):
    *_, g0, g1 = cell_vectors(cell)
    value = ((n + 1) // 2) * score(g0) + (n // 2) * score(g1)
    need(0 <= value <= U64, "checksum-overflow")
    return value


def driver_args(cell, warm, n):
    need(type(warm) is int and type(n) is int
         and ((warm, n) in ((0, 64), (PILOT_WARM, PILOT_N))
              or (warm == WARM and n in MEASURE_ITERATIONS)), "unapproved-iteration")
    args = (str(MODE[cell[0]]), str(warm), str(n))
    for vector in cell_vectors(cell):
        args += argv_vec(vector)
    need(len(args) <= 329, "driver-argv-cap")
    return args


def driver_invalid_args():
    # Fixed target-only benchmark control refusals. Original user input
    # parsing remains independently tested in the unmodified CLI.
    tail = driver_args(("root", "E"), 0, 64)[3:]
    bad = (("0", "0064"), ("0000", "64"), ("+0", "64"), ("0", "+64"),
           ("0", "-64"), ("0", "64000"), ("200", "64"), ("200", "02000"),
           ("01000", "64000"), ("1000", "4000"), ("1000", "8000"),
           ("1000", "064000"), ("1000", "128001"), ("1000", "12800"),
           ("1000", "64001"), ("1000", "1280000"), ("0", ""), ("0", "\uff16\uff14"),
           ("1000", "0128000"), ("1000", "2000"))
    return tuple(("0", warm, count) + tail for warm, count in bad)


def wire(value):
    return (json.dumps({"schema": {"vector": "i32"}, "value": value},
                       separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")


def uint(token):
    need(re.fullmatch(rb"(0|[1-9][0-9]{0,19})", token) is not None, "counter-token")
    x = int(token)
    need(x <= U64, "counter-width")
    return x


def rss_token(token):
    if token == b"none":
        return None
    value = uint(token)
    need(value > 0, "rss-zero")
    return value


def decode_metrics(raw, cell, warm, n, parent_ns):
    need(0 < len(raw) <= 512 and raw.endswith(b"\n") and raw.count(b"\n") == 1
         and b"\r" not in raw, "metrics-frame")
    parts = raw[:-1].split(b"\t")
    need(len(parts) == 17 and parts[0] == b"M1BENCH", "metrics-schema")
    mode, w, count, checksum, elapsed, allocs, heap, copies, *single = map(uint, parts[1:15])
    need((mode, w, count, checksum) == (MODE[cell[0]], warm, n, expected_checksum(cell, n)),
         "metrics-identity-or-checksum")
    need(0 < elapsed <= 5_000_000_000 and elapsed <= parent_ns + 10_000_000,
         "metrics-time-envelope")
    # Broad protocol bounds, not asserted physical allocator/RSS budgets.
    for value in (allocs, copies, single[0], single[2], single[3], single[5]):
        need(value <= 10**12, "metrics-operation-envelope")
    for value in (heap, single[1], single[4]):
        need(value <= 1 << 55, "metrics-byte-envelope")
    return {
        "elapsed_ns": elapsed, "checksum": checksum, "iterations": count, "warmup": w,
        "heap_allocs": allocs, "heap_bytes": heap, "buffer_copies": copies,
        "single0": single[:3], "single1": single[3:],
        "rss_bytes": rss_token(parts[15]), "peak_rss_bytes": rss_token(parts[16]),
    }


def decode_time(raw, outer_ns):
    match = re.fullmatch(rb"([0-9]{1,3})\.([0-9]{2})\t([0-9]{1,3})\.([0-9]{2})\t([1-9][0-9]{0,9})\n", raw)
    need(match is not None, "time-format")
    u = int(match[1]) * 100 + int(match[2])
    s = int(match[3]) * 100 + int(match[4])
    rss = int(match[5])
    need(u + s <= 1000 and (u + s) * 10_000_000 <= outer_ns + 100_000_000,
         "cpu-time-envelope")
    return {"user_centiseconds": u, "sys_centiseconds": s, "max_rss_kib": rss}


def pair_order(cell_number, pair):
    return ("A", "B") if (cell_number + pair) % 2 == 0 else ("B", "A")


def noncontrol(cell):
    mode, name = cell
    return (mode == "root" and name not in CONTROLS) or mode in ("distinct", "present", "absent")


def choose_schedule(pilot, cli_pilot):
    # Only minimum timer floor and total wall of both arms are used here.
    need(set(pilot) == set(cells()) and set(cli_pilot) == {"T", "O", "M"}, "pilot-coverage")
    for rows in pilot.values():
        need(set(rows) == {"A", "B"}, "pilot-arm")
    for rows in cli_pilot.values():
        need(set(rows) == {"A", "B"}, "pilot-cli-arm")
    for n in MEASURE_ITERATIONS:
        if not all(row["elapsed_ns"] * n >= PILOT_TARGET_NS * PILOT_N
                   for cell, arms in pilot.items() if noncontrol(cell) for row in arms.values()):
            continue
        for pairs in (20, 16, 12):
            projected = sum(
                2 * sum(r["parent_wall_ns"] for r in arms.values())
                * (n + WARM) * (pairs if cell[0] == "root" else 6)
                for cell, arms in pilot.items()
            )
            # Round up and include separately measured fresh CLI response.
            projected = (projected + PILOT_N + PILOT_WARM - 1) // (PILOT_N + PILOT_WARM)
            projected += 24 * sum(sum(r["parent_wall_ns"] for r in arms.values())
                                  for arms in cli_pilot.values())
            if projected <= PROJECTED_BUDGET_NS:
                return n, pairs, projected
    raise Gate("pilot-no-timer-budget-fit")


def exact_keys(root_pairs):
    need(root_pairs in (12, 16, 20), "root-pair-count")
    return {(*cell, pair, arm) for cell in cells()
            for pair in range(root_pairs if cell[0] == "root" else 6)
            for arm in ("A", "B")} | {
                ("startup", name, pair, arm) for name in ("T", "O", "M")
                for pair in range(12) for arm in ("A", "B")}


def transpose_metrics(rows, root_pairs):
    keys = exact_keys(root_pairs)
    need(len(rows) == len(keys) and {r["key"] for r in rows} == keys,
         "complete-measurement-set")
    out = {}
    for row in rows:
        mode, name, pair, arm = row["key"]
        k = (mode, name)
        out.setdefault(k, {}).setdefault(pair, {})[arm] = row["metrics"]
    return out


def p95(values):
    return sorted(values)[math.ceil(.95 * len(values)) - 1]


def summary(rows, root_pairs):
    grouped = transpose_metrics(rows, root_pairs)
    answer = []
    for (mode, name), pairs in sorted(grouped.items()):
        need(all(set(arms) == {"A", "B"} for arms in pairs.values()), "unpaired-row")
        field = "parent_wall_ns" if mode == "startup" else "elapsed_ns"
        a = [arms["A"][field] for arms in pairs.values()]
        b = [arms["B"][field] for arms in pairs.values()]
        need(all(x > 0 for x in a + b), "nonpositive-timing")
        report = {"mode": mode, "stratum": name, "pairs": len(a),
                  "A_p50_ns": statistics.median(a), "B_p50_ns": statistics.median(b)}
        # Controls are descriptive, including durations below the timer floor.
        if mode == "startup" or noncontrol((mode, name)):
            report["paired_median_A_over_B"] = statistics.median(x / y for x, y in zip(a, b))
        if mode in ("root", "startup"):
            report.update(A_p95_ns=p95(a), B_p95_ns=p95(b),
                          p95_is_sample_max=len(a) < 20)
        else:
            report.update(A_range_ns=[min(a), max(a)], B_range_ns=[min(b), max(b)])
        if mode != "startup":
            report["control"] = not noncontrol((mode, name))
            for arm in ("A", "B"):
                arm_rows = [v[arm] for v in pairs.values()]
                report[arm + "_resource_medians"] = {
                    field: statistics.median(row[field] for row in arm_rows)
                    for field in ("heap_allocs", "heap_bytes", "buffer_copies", "max_rss_kib",
                                  "user_centiseconds", "sys_centiseconds")
                }
                report[arm + "_per_call_medians"] = {
                    field: statistics.median(row[field] / row["iterations"] for row in arm_rows)
                    for field in ("heap_allocs", "heap_bytes", "buffer_copies")
                }
                report[arm + "_single_call_medians"] = {
                    slot: [statistics.median(row[slot][i] for row in arm_rows) for i in range(3)]
                    for slot in ("single0", "single1")
                }
                report[arm + "_elapsed_per_call_ns_p50"] = statistics.median(
                    row["elapsed_ns"] / row["iterations"] for row in arm_rows)
        answer.append(report)
    return answer


def source_variants(original, snippet, driver):
    exact(original, 4541, A_PIN, "generated-A")
    exact(snippet, 1816, SNIPPET_PIN, "candidate-snippet")
    exact(driver, 6884, DRIVER_PIN, "benchmark-driver")
    need(original.count(b"priv fn m1_distinct(") == original.count(b"priv fn json1(") == 1
         and original.count(ENTRY) == 1, "generated-markers")
    left = original.index(b"priv fn m1_distinct(")
    right = original.index(b"priv fn json1(")
    need((left, right) == (1668, 2596), "generated-spans")
    exact(original[left:right], 928, OLD_HELPER_PIN, "generated-helper-block")
    b = original[:left] + snippet + original[right:]
    exact(b, 5429, B_PIN, "generated-B")
    need(driver.startswith(HEADER) and driver.count(b"pub fn main()") == 1, "driver-entry")
    result = {"A": original, "B": b}
    timed_sources = {}
    for arm, source in result.items():
        need(source.startswith(HEADER) and source.count(ENTRY) == 1, "source-entry")
        prefix = source[:source.index(ENTRY)]
        timed = prefix + driver[len(HEADER):]
        exact(timed, 10523 if arm == "A" else 11411, DRIVER_PINS[arm], "timed-source")
        need(timed.count(HEADER) == timed.count(b"pub fn main()") == 1, "timed-entry")
        timed_sources[arm] = timed
    return result, timed_sources


def proof(f5, check, types):
    Ref, Let, Call, VecConcat, StableDistinct, MembershipFilter = types
    def ops(expr):
        if type(expr) is Ref:
            return Counter()
        if type(expr) is Let:
            return ops(expr.value) + ops(expr.body)
        if type(expr) is Call:
            result = ops(f5.PLAN.functions[expr.function].body)
            for arg in expr.args:
                result.update(ops(arg))
            return result
        if type(expr) is VecConcat:
            return Counter(concat=1) + ops(expr.left) + ops(expr.right)
        if type(expr) is StableDistinct:
            return Counter(distinct=1) + ops(expr.value)
        if type(expr) is MembershipFilter:
            return Counter(membership=1) + ops(expr.value) + ops(expr.keys)
        raise Gate("proof-node")
    c = check(f5.PLAN, f5.DOMAIN)
    need((c.max_work, c.max_materialized_cells, c.max_result_cells, c.max_output_bytes)
         == (17112, 2081, 65, 358), "reference-proof")
    count = ops(f5.PLAN.functions[f5.PLAN.root].body)
    need(count == Counter(concat=1, distinct=1, membership=2), "root-operation-count")
    # .28 10000-bit BitSet reserves 157 u64 words; native normal class 11
    # rounds cap to 192 words. Charge 512 logical i32-equivalent cells/set
    # (384 rounded payload + conservative 128 metadata/scratch margin).
    # These are not physical allocator/RSS or measured instruction bounds.
    sets = count["membership"] + count["distinct"]
    aggregate = c.max_materialized_cells + sets * 512
    abstract_work = c.max_work + sets * 4096
    need(aggregate == 3617 <= 4096 and abstract_work == 29400 <= 200000, "candidate-proof")
    return {"reference_materialized": c.max_materialized_cells,
            "candidate_materialized": aggregate, "candidate_abstract_work": abstract_work,
            "bitsets_per_root": sets, "requested_u64_words": 157,
            "normal_rounded_u64_words": 192}


def guard_event(env):
    sha = env.get("GITHUB_SHA", "")
    run_id = env.get("GITHUB_RUN_ID", "")
    event_path = env.get("GITHUB_EVENT_PATH", "")
    need(env.get("GITHUB_ACTIONS") == "true"
         and env.get("GITHUB_REPOSITORY") == EVENT_REPO
         and env.get("GITHUB_EVENT_NAME") == "push"
         and env.get("GITHUB_REF") == EVENT_REF
         and type(sha) is str and re.fullmatch(r"[0-9a-f]{40}", sha) is not None
         and sha != "0" * 40
         and type(run_id) is str and re.fullmatch(r"[1-9][0-9]{0,19}", run_id) is not None
         and env.get("GITHUB_RUN_ATTEMPT") == "1"
         and type(event_path) is str and Path(event_path).is_absolute(),
         "experiment-event")
    raw = read_regular(Path(event_path), EVENT_MAX_BYTES)
    need(type(raw) is bytes and 0 < len(raw) <= EVENT_MAX_BYTES, "experiment-event-frame")
    def unique_fields(items):
        result = {}
        for key, value in items:
            need(key not in result, "experiment-event-duplicate")
            result[key] = value
        return result
    def invalid_constant(_):
        raise Gate("experiment-event-json")
    try:
        event = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields,
                           parse_constant=invalid_constant)
    except (UnicodeError, ValueError, RecursionError):
        raise Gate("experiment-event-json") from None
    need(type(event) is dict and event.get("created") is True
         and event.get("deleted") is False and event.get("before") == "0" * 40
         and event.get("after") == sha and event.get("ref") == EVENT_REF
         and type(event.get("repository")) is dict
         and event["repository"].get("full_name") == EVENT_REPO,
         "experiment-event-payload")
    return {"event": "push", "repository": EVENT_REPO, "ref": EVENT_REF,
            "created": True, "deleted": False, "before": "0" * 40, "after": sha,
            "run_id": run_id, "run_attempt": 1}


def guard_checkout_path(root, experiment_file):
    event_scope = guard_event(os.environ)
    ws = Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True)
    expected = ws / "base"
    need(root == expected and not expected.is_symlink() and expected.is_dir(), "experiment-base-path")
    need(experiment_file.resolve(strict=True).parent ==
         ws / "experiment/experiments/m1-bitset", "experiment-script-path")
    return event_scope


def parse_base_tree(raw):
    # This canonical listing pin was obtained from the immutable, untruncated
    # GitHub recursive BASE_TREE; every record is independently verified below.
    rows = raw.split(b"\0")
    need(rows[-1] == b"" and len(rows) == BASE_FILES + 1, "base-files")
    records = {}
    for item in rows[:-1]:
        fields = item.split(b"\t")
        need(len(fields) == 2, "base-tree-record")
        info, rel = fields
        parts = info.split()
        need(len(parts) == 4 and parts[0] in (b"100644", b"100755")
             and parts[1] == b"blob" and re.fullmatch(rb"[0-9a-f]{40}", parts[2]) is not None
             and re.fullmatch(rb"0|[1-9][0-9]{0,7}", parts[3]) is not None,
             "base-tree-record")
        need(re.fullmatch(rb"[A-Za-z0-9._/-]+", rel) is not None
             and not any(p in (b"", b".", b"..", b".git") for p in rel.split(b"/")),
             "base-tree-path")
        path = rel.decode("ascii")
        need(path not in records, "base-tree-duplicate")
        records[path] = (parts[0].decode("ascii"), parts[2].decode("ascii"), int(parts[3]))
    canonical = b"".join(f"{mode} {sha} {size} {path}\n".encode("ascii")
                         for path, (mode, sha, size) in sorted(records.items()))
    need(sum(size for _,_,size in records.values()) == BASE_BYTES
         and digest(canonical) == BASE_MANIFEST_PIN, "base-manifest-pin")
    return records


def verify_tracked_blob(path, entry, listed):
    mode, expected_sha, size = entry
    def matches(info):
        return stat.S_ISREG(info.st_mode) and info.st_size == size \
            and not (info.st_mode & 0o7000) \
            and bool(info.st_mode & 0o111) == (mode == "100755")
    def unchanged(a, b):
        return os.path.samestat(a, b) and a.st_size == b.st_size \
            and a.st_mode == b.st_mode and a.st_mtime_ns == b.st_mtime_ns \
            and a.st_ctime_ns == b.st_ctime_ns
    need(matches(listed), "base-blob-metadata")
    # Standard Linux hosted runner. Don't follow the final entry if it has
    # changed into a symlink/FIFO between the inventory and the open.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        first = os.fstat(fd)
        need(matches(first) and unchanged(listed, first), "base-blob-identity")
        sha = hashlib.sha1(b"blob " + str(size).encode("ascii") + b"\0", usedforsecurity=False)
        count = 0
        while count <= size:
            block = os.read(fd, min(65536, size + 1 - count))
            if not block:
                break
            count += len(block)
            sha.update(block)
        need(count == size and sha.hexdigest() == expected_sha, "base-blob-digest")
        final = os.fstat(fd)
        need(unchanged(first, final), "base-blob-identity")
    finally:
        os.close(fd)
    need(unchanged(first, path.lstat()), "base-blob-identity")


def verify_base_contents(root, records):
    # Enumerate physical entries, including ignored and empty directories,
    # against the exact tree. Only the checkout's root .git directory is
    # excluded; no build/cache/npm/pycache path is exempt.
    wanted_dirs = {parent.as_posix() for path in records for parent in Path(path).parents
                   if parent.as_posix() != "."}
    need(not (wanted_dirs & records.keys()) and stat.S_ISDIR(root.lstat().st_mode),
         "base-tree-directory")
    seen_files, seen_dirs = set(), set()
    seen_git = False
    pending = [(root, "")]
    while pending:
        parent, prefix = pending.pop()
        for path in parent.iterdir():
            rel = prefix + path.name
            info = path.lstat()
            if rel == ".git":
                need(not seen_git and stat.S_ISDIR(info.st_mode), "base-git-directory")
                seen_git = True
            elif rel in wanted_dirs:
                need(rel not in seen_dirs and stat.S_ISDIR(info.st_mode), "base-tree-directory")
                seen_dirs.add(rel)
                pending.append((path, rel + "/"))
            else:
                need(rel in records and rel not in seen_files, "base-extra-entry")
                verify_tracked_blob(path, records[rel], info)
                seen_files.add(rel)
    need(seen_git and seen_files == records.keys() and seen_dirs == wanted_dirs,
         "base-missing-entry")


def verify_base(root):
    # Read-only Git checks + independent physical tree/hash verification before
    # importing any project code. Clean index flags alone prove no content.
    git = "/usr/bin/git"
    def read(*args):
        r = subprocess.run([git, "--no-replace-objects", "-c", "core.fsmonitor=false",
                            "-c", "core.hooksPath=/dev/null", "--no-optional-locks", *args],
                           cwd=root, stdin=subprocess.DEVNULL,
                           env={"PATH": "", "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
                                "GIT_CONFIG_GLOBAL": "/dev/null"}, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=10, check=False)
        need(r.returncode == 0 and not r.stderr and len(r.stdout) <= 100_000, "base-git")
        return r.stdout
    need(read("rev-parse", "HEAD") == BASE_COMMIT.encode("ascii") + b"\n", "base-commit")
    need(read("rev-parse", "HEAD^{tree}") == BASE_TREE.encode("ascii") + b"\n", "base-tree")
    need(read("status", "--porcelain", "--untracked-files=all", "--ignored") == b"", "base-clean")
    records = parse_base_tree(read("ls-tree", "-r", "-l", "-z", BASE_TREE))
    verify_base_contents(root, records)


def load_base(root):
    verify_base(root)
    exact(read_regular(root / "blood_anything/data_ir.py", 60000), 45130,
          "fda3f5da03b3a0c97476defc67451181d6f6abea4c4688a244fc7aec30ee2a5c", "data-ir-pin")
    exact(read_regular(root / "blood_anything/blood_ts_array_project_emit.py", 15000), 9425,
          "146c3618bc6f30ec992ad2713a968108eccd5febda7a29d529d39dd1572ff155", "emitter-pin")
    sys.path.insert(0, str(root))
    from blood_anything.blood_ts_array_project_emit import emit_blood_ts_array_project
    from blood_anything.data_ir import check_ts_array_project, Ref, Let, Call, VecConcat, StableDistinct, MembershipFilter
    from blood_anything.process_capture import run_captured
    from blood_anything.process_environment import blood_compiler_environment, runtime_environment
    test = root / "tests/test_blood_ts_array_project_native.py"
    exact(read_regular(test, 20000), 18702, F5_PIN, "f5-test")
    spec = importlib.util.spec_from_file_location("m1_frozen_authored_native", test)
    f5 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(f5)
    proof_record = proof(f5, check_ts_array_project, (Ref, Let, Call, VecConcat, StableDistinct, MembershipFilter))
    return f5, emit_blood_ts_array_project, run_captured, blood_compiler_environment, runtime_environment, proof_record


def executable_identity(path):
    # Owned test-directory artifact only. Stream hash and validate its
    # identity/readback; this isn't protection against hostile local races.
    need(path.is_file() and not path.is_symlink() and os.access(path, os.X_OK), "binary-file")
    with path.open("rb") as stream:
        first = os.fstat(stream.fileno())
        need(stat.S_ISREG(first.st_mode) and 0 < first.st_size <= 268435456, "binary-size")
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
        after = os.fstat(stream.fileno())
    now = path.lstat()
    need(os.path.samestat(first, after) and os.path.samestat(first, now)
         and first.st_size == after.st_size == now.st_size
         and first.st_mtime_ns == after.st_mtime_ns == now.st_mtime_ns
         and stat.S_ISREG(now.st_mode), "binary-readback")
    return sha, first.st_size


def distinct_pair(identities, suffix):
    need(suffix in ("cli", "ownership", "kernel"), "artifact-suffix")
    a, b = identities["A-" + suffix], identities["B-" + suffix]
    need(a[0] != b[0], "identical-arm-binaries")


def validate_artifacts(expected, actual):
    labels = {arm+"-"+suffix for arm in ("A","B") for suffix in ("cli","ownership","kernel")}
    need(set(expected) == set(actual) == labels, "artifact-inventory")
    need(expected == actual, "artifact-changed")
    for suffix in ("cli","ownership","kernel"):
        distinct_pair(actual, suffix)


class Runner:
    def __init__(self, base, work, deps, event_scope):
        self.base, self.work = base, work
        self.event_scope = event_scope
        self.f5, self.emit, self.capture, self.compiler_env, self.runtime_env, self.proof_record = deps
        self.compiler = str(Path(os.environ["BLOOD_ANYTHING_REAL_COMPILER"]).resolve(strict=True))
        self.deadline = time.monotonic_ns() + CORRECTNESS_BUDGET_NS
        self.serial = 0
        self.artifacts = {}

    def observe(self, stage, command, cwd, environment, timeout):
        seconds = min(timeout, (self.deadline - time.monotonic_ns()) // 1_000_000_000)
        need(seconds >= 1, "stage-deadline")
        start = time.monotonic_ns()
        obs = self.capture(list(command), cwd, b"", int(seconds), environment, 65536)
        wall = time.monotonic_ns() - start
        if obs.error is not None or obs.exit_code is None:
            record("failed-observation", **self.f5.observation_diagnostic(stage, obs))
            raise Gate("process-capture")
        return obs, wall

    def accept(self, stage, obs, expected, quiet=None):
        good = obs.exit_code == expected
        if quiet is not None:
            good = good and obs.stderr == quiet
        if not good:
            record("failed-observation", **self.f5.observation_diagnostic(stage, obs))
            raise Gate("observation-failed")

    def compiler_step(self, stage, root, *args, quiet=False):
        obs, _ = self.observe(stage, (self.compiler, *args), root, self.compiler_env(), 90)
        self.accept(stage, obs, 0, b"" if quiet else None)
        return obs

    def compile(self, label, source):
        root = self.work / label
        root.mkdir()
        record("artifact-start", label=label, source_sha256=digest(source))
        (root / "main.blood").write_bytes(source)
        (root / "package.blood").write_bytes(self.f5.PACKAGE)
        stage = "original" if label == "A-cli" else "probe"
        self.compiler_step("check-" + stage, root, "check", "main.blood", "--offline", quiet=True)
        self.compiler_step("lint-" + stage, root, "lint", "main.blood", quiet=True)
        binary = root / "migrant"
        self.compiler_step("build-" + stage, root, "build", "migrant.main",
                           "--release", "-o", str(binary), "--offline")
        need((root / "main.blood").read_bytes() == source, "source-readback")
        need((root / "package.blood").read_bytes() == self.f5.PACKAGE, "package-readback")
        binary_sha, binary_size = executable_identity(binary)
        need(label not in self.artifacts, "artifact-label-reuse")
        self.artifacts[label] = (binary, (binary_sha, binary_size))
        record("artifact", label=label, source_sha256=digest(source),
               binary_sha256=binary_sha, binary_bytes=binary_size,
               compiler_archive_sha256=ARCHIVE_PIN, release=True)
        return binary

    def artifact_hashes(self):
        return {label: identity for label, (_, identity) in self.artifacts.items()}

    def recheck_artifacts(self, phase):
        expected = self.artifact_hashes()
        actual = {label: executable_identity(path) for label, (path, _) in self.artifacts.items()}
        validate_artifacts(expected, actual)
        record("artifact-readback", phase=phase, identities=actual)

    def exact_run(self, binary, args, expected, stage="run-valid"):
        obs, wall = self.observe(stage, (str(binary), *args), binary.parent,
                                 self.runtime_env(), 5)
        if (obs.exit_code, obs.stdout, obs.stderr) != expected:
            record("failed-observation", **self.f5.observation_diagnostic(stage, obs))
            raise Gate("exact-target-mismatch")
        return wall

    def measure(self, binary, cell, warm, n):
        self.serial += 1
        stats = self.work / f"time-{self.serial:04d}.txt"
        need(not stats.exists(), "time-collision")
        command = (TIME, "-f", "%U\t%S\t%M", "-o", str(stats), "--",
                   str(binary), *driver_args(cell, warm, n))
        obs, wall = self.observe("run-valid", command, binary.parent, self.runtime_env(), 5)
        self.accept("run-valid", obs, 0, b"")
        raw_time = read_regular(stats, 128)
        stats.unlink()
        result = decode_metrics(obs.stdout, cell, warm, n, wall)
        result.update(decode_time(raw_time, wall))
        result["parent_wall_ns"] = wall
        return result

    def startup(self, binary, name):
        a,b = variants(name)[0]
        return {"parent_wall_ns": self.exact_run(binary, argv_vec(a)+argv_vec(b),
                (0, wire(operations(a,b)[2]), b""))}

    def run(self, source_root):
        snippet = read_regular(source_root / "candidate_helpers.blood", 4000)
        driver = read_regular(source_root / "driver.blood", 10000)
        original = self.emit(self.f5.PLAN, self.f5.DOMAIN).encode("ascii")
        originals, timed = source_variants(original, snippet, driver)
        need(Path(TIME).is_file() and os.access(TIME, os.X_OK), "standard-time-unavailable")
        ver = self.compiler_step("version", self.work, "--version", quiet=True)
        need(ver.stdout.strip() == VERSION, "compiler-pin")
        record("experiment", base_commit=BASE_COMMIT, base_tree=BASE_TREE,
               platform=sys.platform, architecture="x86_64", python_version=list(sys.version_info[:3]),
               logical_cpus=os.cpu_count(), build_flags=["--release", "--offline"],
               compiler=VERSION.decode(), archive_sha256=ARCHIVE_PIN,
               proof=self.proof_record, source_runtime=False, baseline_generated_source_sha256=A_PIN,
               base_manifest_sha256=BASE_MANIFEST_PIN, base_tracked_files=BASE_FILES,
               event_scope=self.event_scope)
        cli = {arm:self.compile(arm+"-cli", src) for arm,src in originals.items()}
        distinct_pair(self.artifact_hashes(), "cli")
        for arm,binary in cli.items():
            need(len(self.f5.heldout()) == 33 and len(self.f5.MALFORMED) == 24, "frozen-fixture-count")
            for left,right in self.f5.heldout():
                expected = self.f5.gold(left,right)[4]
                self.exact_run(binary, argv_vec(left)+argv_vec(right), (0, wire(expected), b""))
            self.exact_run(binary, ("0002","0001","0002","0001","0002"), (0,wire((1,)),b""))
            self.exact_run(binary, ("0000","0000"), (0,wire(()),b""))
            for tokens in self.f5.MALFORMED:
                self.exact_run(binary, tokens, (126,b"",b"outside declared array-project transport\n"), "run-invalid")
            for name in bank():
                for a,b in variants(name):
                    self.exact_run(binary, argv_vec(a)+argv_vec(b), (0,wire(operations(a,b)[2]),b""))

        own_driver = self.f5.ownership_driver()
        for arm,src in originals.items():
            probe_src = src[:src.index(ENTRY)] + own_driver[len(HEADER):]
            if arm == "A":
                need(probe_src == self.f5.assemble_probe_source(src,own_driver), "baseline-ownership")
            else:
                marker = b'        std.sys.Stdio.write_out("m1 ownership observations passed\\n")?'
                extra = (
                    b"        let bits = std.BitSet.with_capacity(10000u64)\n"
                    b"        if !bits.set(9999u64) || bits.word_len() != 157u64 || !bits.get(9999u64) || bits.get(9998u64) { return 4 }\n"
                    b"        let invalid_low = try { let _ = m1_bit_index(-1i32)?; false } catch { std.NotFound {} => true }\n"
                    b"        let invalid_high = try { let _ = m1_bit_index(10000i32)?; false } catch { std.NotFound {} => true }\n"
                    b"        if !invalid_low || !invalid_high { return 4 }\n"
                )
                need(probe_src.count(marker) == 1, "candidate-ownership-marker")
                probe_src = probe_src.replace(marker, extra+marker, 1)
                exact(probe_src, 17608, "3e516a7fa97b2393dbb2f44d79d305886fb3f70db53d606d5dab7390df8d91da", "candidate-ownership-source")
            probe_binary = self.compile(arm+"-ownership",probe_src)
            self.exact_run(probe_binary,(),(0,b"m1 ownership observations passed\n",b""), "run-ownership")
        kernels = {arm:self.compile(arm+"-kernel",src) for arm,src in timed.items()}
        self.recheck_artifacts("before-repeated-correctness")
        invalid_controls = driver_invalid_args()
        for binary in kernels.values():
            for args in invalid_controls:
                self.exact_run(binary,args,(126,b"",b"outside declared array-project transport\n"),"run-invalid")
        for cell in cells():
            for arm,binary in kernels.items():
                self.exact_run(binary,driver_args(cell,0,64),(0,b"M1CHECK\t64\n",b""))
        self.recheck_artifacts("before-timing")
        record("correctness-complete", cli_valid_per_arm=35, cli_invalid_per_arm=24,
               timing_root_rows_per_arm=16, ownership_ops_per_arm=50,
               benchmark_invalid_per_arm=len(invalid_controls),
               repeated_vector_checks_per_arm=len(cells())*64)

        self.deadline = time.monotonic_ns() + MEASURE_BUDGET_NS
        pilot = {}
        for ci,cell in enumerate(cells()):
            pilot[cell] = {}
            for arm in pair_order(ci,0):
                data = self.measure(kernels[arm],cell,PILOT_WARM,PILOT_N)
                pilot[cell][arm] = data
                record("pilot",mode=cell[0],stratum=cell[1],arm=arm,metrics=data)
        cp = {}
        for ci,name in enumerate(("T","O","M")):
            cp[name] = {}
            for arm in pair_order(ci,0):
                data=self.startup(cli[arm],name)
                cp[name][arm]=data
                record("pilot",mode="startup",stratum=name,arm=arm,metrics=data)
        n,pairs,projected=choose_schedule(pilot,cp)
        need(time.monotonic_ns()+projected <= self.deadline, "pilot-remaining-budget")
        record("schedule",iterations=n,warmup=WARM,root_pairs=pairs,leaf_pairs=6,
               startup_pairs=12,projected_wall_ns=projected,pilot_excluded=True,
               projected_noncontrol_floor_ns=PILOT_TARGET_NS,actual_noncontrol_floor_ns=MIN_NS,
               common_iterations=True,controls_descriptive=True)
        rows=[]
        for ci,cell in enumerate(cells()):
            count=pairs if cell[0]=="root" else 6
            for pair in range(count):
                order=pair_order(ci,pair)
                for ordinal,arm in enumerate(order):
                    data=self.measure(kernels[arm],cell,WARM,n)
                    key=(*cell,pair,arm)
                    rows.append({"key":key,"metrics":data})
                    record("sample",mode=cell[0],stratum=cell[1],pair=pair,ordinal=ordinal,arm=arm,metrics=data)
                    need(not noncontrol(cell) or data["elapsed_ns"] >= MIN_NS, "actual-timer-floor")
        for ci,name in enumerate(("T","O","M")):
            for pair in range(12):
                for ordinal,arm in enumerate(pair_order(ci,pair)):
                    data=self.startup(cli[arm],name)
                    rows.append({"key":("startup",name,pair,arm),"metrics":data})
                    record("sample",mode="startup",stratum=name,pair=pair,ordinal=ordinal,arm=arm,metrics=data)
        expected=2*(8*pairs+8*6+3*12)
        self.recheck_artifacts("after-timing")
        need(time.monotonic_ns() <= self.deadline, "measurement-deadline")
        need(len(exact_keys(pairs)) == expected, "measurement-key-count")
        record("measurement-complete",samples=expected,summary=summary(rows,pairs),
               scope="native authored graph only; timed loop includes opaque input writes and checksum; controls descriptive; no upstream TS execution")


def main(argv):
    # No generic command/path inputs from web or untrusted source.
    if len(argv)!=2:
        raise Gate("runner-args")
    root=Path(argv[1]).resolve(strict=True)
    event_scope=guard_checkout_path(root, Path(__file__))
    deps=load_base(root)
    source_root=Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix="m1-bitset-") as work:
        Runner(root,Path(work),deps,event_scope).run(source_root)


if __name__ == "__main__":
    try:
        main(sys.argv)
    except Gate as e:
        record("incomplete",stage=e.args[0])
        sys.exit(1)
    except Exception as e:
        # Fixed category only; unknown exception messages may contain paths or
        # channel text. No partial data is declared a completed experiment.
        record("incomplete",stage="unexpected-runner-error")
        sys.exit(1)
