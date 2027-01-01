/** Parse-only observations of exact licensed upstream barrel bytes. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { performance } from "node:perf_hooks";
import { fileURLToPath } from "node:url";

const SIDECAR = fileURLToPath(new URL("../blood_anything/typescript_package_surface_frontend.mjs", import.meta.url));
const SNAPSHOT = new URL("../benchmarks/es-toolkit-package-surface/snapshot/", import.meta.url);
const BARRELS = [
  ["src/array/index.ts", 2470, "c0db03aabd41b185c86eae24826fe7fcf6e3029cc199e05504565848cdc584fd", 60],
  ["src/compat/index.ts", 994, "3378821525baad1952733aa906e246897bb7bd6ad55b4a8310534cf9580034e7", null],
  ["src/error/index.ts", 96, "e2e6124d322e5a4581681f75cda2cae1989d786f0bbdfb2f38f647bca25d1051", 2],
  ["src/function/index.ts", 883, "5dee4cdddfb6ab4639da7924f7ebb1a28721d0d204bd15dc9e06679593197598", 21],
  ["src/index.ts", 3539, "fbdaaff5f31196eadcc88c9e14571ed5f248d4c813af565abd8b92609b52cb53", 9],
  ["src/math/index.ts", 496, "2e17bd2c97658bfb53361228af0f77ae49fafdb438584b481c7b3eac472195ad", 13],
  ["src/object/index.ts", 724, "9c010c27558d5d93392dd86ff94ca73d9fe29e04f2bef800b7e61c30dfec7b04", 17],
  ["src/predicate/index.ts", 1307, "896d1cb050ac4ec9c4f4887bf48528cc04ce550b3299ae290f9724abcb8f9e38", 30],
  ["src/promise/index.ts", 204, "4c4ef04929f16caca67ce060362062033af3699cef9549fe0d2689e1ff034175", 5],
  ["src/string/index.ts", 904, "77d537cf5194edca7e6ea23b4e5c156dfcf0be98a027e9adea6f59d394bab71c", 21],
  ["src/util/index.ts", 188, "c74cc6eb2ef55b72bdae6d8f20a2dafcec0a4e712c4ae9c135cd7d38bf8d9a34", 4],
];
const ROOT_TARGETS = ["array", "error", "function", "math", "object", "predicate", "promise", "string", "util"];
const ARRAY_NAMES = "at chunk compact countBy difference differenceBy differenceWith drop dropRight dropRightWhile dropWhile fill flatMap flatMapDeep flatten flattenDeep forEachRight groupBy head initial intersection intersectionBy intersectionWith isSubset isSubsetWith keyBy last maxBy minBy orderBy partition pull pullAt remove sample sampleSize shuffle sortBy tail take takeRight takeRightWhile takeWhile toFilled union unionBy unionWith uniq uniqBy uniqWith unzip unzipWith windowed without xor xorBy xorWith zip zipObject zipWith".split(" ");
const LIMIT = 65536;
const UTF8 = new TextDecoder("utf-8", { fatal: true });
const TYPES = ["DebouncedFunction", "MemoizeCache", "ThrottledFunction"];

function hash(raw) {
  return createHash("sha256").update(raw).digest("hex");
}

function slice(raw, span) {
  assert.ok(Array.isArray(span) && span.length === 2);
  assert.ok(span.every(Number.isSafeInteger));
  assert.ok(0 <= span[0] && span[0] < span[1] && span[1] <= raw.length);
  return UTF8.decode(raw.subarray(...span));
}

function keys(value, expected) {
  assert.deepEqual(Object.keys(value).sort(), expected.split(" ").sort());
}

function checkFrame(raw, data, path, count) {
  assert.equal(data.schema_version, 1, path);
  assert.equal(data.profile, "typescript/package-surface/v1", path);
  assert.equal(data.parser_version, "6.0.3", path);
  assert.equal(data.source_bytes, raw.length, path);
  assert.equal(data.source_sha256, hash(raw), path);
  const identity = "schema_version profile parser_version source_bytes source_sha256 status";
  if (count === null) {
    keys(data, identity + " reason");
    assert.equal(data.status, "unsupported", path);
    assert.equal(data.reason, "unsupported or ambiguous reexport name", path);
    return;
  }
  keys(data, identity + " statements");
  assert.equal(data.status, "admitted", path);
  assert.ok(Array.isArray(data.statements), path);
  assert.equal(data.statements.length, count, path);
}

function checkAdmitted(raw, path, rows) {
  let previous = 0;
  let values = 0;
  const types = [];
  const aliases = [];
  for (const [i, row] of rows.entries()) {
    assert.ok(row.span[0] >= previous, path);
    const statement = slice(raw, row.span);
    previous = row.span[1];
    assert.ok(statement.startsWith("export ") && statement.endsWith(";"), path);
    keys(row.module, "tag span text");
    assert.equal(row.module.tag, "module-path", path);
    assert.equal(slice(raw, row.module.span), "'" + row.module.text + "'", path);
    assert.ok(row.span[0] <= row.module.span[0] && row.module.span[1] <= row.span[1], path);
    if (path === "src/index.ts") {
      keys(row, "tag span module");
      assert.equal(row.tag, "star-reexport", path);
      assert.equal(row.module.text, "./" + ROOT_TARGETS[i] + "/index.ts");
      assert.equal(statement, "export * from '" + row.module.text + "';");
      continue;
    }
    keys(row, "tag span module type_only bindings");
    assert.equal(row.tag, "named-reexport", path);
    assert.equal(row.type_only, false, path);
    assert.ok(Array.isArray(row.bindings) && row.bindings.length >= 1, path);
    for (const binding of row.bindings) {
      keys(binding, "tag span source public type_only");
      assert.equal(binding.tag, "export-binding", path);
      assert.equal(typeof binding.type_only, "boolean", path);
      assert.ok(row.span[0] <= binding.span[0] && binding.span[1] <= row.span[1], path);
      for (const node of [binding.source, binding.public]) {
        keys(node, "tag span text");
        assert.equal(node.tag, "name", path);
        assert.equal(slice(raw, node.span), node.text, path);
        assert.ok(binding.span[0] <= node.span[0] && node.span[1] <= binding.span[1], path);
      }
      const expected = (binding.type_only ? "type " : "") + binding.source.text +
        (binding.source.text === binding.public.text ? "" : " as " + binding.public.text);
      assert.equal(slice(raw, binding.span), expected, path);
      if (binding.type_only) types.push(binding.public.text);
      else values++;
      if (binding.source.text !== binding.public.text) aliases.push([binding.source.text, binding.public.text]);
    }
    if (path === "src/array/index.ts") {
      const name = ARRAY_NAMES[i];
      assert.equal(row.module.text, "./" + name + ".ts");
      assert.equal(row.bindings.length, 1);
      const binding = row.bindings[0];
      assert.equal(binding.source.text, name);
      assert.equal(binding.public.text, name);
      assert.equal(binding.type_only, false);
      assert.deepEqual(binding.source.span, binding.public.span);
      assert.equal(statement, "export { " + name + " } from './" + name + ".ts';");
    }
  }
  return { values, types, aliases };
}

test("exact upstream package barrels have bounded syntax-only observations", () => {
  const started = performance.now();
  let values = 0;
  const types = [];
  const aliases = [];
  assert.equal(BARRELS.length, 11);
  assert.equal(ARRAY_NAMES.length, 60);
  assert.equal(new Set(ARRAY_NAMES).size, 60);
  for (const [path, size, sha, count] of BARRELS) {
    const raw = readFileSync(new URL(path, SNAPSHOT));
    assert.equal(raw.length, size, path);
    assert.equal(hash(raw), sha, path);
    const remaining = Math.floor(90000 - (performance.now() - started));
    assert.ok(remaining > 0, "barrel observation deadline");
    const env = { PATH: "", LC_ALL: "C" };
    if (process.platform === "win32") env.SystemRoot = process.env.SystemRoot;
    const run = spawnSync(process.execPath, [SIDECAR], {
      input: raw, env, timeout: Math.min(15000, remaining), maxBuffer: LIMIT + 1,
    });
    assert.equal(run.error, undefined, path);
    assert.equal(run.signal, null, path);
    assert.equal(run.status, 0, path);
    assert.equal(run.stderr.length, 0, path);
    assert.ok(run.stdout.length <= LIMIT, path);
    const frame = UTF8.decode(run.stdout);
    assert.ok(frame.startsWith("{") && frame.endsWith("}\n") && frame.split("\n").length === 2
              && !frame.includes("\r"), path);
    const data = JSON.parse(frame);
    checkFrame(raw, data, path, count);
    if (count === null) continue;
    const observed = checkAdmitted(raw, path, data.statements);
    values += observed.values;
    types.push(...observed.types);
    aliases.push(...observed.aliases);
  }
  assert.equal(values, 175);
  assert.deepEqual(types.sort(), TYPES);
  assert.deepEqual(aliases, [["invariant", "assert"]]);
});
