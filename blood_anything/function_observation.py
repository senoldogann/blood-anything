"""Actual CPython return-value observation after complete source admission.

The selected source file is trusted, reviewed and already admitted by the
frontend. This subprocess is not a security sandbox. No reference IR
interpreter, oracle, imports from the candidate, or synthetic result replaces
the original function execution.
"""

import json
import sys


_OBSERVE = r'''
import json
import sys


def matches(value, kind):
    if kind == "i32":
        return type(value) is int and -(2**31) <= value <= 2**31 - 1
    if kind == "bool":
        return type(value) is bool
    if kind == "ascii":
        return (type(value) is str and len(value) <= 128
                and all(32 <= ord(ch) <= 126 for ch in value))
    if type(kind) is dict and list(kind) == ["tuple"]:
        return (type(value) is tuple and len(value) == len(kind["tuple"])
                and all(matches(v, k) for v, k in zip(value, kind["tuple"])))
    if type(kind) is dict and list(kind) == ["vector"]:
        return (type(value) is list and len(value) <= 64
                and all(matches(v, kind["vector"]) for v in value))
    return False


selector, wire_schema, output_limit, *argv = sys.argv[1:]
if any(not 1 <= len(arg) <= 4 or any(not "0" <= c <= "9" for c in arg) for arg in argv):
    raise SystemExit("invalid integer transport")
# The whole admitted module is executed from the exact raw snapshot,
# independently of the observer's namespace. No source text is appended.
namespace = {"__name__": "__blood_fixture__", "__builtins__": {
    "format": format, "int": int, "zip": zip, "max": max,
}}
exec(compile(sys.stdin.buffer.read(), "<admitted Python source>", "exec",
             dont_inherit=True), namespace)
result = namespace[selector](*(int(arg) for arg in argv))
kind = json.loads(wire_schema)
if not matches(result, kind):
    raise SystemExit("original function returned a value outside its declared structural type")
wire = json.dumps({"schema": kind, "value": result}, separators=(",", ":"), ensure_ascii=True)
if len(wire) + 1 > int(output_limit):
    raise SystemExit("original function result exceeds its checked wire bound")
print(wire)
'''


def observer_command(selector: str, schema: object, max_output_bytes: int = 4096) -> list[str]:
    """The selector and structural schema are data; the program is stdin."""
    return [sys.executable, "-I", "-S", "-B", "-c", _OBSERVE, selector,
            json.dumps(schema, separators=(",", ":"), ensure_ascii=True), str(max_output_bytes)]
