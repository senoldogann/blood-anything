"""Strict host checker for an actual authored baseline-driver observation."""
import argparse
import re

FIELDS = ("warm_value", "warm_checksum", "checksum", "counter_checksum",
          "elapsed_ns", "batch_allocs", "batch_heap_bytes", "batch_buffer_copies",
          "call_allocs", "call_heap_bytes", "call_buffer_copies")
EXPECTED = FIELDS[:4]
U64_MAX = (1 << 64)-1
MAX_ELAPSED_NS = 5_000_000_000
CLOCK_ENVELOPE_MARGIN_NS = 10_000_000


def verify(stdout: bytes, stderr: bytes, status: int, measurement_case: dict,
           *, outer_wall_ns: int) -> dict:
    if type(stdout) is not bytes or type(stderr) is not bytes or type(status) is not int:
        raise ValueError("invalid process observation")
    if status != 0 or stderr or len(stdout) > 1024:
        raise ValueError("baseline driver did not complete cleanly")
    match = re.fullmatch(rb"V11_BASELINE(?: (?:0|[1-9][0-9]{0,19})){11}\n", stdout)
    if not match:
        raise ValueError("malformed baseline record")
    values = tuple(map(int, stdout[:-1].split(b" ")[1:]))
    if len(values) != len(FIELDS) or any(v > U64_MAX for v in values):
        raise ValueError("counter/result is outside u64")
    record = dict(zip(FIELDS,values,strict=True))
    for k in EXPECTED:
        want = measurement_case["checksum"] if k == "counter_checksum" else measurement_case[k]
        if type(want) is not int or want != record[k]:
            raise ValueError(f"baseline correctness mismatch: {k}")
    elapsed=record["elapsed_ns"]
    if type(outer_wall_ns) is not int or not 1<=outer_wall_ns<=U64_MAX:
        raise ValueError("missing or invalid observed parent wall envelope")
    if not 1<=elapsed<=MAX_ELAPSED_NS or elapsed>outer_wall_ns+CLOCK_ENVELOPE_MARGIN_NS:
        raise ValueError("native elapsed outside completed child or parent wall envelope")
    return record


def self_test():
    # Parser-only synthetic checks, not observed performance.
    case = {"warm_value":5,"warm_checksum":10,"checksum":100}
    ok = b"V11_BASELINE 5 10 100 100 9 0 0 0 2 3 4\n"
    assert verify(ok,b"",0,case,outer_wall_ns=1_000_000)["call_allocs"]==2
    for data,err,code in [
        (ok,b"warning",0),(ok,b"",127),(ok,b"",True),(ok[:-1],b"",0),(ok+ok,b"",0),
        (ok.replace(b" 100 100",b" 101 100"),b"",0),
        (ok.replace(b" 100 100",b" 100 101"),b"",0),
        (ok.replace(b" 9 ",b" 0 "),b"",0),(ok.replace(b" 9 ",b" -1 "),b"",0),
        (ok.replace(b" 9 ",b" 09 "),b"",0),(ok.replace(b" 9 ",b" 18446744073709551616 "),b"",0),
        (ok+b" "*1024,b"",0),
    ]:
        try: verify(data,err,code,case,outer_wall_ns=1_000_000)
        except ValueError: pass
        else: raise AssertionError("invalid synthetic record accepted")
    print("Synthetic strict record parser: 13/13 expected outcomes; no compiler performance observed")


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--self-test",action="store_true",required=True)
    ap.parse_args()
    self_test()
