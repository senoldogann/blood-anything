"""One fixed, controlled CLI timing session, run INSIDE a common sealed worker.

Only use with the approved exact immutable original and frozen automatically generated native
candidate. Worker preparation/launch must be outside this stopwatch. Output
JSONL observations; all stdout/stderr remain case-local and hashed.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import time

FIXED_CASES = (
    "decimal-2", "edge-decimal-forty-two", "decimal-1587", "decimal-3999",
    "reverse-upper-9", "reverse-upper-499", "reverse-lower-2025", "reverse-mixed-2911",
    "edge-no-args", "edge-ignored-trailing", "edge-multi-argv", "edge-above-classic",
)
SOURCE_SHA = "da906268fffe4ba021989168d87895c9b09b7418f1983e30449bd43ae7e146cf"
GOLD_SHA = "46808e2aae204fb8f6247a24fb0e9ae0fa5cd6e3c82c0bbde26578520b21f3bd"
TARGET_SHA = "808feb06fb85e88b08727f4005795c8afff3a7e99ac7b39e459bf7103406ebc3"
ENV = {"PATH": "", "LC_ALL": "C", "TZ": "UTC"}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def report(row: dict) -> None:
    print(json.dumps(row, sort_keys=True, separators=(",", ":")), flush=True)


def observe(command: list[str], case: dict, cwd: Path) -> dict:
    start = time.perf_counter_ns()
    try:
        result = subprocess.run([*command, *case["argv"]], input=b"", stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, cwd=cwd, env=ENV, check=False, timeout=3)
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"status": "not_run", "error": type(error).__name__, "wall_ns": time.perf_counter_ns() - start}
    elapsed = time.perf_counter_ns() - start
    actual = (result.stdout, result.stderr, result.returncode)
    expected = (case["stdout"].encode(), case["stderr"].encode(), case["exit_code"])
    matched = actual == expected and 0 <= result.returncode and len(result.stdout) <= 4096 and len(result.stderr) <= 4096
    row = {"status": "verified" if matched else "failed", "wall_ns": elapsed,
           "stdout_sha256": hashlib.sha256(result.stdout).hexdigest(),
           "stderr_sha256": hashlib.sha256(result.stderr).hexdigest(), "exit_code": result.returncode}
    if not matched:
        row["mismatch_fields"] = [name for name, actual_value, expected_value in zip(
            ("stdout", "stderr", "exit_code"), actual, expected, strict=True) if actual_value != expected_value]
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", type=Path, required=True)
    parser.add_argument("--original-sha", required=True)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--cwd", type=Path, required=True)
    parser.add_argument("--session", type=int, choices=range(3), required=True)
    arguments = parser.parse_args()
    if (arguments.original, arguments.target, arguments.gold, arguments.cwd) != (
        Path("/input/app_min.py"), Path("/nano-roman"), Path("/input/gold.jsonl"), Path("/tmp")
    ):
        raise SystemExit("timing driver requires exact sealed worker paths")
    if any(not item.is_file() or item.is_symlink() or os.access(item, os.W_OK)
           for item in (arguments.original, arguments.target, arguments.gold)):
        raise SystemExit("timing driver requires read-only regular reviewed files")
    if arguments.original_sha != SOURCE_SHA or digest(arguments.original) != SOURCE_SHA or digest(arguments.target) != TARGET_SHA or digest(arguments.gold) != GOLD_SHA:
        raise SystemExit("pinned artifact hash mismatch; timing refused")
    if not arguments.cwd.is_dir() or any(arguments.cwd.iterdir()):
        raise SystemExit("timing working directory must exist and be empty")
    gold = {row["id"]: row for line in arguments.gold.read_text().splitlines() if (row := json.loads(line))}
    cases = {case_id: gold[case_id] for case_id in FIXED_CASES}
    source = [sys.executable, "-I", "-S", "-B", str(arguments.original)]
    target = [str(arguments.target)]
    seed = 20261231 + arguments.session
    rng = random.Random(seed)
    orders = {name: ["AB"] * 15 + ["BA"] * 15 for name in FIXED_CASES}
    for order in orders.values():
        rng.shuffle(order)
    uname = os.uname()
    report({"schema_version": 1, "kind": "session", "session": arguments.session, "seed": seed,
            "source_sha256": arguments.original_sha, "target_sha256": TARGET_SHA, "gold_sha256": GOLD_SHA,
            "source_version": sys.version, "source_executable_sha256": digest(Path(sys.executable)),
            "sysname": uname.sysname, "kernel_release": uname.release, "machine": uname.machine,
            "cpu_affinity_count": len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None,
            "timer": "perf_counter_ns before process launch through wait+capture",
            "repeats_per_case": 30, "case_count": len(FIXED_CASES)})
    valid = True
    for index, name in enumerate(FIXED_CASES[:5]):
        current = cases[name]
        a, b = observe(source, current, arguments.cwd), observe(target, current, arguments.cwd)
        report({"schema_version": 1, "kind": "pair", "session": arguments.session,
                "pair": index, "case_id": name, "order": "AB", "timed": False,
                "source": a, "target": b})
        valid = valid and a["status"] == b["status"] == "verified"
    for index in range(30):
        names = list(FIXED_CASES)
        rng.shuffle(names)
        for name in names:
            current = cases[name]
            order = orders[name][index]
            if order == "AB":
                a = observe(source, current, arguments.cwd)
                b = observe(target, current, arguments.cwd)
            else:
                b = observe(target, current, arguments.cwd)
                a = observe(source, current, arguments.cwd)
            report({"schema_version": 1, "kind": "pair", "session": arguments.session,
                    "pair": index, "case_id": name, "order": order, "timed": True,
                    "source": a, "target": b})
            valid = valid and a["status"] == b["status"] == "verified"
    unchanged = digest(arguments.original) == arguments.original_sha and digest(arguments.target) == TARGET_SHA and digest(arguments.gold) == GOLD_SHA
    empty = not any(arguments.cwd.iterdir())
    report({"schema_version": 1, "kind": "completion", "session": arguments.session,
            "artifact_hashes_match": unchanged, "working_directory_empty": empty,
            "all_observations_verified": valid})
    return 0 if unchanged and empty and valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
