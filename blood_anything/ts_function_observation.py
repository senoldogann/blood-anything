"""Observe an exact admitted TypeScript function using a private ESM module.

The frontend and complete proof must run first. This subprocess is not an OS
security sandbox. The fixed, separately authored harness never executes a
projection, appends source text, or imports user-selected dependencies.
"""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

from .evidence import Observation


_RESULT_ENCODER = b'''function encodeResult(value, maxOutputBytes) {
  if (typeof value !== "number" || !Number.isSafeInteger(value) || Object.is(value, -0)
      || value < 0 || value > 2147483647) {
    throw new Error("original function returned a value outside its declared integer type");
  }
  const wire = JSON.stringify({schema:"i32", value}) + "\\n";
  if (Buffer.byteLength(wire, "utf8") > maxOutputBytes) {
    throw new Error("original function result exceeds its checked wire bound");
  }
  return wire;
}
'''

_OBSERVER = _RESULT_ENCODER + b'''import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";

const [metadata, ...argv] = process.argv.slice(2);
const spec = JSON.parse(metadata);
const snapshot = new URL("./fixture.ts", import.meta.url);
const reject = (reason) => { throw new Error(reason); };
const digest = createHash("sha256").update(readFileSync(snapshot)).digest("hex");
if (digest !== spec.source_sha256) reject("source snapshot changed before import");
if (spec.selector === "then") reject("unsupported thenable module export");
if (spec.vector ? argv.length > spec.count : argv.length !== spec.count) {
  reject("wrong integer transport arity");
}
const values = argv.map((token) => {
  if (token.length < 1 || token.length > 4 || /[^0-9]/u.test(token)) {
    reject("invalid integer transport");
  }
  const value = Number(token);
  if (!Number.isSafeInteger(value) || Object.is(value, -0) || value < 0 || value > spec.max_value) {
    reject("integer transport outside domain");
  }
  return value;
});
const module = await import(snapshot.href);
if (Object.keys(module).length !== 1 || !Object.hasOwn(module, spec.selector)
    || typeof module[spec.selector] !== "function") {
  reject("original module export does not match the admitted declaration");
}
const value = spec.vector ? module[spec.selector](values) : module[spec.selector](...values);
process.stdout.write(encodeResult(value, spec.max_output_bytes));
'''
_PACKAGE = b'{"type":"module"}\n'


@dataclass(frozen=True, slots=True)
class TsFunctionSource:
    node: str
    selector: str
    arg_count: int | None
    max_arg_value: int
    max_vector_length: int | None
    max_output_bytes: int
    environment: dict[str, str]


def _matches(path: Path, expected: bytes) -> bool:
    try:
        with path.open("rb") as stream:
            return stream.read(len(expected) + 1) == expected
    except OSError:
        return False


def observe_ts_function(raw: bytes, directory: Path, plan: TsFunctionSource,
                        argv: tuple[str, ...], run) -> Observation | None:
    """Return no observation if exact private source/harness changed.

    Caller owns receipt/failure precedence; the input and domain have already
    been admitted. The fixed wrapper independently checks actual values.
    """
    snapshots = (
        (directory / "fixture.ts", raw),
        (directory / "package.json", _PACKAGE),
        (directory / "observe.mjs", _OBSERVER),
    )
    for path, body in snapshots:
        with path.open("xb") as stream:
            stream.write(body)
    if not all(_matches(path, body) for path, body in snapshots):
        return None
    metadata = json.dumps({
        "selector": plan.selector,
        "vector": plan.max_vector_length is not None,
        "count": plan.max_vector_length if plan.max_vector_length is not None else plan.arg_count,
        "max_value": plan.max_arg_value,
        "max_output_bytes": plan.max_output_bytes,
        "source_sha256": hashlib.sha256(raw).hexdigest(),
    }, separators=(",", ":"), ensure_ascii=True)
    observed = run([plan.node, str(snapshots[-1][0]), metadata, *argv],
                   directory, environment=plan.environment)
    if not all(_matches(path, body) for path, body in snapshots):
        return None
    return observed
