"""M1 target-native A/C fixed tiny-guard distinct experiment, final timing grid; never execute the upstream TS."""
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
from fractions import Fraction

BASE_COMMIT = "9687baf8b32549b01d846e4607d84d80da7040a9"
BASE_TREE = "66419e85c523ac51458d12ef63f1464679a21824"
BASE_FILES = 301
BASE_BYTES = 4815394
BASE_MANIFEST_PIN = "99260d88f7f8475b763ce863d2445514179df5ad17f5fcb5b4484134fe12760d"
EVENT_REFS = ("refs/heads/experiment/m1-distinct-tiny-guard-timing-20270101-a",
              "refs/heads/experiment/m1-distinct-tiny-guard-timing-20270101-b")
EVENT_REPO = "senoldogann/blood-anything"
EVENT_MAX_BYTES = 2 * 1024 * 1024
F5_PIN = "720031f61d51c378ab439413a111723e5692f89d8275d8e4363f2575cc71e175"
A_PIN = "9467d2764becc52326bec4916558fa463b18da909a7d948232d466efee71a17e"
OLD_HELPER_PIN = "0c19dde7ddcb78aa4965e17f7db89dbc61d7aaa3cd06dd877ab8e60a7582e1ea"
SNIPPET_PIN = "6dec2d0cd5eeac766d0ef229f976e6a97e9acd6cc264e1873cbbfa5771e5d347"
DRIVER_PIN = "3cbaa432afc10dbaaf62b70b6bce4957cb801015d9c4b50ea42cf56c775effd8"
C_PIN = "551d143b7374da61022632e03310cfaf473f7e91a592ec880775ac6f61289adf"
DRIVER_PINS = {
    "A": "1ca564b72238bc52d08124a00a1e0ab116399645ad6764bfb0f799c38e9831ea",
    "C": "c4a7bbe6e4fc659d31d66ac396ccfda380172c607523522a0d6c704a459380e8",
}
ARCHIVE_PIN = "6722f48ec0407017595c0539682077132385607710f1657e3766884a6483365b"
VERSION = b"blood 0.0.28 (#de7e0ab5, store vintage #b6a0044a)"
HEADER = b"namespace migrant\n\n"
ENTRY = b"pub fn main() -> u8 needs {std.sys.Env,std.sys.Stdio} fails {std.sys.IoError} {\n"
TIME = "/usr/bin/time"
U64 = (1 << 64) - 1
MODE = {"root": 0, "distinct": 1, "tiny-distinct": 1, "verify-distinct": 1}
ROOT_PAIRS = 12
LEAF_PAIRS = 8
TINY_PAIRS = 12
STARTUP_PAIRS = 12
MAX_CALLS = 148108000
PILOT_N = 2000
PILOT_WARM = 200
WARM = 1000
MIN_NS = 2_000_000
PILOT_TARGET_NS = 2 * MIN_NS
# Final predeclared main grid; select only from fresh timer floor/budget.
MEASURE_ITERATIONS = (64000, 128000, 160000, 192000)
TINY_ITERATIONS = (256000, 512000)
LARGE_LEAVES = frozenset(("B32","R32","L64","H64","O64","M64","C64"))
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


def distinct_gold(values):
    # Independent first position by dictionary insertion order, not bitmap.
    return tuple(dict.fromkeys(values))


def leaves():
    mixed, mixed_right = bank()["M"]
    return {
        "E": (),
        "S16": (7,0,8,1,9,2,10,3,11,4,12,5,13,6,14,15),
        "S17": (9999,*range(16)),
        "B32": tuple(x for i in range(16) for x in (64*i+63,64*i+64)),
        "R32": tuple(range(9999,9967,-1)),
        "Q64": (9999,)*64,
        "D64": (0,9999)*32,
        "L64": tuple(range(64)),
        "H64": (*tuple(157*i for i in range(63)),9999),
        "O64": tuple(range(32))+tuple(range(16,48)),
        "M64": mixed+mixed_right,
        "C64": tuple(128*i for i in range(64)),
    }


def tiny_vectors():
    # Frozen before timing: original N1/N4/N8 plus adjacent fixed lengths.
    return {"N1":(9999,), "N4":(9999,0,9999,0),
            "N7":(63,64,0,63,9999,64,128),
            "N8":(63,64,0,63,9999,64,128,0),
            "N9":(63,64,0,63,9999,64,128,0,1),
            "N10":(63,64,0,63,9999,64,128,0,1,9999)}


def transition_rows():
    # Untimed adjacent-length direct and split-root observations, with
    # actual concat length n as input to distinct inside f4. Equal values
    # can repeat in the reverse row deliberately; both directions are fixed.
    rows=[]
    for n in (7,8,9,10):
        for pattern,v in (("equal-high",(9999,)*n),
                          ("alternating",tuple((0,9999)[i%2] for i in range(n))),
                          ("unique-high",tuple(range(9999,9999-n,-1))),
                          ("fixed",tiny_vectors()["N"+str(n)])):
            for direction,values in (("forward",v),("reverse",v[::-1])):
                a,b=values[:n//2],values[n//2:]
                leaf=distinct_gold(values)
                root=operations(a,b)[2]
                need(len(a+b)==n and len(a)<=32 and len(b)<=32,"transition-domain")
                rows.append((n,pattern,direction,values,a,b,leaf,root))
    need(len(rows)==32 and len({r[:3] for r in rows})==32,"transition-inventory")
    return tuple(rows)


def holdouts():
    answer={}
    for n in (0,1,2,7,8,15,16,17,31,32,33,63,64):
        for v in (tuple((17*i+63)%10000 for i in range(n)),
                  tuple((0,63,64,127,128,9999)[i%6] for i in range(n)),
                  (9999,)*n,
                  tuple((3001*(i-2 if i%3==2 else i)+137*n)%10000 for i in range(n))):
            answer.setdefault(v,None)
    need(len(answer)==49,"holdout-inventory")
    return tuple(answer)


def cells():
    return tuple(("root",name) for name in bank()) + tuple(
        ("distinct",name) for name in leaves()) + tuple(
        ("tiny-distinct",name) for name in tiny_vectors())


def correctness_cells():
    return cells()+tuple(("verify-distinct",str(i)) for i in range(len(holdouts())))


def cell_vectors(cell):
    mode,name=cell
    if mode=="root":
        (a0,b0),(a1,b1)=variants(name)
        g0,g1=operations(a0,b0)[2],operations(a1,b1)[2]
    else:
        if mode=="distinct":
            a0=leaves()[name]
        elif mode=="tiny-distinct":
            a0=tiny_vectors()[name]
            need(len(a0)<=10,"tiny-domain")
        elif mode=="verify-distinct":
            a0=holdouts()[int(name)]
        else:
            raise Gate("unknown-mode")
        a1,b0,b1=a0[::-1],(),()
        g0,g1=distinct_gold(a0),distinct_gold(a1)
        # Each direct vector is admissible as concatenation of two <=32
        # input vectors. This is a leaf diagnostic, not new source transport.
        need(len(a0[:32])<=32 and len(a0[32:])<=32,"leaf-domain")
    for vector in (a0,b0,a1,b1,g0,g1):
        argv_vec(vector)
    return a0,b0,a1,b1,g0,g1


def score(values):
    return len(values) * 100_000_000 + sum((i + 1) * x for i, x in enumerate(values))


def expected_checksum(cell, n):
    *_, g0, g1 = cell_vectors(cell)
    value = ((n + 1) // 2) * score(g0) + (n // 2) * score(g1)
    need(0 <= value <= U64, "checksum-overflow")
    return value


def driver_args(cell,warm,n):
    need(cell in correctness_cells(),"driver-cell")
    mode,_=cell
    need(type(warm) is int and type(n) is int and (
         (warm,n)==(0,64)
         or (cell in cells() and (warm,n)==(PILOT_WARM,PILOT_N))
         or (mode=="tiny-distinct" and warm==WARM and n in TINY_ITERATIONS)
         or (mode in ("root","distinct") and warm==WARM and n in MEASURE_ITERATIONS)),
         "unapproved-iteration")
    args=(str(MODE[mode]),str(warm),str(n))
    for vector in cell_vectors(cell):
        args+=argv_vec(vector)
    need(len(args)<=329,"driver-argv-cap")
    return args


def driver_invalid_args():
    tail=driver_args(("root","E"),0,64)[3:]
    bad=(("0","0064"),("0000","64"),("+0","64"),("0","+64"),("0","-64"),
         ("0","64000"),("200","64"),("200","02000"),("01000","64000"),
         ("1000","4000"),("1000","8000"),("1000","064000"),("1000","128001"),
         ("1000","12800"),("1000","64001"),("1000","1280000"),("0",""),("0","\uff16\uff14"),
         ("1000","0128000"),("1000","2000"),("1000","256000"),("1000","512000"))
    result=tuple(("0",warm,count)+tail for warm,count in bad)
    # Large tiny loops must also refuse over-ten operand/gold lengths
    # even with the benchmark-only distinct mode.
    large=driver_args(("distinct","S16"),0,64)
    result+=(("1","1000","256000")+large[3:],
             ("1","1000","512000")+large[3:])
    need(len(result)==24 and len(set(result))==24,"driver-invalid-inventory")
    return result


def transition_invalid_args():
    # Keep the original 24 refusals unchanged. Four extra untimed target
    # negatives independently exceed the benchmark-only tiny operand or
    # expected-result limit by one. The generated user CLI is unchanged.
    too_long=tuple(range(11))
    short=tuple(range(10))
    rows=[]
    for n in ("256000","512000"):
        for a,g in ((too_long,short),(short,too_long)):
            rows.append(("1","1000",n)+argv_vec(a)+argv_vec(())+
                        argv_vec(short)+argv_vec(())+argv_vec(g)+argv_vec(short))
    need(len(rows)==4 and len(set(rows)|set(driver_invalid_args()))==28,"transition-invalid-inventory")
    return tuple(rows)


def capacity_invalid_args():
    # Keep every prior malformed transport case. Additional controls for
    # final benchmark-only main capacity; never widen generated user argv.
    tail=driver_args(("root","E"),0,64)[3:]
    pairs=(("0","160000"),("200","160000"),("0","192000"),("200","192000"),
           ("1000","0160000"),("1000","0192000"),("1000","160001"),("1000","192001"))
    rows=tuple(("0",warm,count)+tail for warm,count in pairs)
    need(len(rows)==8 and len(set(rows)|set(driver_invalid_args())|set(transition_invalid_args()))==36,
         "capacity-invalid-inventory")
    return rows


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


def pair_order(cell_number,pair):
    return ("A","C") if (cell_number+pair)%2==0 else ("C","A")


def noncontrol(cell):
    mode,name=cell
    return (mode,name) not in (("root","E"),("distinct","E"))


def pair_count(mode):
    counts={"root":ROOT_PAIRS,"distinct":LEAF_PAIRS,
            "tiny-distinct":TINY_PAIRS,"startup":STARTUP_PAIRS}
    need(mode in counts,"pair-mode")
    return counts[mode]


def choose_schedule(pilot,cli_pilot):
    need(set(pilot)==set(cells()) and set(cli_pilot)=={"T","O","M"},"pilot-coverage")
    for rows in pilot.values():
        need(set(rows)=={"A","C"},"pilot-arm")
        for r in rows.values():
            need(_integer(r["elapsed_ns"],1,5_000_000_000)
                 and _integer(r["parent_wall_ns"],1,7_000_000_000)
                 and r["elapsed_ns"]<=r["parent_wall_ns"]+10_000_000,
                 "pilot-clock")
    for rows in cli_pilot.values():
        need(set(rows)=={"A","C"},"pilot-cli-arm")
        for r in rows.values():
            need(_integer(r["parent_wall_ns"],1,7_000_000_000),"pilot-clock")

    def fit(mode_is_tiny,choices):
        for n in choices:
            if all(row["elapsed_ns"]*n>=PILOT_TARGET_NS*PILOT_N
                   for cell,arms in pilot.items()
                   if noncontrol(cell) and (cell[0]=="tiny-distinct")==mode_is_tiny
                   for row in arms.values()):
                return n
        raise Gate("pilot-no-timer-budget-fit")
    main=fit(False,MEASURE_ITERATIONS)
    tiny=fit(True,TINY_ITERATIONS)
    ns=0
    for cell,arms in pilot.items():
        n=tiny if cell[0]=="tiny-distinct" else main
        ns+=2*sum(r["parent_wall_ns"] for r in arms.values())*(n+WARM)*pair_count(cell[0])
    ns=(ns+PILOT_N+PILOT_WARM-1)//(PILOT_N+PILOT_WARM)
    ns+=2*STARTUP_PAIRS*sum(sum(r["parent_wall_ns"] for r in arms.values())
                           for arms in cli_pilot.values())
    need(ns<=PROJECTED_BUDGET_NS,"pilot-no-timer-budget-fit")
    return {"main_iterations":main,"tiny_iterations":tiny,"projected_wall_ns":ns}


def expected_sample_keys():
    keys=[]
    for i,cell in enumerate(cells()):
        for pair in range(pair_count(cell[0])):
            for ordinal,arm in enumerate(pair_order(i,pair)):
                keys.append((*cell,pair,ordinal,arm))
    for i,name in enumerate(("T","O","M")):
        for pair in range(STARTUP_PAIRS):
            for ordinal,arm in enumerate(pair_order(i,pair)):
                keys.append(("startup",name,pair,ordinal,arm))
    need(len(keys)==600 and len(set(keys))==600,"measurement-key-count")
    hard=(384*(max(MEASURE_ITERATIONS)+WARM)+144*(max(TINY_ITERATIONS)+WARM)
          +2*len(cells())*(PILOT_N+PILOT_WARM)+2*len(correctness_cells())*64)
    need(hard==MAX_CALLS,"measurement-call-bound")
    return tuple(keys)


def sample_iterations(mode,schedule):
    return schedule["tiny_iterations"] if mode=="tiny-distinct" else schedule["main_iterations"]


def _integer(x,minimum=0,maximum=U64):
    return type(x) is int and minimum<=x<=maximum


def validate_sample_metrics(cell,metrics,schedule):
    need(type(metrics) is dict and _integer(metrics.get("parent_wall_ns"),1,7_000_000_000),"sample-wall")
    if cell[0]=="startup":
        need(set(metrics)=={"parent_wall_ns"},"startup-schema")
        return
    fields={"parent_wall_ns","elapsed_ns","checksum","iterations","warmup","heap_allocs",
            "heap_bytes","buffer_copies","single0","single1","rss_bytes","peak_rss_bytes",
            "user_centiseconds","sys_centiseconds","max_rss_kib"}
    need(set(metrics)==fields,"sample-fields")
    n=sample_iterations(cell[0],schedule)
    elapsed=metrics["elapsed_ns"];wall=metrics["parent_wall_ns"]
    need(_integer(metrics["iterations"]) and metrics["iterations"]==n
         and _integer(metrics["warmup"]) and metrics["warmup"]==WARM
         and _integer(metrics["checksum"]) and metrics["checksum"]==expected_checksum(cell,n),
         "sample-identity")
    need(_integer(elapsed,1,5_000_000_000)
         and elapsed<=wall+10_000_000,"sample-time")
    need(not noncontrol(cell) or elapsed>=MIN_NS,"actual-timer-floor")
    for field in ("heap_allocs","buffer_copies"):
        need(_integer(metrics[field],0,10**12),"sample-operations")
    need(_integer(metrics["heap_bytes"],0,1<<55),"sample-bytes")
    for field in ("single0","single1"):
        v=metrics[field]
        need(type(v) is list and len(v)==3 and _integer(v[0],0,10**12)
             and _integer(v[1],0,1<<55) and _integer(v[2],0,10**12),"sample-single")
    for field in ("rss_bytes","peak_rss_bytes"):
        need(metrics[field] is None or _integer(metrics[field],1),"sample-rss")
    u,s=metrics["user_centiseconds"],metrics["sys_centiseconds"]
    need(_integer(u,0,1000) and _integer(s,0,1000) and u+s<=1000
         and (u+s)*10_000_000<=wall+100_000_000
         and _integer(metrics["max_rss_kib"],1,10**10-1),"sample-host-resource")


def transpose_metrics(rows,schedule):
    need(type(schedule) is dict and set(schedule)=={"main_iterations","tiny_iterations","projected_wall_ns"}
         and schedule["main_iterations"] in MEASURE_ITERATIONS
         and schedule["tiny_iterations"] in TINY_ITERATIONS
         and _integer(schedule["projected_wall_ns"],1,PROJECTED_BUDGET_NS),"schedule-identity")
    keys=expected_sample_keys()
    need(len(rows)==len(keys),"complete-measurement-set")
    out={}
    for row,key in zip(rows,keys):
        need(type(row) is dict and set(row)=={"key","metrics"} and row["key"]==key,
             "measurement-order-or-key")
        mode,name,pair,ordinal,arm=key
        validate_sample_metrics((mode,name),row["metrics"],schedule)
        out.setdefault((mode,name),{}).setdefault(pair,{})[arm]=row["metrics"]
    return out


def p95(values):
    return sorted(values)[math.ceil(.95*len(values))-1]


def summary(rows,schedule):
    grouped=transpose_metrics(rows,schedule)
    answer=[]
    for (mode,name),pairs in sorted(grouped.items()):
        need(all(set(arms)=={"A","C"} for arms in pairs.values()),"unpaired-row")
        field="parent_wall_ns" if mode=="startup" else "elapsed_ns"
        a=[arms["A"][field] for arms in pairs.values()]
        c=[arms["C"][field] for arms in pairs.values()]
        report={"mode":mode,"stratum":name,"pairs":len(a),
                "A_p50_ns":statistics.median(a),"C_p50_ns":statistics.median(c),
                "A_p95_ns":p95(a),"C_p95_ns":p95(c),"p95_is_sample_max":True,
                "A_range_ns":[min(a),max(a)],"C_range_ns":[min(c),max(c)]}
        if mode=="startup" or noncontrol((mode,name)):
            report["paired_median_A_over_C"]=statistics.median(x/y for x,y in zip(a,c))
        if mode!="startup":
            report["control"]=not noncontrol((mode,name))
            report["iterations"]=sample_iterations(mode,schedule)
            for arm in ("A","C"):
                arm_rows=[v[arm] for v in pairs.values()]
                report[arm+"_resource_medians"]={
                    f:statistics.median(r[f] for r in arm_rows)
                    for f in ("heap_allocs","heap_bytes","buffer_copies","max_rss_kib",
                              "user_centiseconds","sys_centiseconds")}
                report[arm+"_per_call_medians"]={
                    f:statistics.median(r[f]/r["iterations"] for r in arm_rows)
                    for f in ("heap_allocs","heap_bytes","buffer_copies")}
                report[arm+"_single_call_medians"]={
                    slot:[statistics.median(r[slot][i] for r in arm_rows) for i in range(3)]
                    for slot in ("single0","single1")}
                report[arm+"_elapsed_per_call_ns_p50"]=statistics.median(
                    r["elapsed_ns"]/r["iterations"] for r in arm_rows)
        answer.append(report)
    need(len(answer)==29,"summary-groups")
    return answer


def candidate_gate(rows,schedule):
    # Eligibility to request independent replication only; never adoption.
    grouped=transpose_metrics(rows,schedule)
    resource_increases=[]
    for (mode,name),pairs in sorted(grouped.items()):
        if mode=="startup":
            continue
        for pair,arms in sorted(pairs.items()):
            a,c=arms["A"],arms["C"]
            if any(c[f]>a[f] for f in ("heap_allocs","heap_bytes","buffer_copies")) or any(
                    c[f][i]>a[f][i] for f in ("single0","single1") for i in range(3)):
                resource_increases.append([mode,name,pair])
    regressions=[];wins=[]
    for (mode,name),pairs in sorted(grouped.items()):
        if mode!="startup" and not noncontrol((mode,name)):
            continue
        field="parent_wall_ns" if mode=="startup" else "elapsed_ns"
        # Exact rational threshold comparison; summary floats are descriptive.
        ratio=statistics.median(Fraction(arms["A"][field],arms["C"][field])
                                for arms in pairs.values())
        minimum=Fraction(9,10) if mode=="startup" else Fraction(19,20)
        if ratio<minimum:
            regressions.append([mode,name])
        if mode=="distinct" and name in LARGE_LEAVES and ratio>=Fraction(23,20):
            wins.append(name)
    eligible=not resource_increases and not regressions and len(wins)>=2
    return {"eligible_for_replication":eligible,"replication_required":True,
            "production_accepted":False,"large_leaf_wins":wins,
            "regressions":regressions,"resource_increase_pairs":resource_increases,
            "minimum_primary_paired_ratio":.95,"minimum_startup_paired_ratio":.90,"large_leaf_win_ratio":1.15,"required_large_wins":2}


def source_variants(original,snippet,driver):
    exact(original,4541,A_PIN,"generated-A")
    exact(snippet,767,SNIPPET_PIN,"candidate-snippet")
    exact(driver,7318,DRIVER_PIN,"benchmark-driver")
    markers=(b"priv fn m1_distinct(",b"priv fn m1_filter_present(",ENTRY)
    need(all(original.count(k)==1 for k in markers),"generated-markers")
    left=original.index(markers[0]);right=original.index(markers[1])
    need((left,right)==(1668,1941),"generated-spans")
    exact(original[left:right],273,OLD_HELPER_PIN,"generated-helper-block")
    c=original[:left]+snippet+original[right:]
    exact(c,5035,C_PIN,"generated-C")
    need(driver.startswith(HEADER) and driver.count(b"pub fn main()")==1,"driver-entry")
    result={"A":original,"C":c};timed_sources={}
    for arm,source in result.items():
        need(source.startswith(HEADER) and source.count(ENTRY)==1,"source-entry")
        timed=source[:source.index(ENTRY)]+driver[len(HEADER):]
        exact(timed,10957 if arm=="A" else 11451,DRIVER_PINS[arm],"timed-source")
        need(timed.count(HEADER)==timed.count(b"pub fn main()")==1,"timed-entry")
        timed_sources[arm]=timed
    return result,timed_sources


def _blood_vec(values):
    argv_vec(values)
    return "["+", ".join(f"{v}i32" for v in values)+"]"


# These are untimed direct ownership observations. The same canonical
# helper and literal cases are compiled in both arms. F5's original
# ownership checks remain byte-for-byte, before the appended observations.
TRANSITION_HELPER = b"""priv fn m1_c2_transition(mut values: Vec<i32>, mut left: Vec<i32>, mut right: Vec<i32>,
                           leaf_gold: Vec<i32>, root_gold: Vec<i32>) -> u8 fails { std.NotFound } {
    let v_before = values.clone()
    let l_before = left.clone()
    let r_before = right.clone()
    let leaf = f3(values)?
    let root = f4(left, right)?
    if leaf != leaf_gold || root != root_gold { return 5 }
    if values != v_before || left != l_before || right != r_before { return 5 }
    m1_probe_mark(mut leaf, 3130i32)?
    if root != root_gold { return 5 }
    m1_probe_mark(mut root, 3131i32)?
    if values != v_before || left != l_before || right != r_before { return 5 }
    m1_probe_mark(mut values, 2700i32)?
    m1_probe_mark(mut left, 2701i32)?
    m1_probe_mark(mut right, 2702i32)?
    if !m1_probe_marked(leaf, leaf_gold, 3130i32) { return 5 }
    if !m1_probe_marked(root, root_gold, 3131i32) { return 5 }
    0
}

"""
PRIVATE_TINY_PROBE = b"""        {
            let private_tiny: Vec<i32> = [-1i32, 10000i32, -1i32]
            let tiny_before = private_tiny.clone()
            let tiny_gold: Vec<i32> = [-1i32, 10000i32]
            let tiny_result = m1_distinct(private_tiny)?
            if tiny_result != tiny_gold || private_tiny != tiny_before { return 4 }
            m1_probe_mark(mut tiny_result, 3132i32)?
            if private_tiny != tiny_before { return 4 }
            m1_probe_mark(mut private_tiny, 2703i32)?
            if !m1_probe_marked(tiny_result, tiny_gold, 3132i32) { return 4 }
        }
"""
C_BITMAP_REFUSALS = b"""        {
            let low: Vec<i32> = [0i32, 1i32, 2i32, 3i32, 4i32, 5i32, 6i32, 7i32, -1i32]
            let high: Vec<i32> = [0i32, 1i32, 2i32, 3i32, 4i32, 5i32, 6i32, 7i32, 10000i32]
            let low_before = low.clone()
            let high_before = high.clone()
            let invalid_low = try { let _ = m1_distinct(low)?; false } catch { std.NotFound {} => true }
            let invalid_high = try { let _ = m1_distinct(high)?; false } catch { std.NotFound {} => true }
            if !invalid_low || !invalid_high || low != low_before || high != high_before { return 4 }
        }
"""


def _assemble_ownership_source(arm,source,own_driver):
    need(arm in ("A","C") and source.count(ENTRY)==1 and own_driver.startswith(HEADER),"ownership-entry")
    probe=source[:source.index(ENTRY)]+own_driver[len(HEADER):]
    entry=b"pub fn main() -> u8 needs { std.sys.Stdio } fails { std.sys.IoError } {\n"
    marker=b'        std.sys.Stdio.write_out("m1 ownership observations passed\\n")?'
    need(probe.count(entry)==probe.count(marker)==1,"ownership-markers")
    probe=probe.replace(entry,TRANSITION_HELPER+entry,1)
    extra=b""
    for _,_,_,v,a,b,leaf,root in transition_rows():
        extra+=(
            "        {\n"
            f"            let values: Vec<i32> = {_blood_vec(v)}\n"
            f"            let left: Vec<i32> = {_blood_vec(a)}\n"
            f"            let right: Vec<i32> = {_blood_vec(b)}\n"
            f"            let result = m1_c2_transition(mut values, mut left, mut right, {_blood_vec(leaf)}, {_blood_vec(root)})?\n"
            "            if result != 0u8 { return result }\n"
            "        }\n").encode("ascii")
    # These private out-of-domain signed probes do not broaden CLI inputs.
    extra+=PRIVATE_TINY_PROBE
    if arm=="C":
        extra+=C_BITMAP_REFUSALS
    return probe.replace(marker,extra+marker,1)


def ownership_source(arm,source,own_driver):
    need(arm in ("A","C"),"ownership-arm")
    exact(source,4541 if arm=="A" else 5035,A_PIN if arm=="A" else C_PIN,"ownership-input")
    exact(own_driver,12646,"3537055afc8a51f5845c38674fe48f2b52316fb8393b03fa830ae2225d9a0776","base-ownership-driver")
    probe=_assemble_ownership_source(arm,source,own_driver)
    size,pin={"A":(32254,"59a9b057ebf733fdd3c09484bb3a1883c3d80453387b013ae1a0ca7c6244b7d4"),"C":(33346,"d80047c0a82685edd213dccb6171bf299d1792ee94a7cc21f45d0f9d46f82923")}[arm]
    return exact(probe,size,pin,"ownership-source")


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
    # One local fixed 157-word bitmap, 314 logical i32 payload cells;
    # conservatively charge 512 total including scalar/scratch margin.
    # No claim about compiler frame/physical stack/allocator/RSS or measured
    # instruction count. One distinct helper per exact root.
    bitmaps=count["distinct"]
    aggregate=c.max_materialized_cells+bitmaps*512
    abstract_work=c.max_work+bitmaps*4096
    need(bitmaps==1 and aggregate==2593<=4096 and abstract_work==21208<=200000,"candidate-proof")
    return {"reference_materialized":c.max_materialized_cells,
            "candidate_materialized":aggregate,"candidate_abstract_work":abstract_work,
            "local_bitmaps_per_root":bitmaps,"bitmap_u64_words":157,
            "linear_cutoff":8,"linear_max_comparisons":28}


def guard_event(env):
    sha = env.get("GITHUB_SHA", "")
    ref = env.get("GITHUB_REF", "")
    run_id = env.get("GITHUB_RUN_ID", "")
    event_path = env.get("GITHUB_EVENT_PATH", "")
    need(env.get("GITHUB_ACTIONS") == "true"
         and env.get("GITHUB_REPOSITORY") == EVENT_REPO
         and env.get("GITHUB_EVENT_NAME") == "push"
         and type(ref) is str and ref in EVENT_REFS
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
         and event.get("after") == sha and event.get("ref") == ref
         and type(event.get("repository")) is dict
         and event["repository"].get("full_name") == EVENT_REPO,
         "experiment-event-payload")
    return {"event": "push", "repository": EVENT_REPO, "ref": ref,
            "created": True, "deleted": False, "before": "0" * 40, "after": sha,
            "run_id": run_id, "run_attempt": 1}


def guard_checkout_path(root, experiment_file):
    event_scope = guard_event(os.environ)
    ws = Path(os.environ["GITHUB_WORKSPACE"]).resolve(strict=True)
    expected = ws / "base"
    need(root == expected and not expected.is_symlink() and expected.is_dir(), "experiment-base-path")
    need(experiment_file.resolve(strict=True).parent ==
         ws / "experiment/experiments/m1-distinct-tiny-guard-timing", "experiment-script-path")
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
    a, b = identities["A-" + suffix], identities["C-" + suffix]
    need(a[0] != b[0], "identical-arm-binaries")


def validate_artifacts(expected, actual):
    labels = {arm+"-"+suffix for arm in ("A","C") for suffix in ("cli","ownership","kernel")}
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
            for _,_,_,_,a,b,_,root in transition_rows():
                self.exact_run(binary, argv_vec(a)+argv_vec(b), (0,wire(root),b""))

        own_driver = self.f5.ownership_driver()
        for arm,src in originals.items():
            if arm=="A":
                baseline=src[:src.index(ENTRY)]+own_driver[len(HEADER):]
                need(baseline==self.f5.assemble_probe_source(src,own_driver),"baseline-ownership")
                exact(baseline,16285,"6a7bba478dc9df7554f80834b073fa2af36dc62878fe9f4d7ab19cc8c821be44","baseline-ownership-source")
            probe_src=ownership_source(arm,src,own_driver)
            probe_binary=self.compile(arm+"-ownership",probe_src)
            self.exact_run(probe_binary,(),(0,b"m1 ownership observations passed\n",b""),"run-ownership")
        kernels={arm:self.compile(arm+"-kernel",src) for arm,src in timed.items()}
        self.recheck_artifacts("before-repeated-correctness")
        invalid_controls=driver_invalid_args()+transition_invalid_args()+capacity_invalid_args()
        for binary in kernels.values():
            for args in invalid_controls:
                self.exact_run(binary,args,(126,b"",b"outside declared array-project transport\n"),"run-invalid")
        for cell in correctness_cells():
            for arm,binary in kernels.items():
                self.exact_run(binary,driver_args(cell,0,64),(0,b"M1CHECK\t64\n",b""))
        self.recheck_artifacts("before-timing")
        record("correctness-complete",cli_valid_per_arm=35,cli_invalid_per_arm=24,
               timing_root_rows_per_arm=16,ownership_ops_per_arm=50,
               transition_root_rows_per_arm=len(transition_rows()),
               transition_ownership_ops_per_arm=2*len(transition_rows()),
               private_tiny_signed_operations_per_arm=1,
               candidate_direct_invalid_values=2,benchmark_invalid_per_arm=len(invalid_controls),
               benchmark_original_invalid_per_arm=24,benchmark_transition_invalid_per_arm=4,
               benchmark_capacity_invalid_per_arm=8,
               kernel_correctness_cells=len(correctness_cells()),
               repeated_vector_checks_per_arm=len(correctness_cells())*64)

        self.deadline=time.monotonic_ns()+MEASURE_BUDGET_NS
        pilot={}
        for ci,cell in enumerate(cells()):
            pilot[cell]={}
            for arm in pair_order(ci,0):
                data=self.measure(kernels[arm],cell,PILOT_WARM,PILOT_N)
                pilot[cell][arm]=data
                record("pilot",mode=cell[0],stratum=cell[1],arm=arm,metrics=data)
        cp={}
        for ci,name in enumerate(("T","O","M")):
            cp[name]={}
            for arm in pair_order(ci,0):
                data=self.startup(cli[arm],name)
                cp[name][arm]=data
                record("pilot",mode="startup",stratum=name,arm=arm,metrics=data)
        schedule=choose_schedule(pilot,cp)
        need(time.monotonic_ns()+schedule["projected_wall_ns"]<=self.deadline,"pilot-remaining-budget")
        record("schedule",**schedule,warmup=WARM,root_pairs=ROOT_PAIRS,
               leaf_pairs=LEAF_PAIRS,tiny_pairs=TINY_PAIRS,startup_pairs=STARTUP_PAIRS,
               projected_noncontrol_floor_ns=PILOT_TARGET_NS,actual_noncontrol_floor_ns=MIN_NS,
               pilot_excluded=True,controls_descriptive=True,maximum_repeated_calls=MAX_CALLS)
        rows=[]
        for key in expected_sample_keys():
            mode,name,pair,ordinal,arm=key
            if mode=="startup":
                data=self.startup(cli[arm],name)
            else:
                n=sample_iterations(mode,schedule)
                data=self.measure(kernels[arm],(mode,name),WARM,n)
            rows.append({"key":key,"metrics":data})
            record("sample",mode=mode,stratum=name,pair=pair,ordinal=ordinal,arm=arm,metrics=data)
            validate_sample_metrics((mode,name),data,schedule)
        self.recheck_artifacts("after-timing")
        need(time.monotonic_ns()<=self.deadline,"measurement-deadline")
        checked_summary=summary(rows,schedule)
        gate=candidate_gate(rows,schedule)
        record("measurement-complete",samples=len(rows),summary=checked_summary,
               candidate_gate=gate,
               scope="native authored graph only; timed cutoff evidence direct leaf only; timed loop includes opaque input writes and checksum; empty controls descriptive; no upstream TS execution")


def main(argv):
    # No generic command/path inputs from web or untrusted source.
    if len(argv)!=2:
        raise Gate("runner-args")
    root=Path(argv[1]).resolve(strict=True)
    event_scope=guard_checkout_path(root, Path(__file__))
    deps=load_base(root)
    source_root=Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix="m1-distinct-tiny-guard-timing-") as work:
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
