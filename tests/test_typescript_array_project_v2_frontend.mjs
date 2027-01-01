/** Syntax-only M1.1 tests. Inputs are parsed, never imported or executed. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { copyFileSync, mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const V1 = fileURLToPath(new URL("../blood_anything/typescript_array_project_frontend.mjs", import.meta.url));
const V2 = fileURLToPath(new URL("../blood_anything/typescript_array_project_v2_frontend.mjs", import.meta.url));
const LIMIT = 65536;
const REST = "import { prune } from './filter.ts';\nexport function remove<Q>(rows: readonly Q[], ...omitted: Q[]): Q[] { return prune(rows, omitted); }\n";
const BOOL = "import { omit } from '../array/difference.ts';\nexport function complete<T>(haystack: readonly T[], needles: readonly T[]): boolean { return omit(needles, haystack).length === 0; }\n";
const VECTOR = "export function fresh<Q>(xs: readonly Q[]): Q[] { return Array.from(new Set(xs)); }\n";

function observe(source, version = 2, script = version === 1 ? V1 : V2) {
  const raw = Buffer.isBuffer(source) ? source : Buffer.from(source, "utf8");
  const env = { PATH: "", LC_ALL: "C" };
  if (process.platform === "win32") env.SystemRoot = process.env.SystemRoot;
  const result = spawnSync(process.execPath, [script], { input: raw, env, timeout: 15000, maxBuffer: LIMIT + 1 });
  assert.equal(result.error, undefined);
  assert.equal(result.signal, null);
  assert.equal(result.status, 0, result.stderr.toString());
  assert.equal(result.stderr.length, 0);
  assert.ok(result.stdout.length <= LIMIT);
  const bytes = result.stdout.toString("utf8");
  assert.ok(bytes.startsWith("{") && bytes.endsWith("}\n") && bytes.split("\n").length === 2 && !bytes.includes("\r"));
  const data = JSON.parse(bytes);
  assert.equal(data.schema_version, version);
  assert.equal(data.profile, "typescript/bounded-array-project/v" + version);
  if (data.status !== "not_run") {
    assert.equal(data.parser_version, "6.0.3");
    assert.equal(data.source_bytes, raw.length);
    assert.equal(data.source_sha256, createHash("sha256").update(raw).digest("hex"));
  }
  return { data, bytes };
}

function admitted(source, version = 2) {
  const { data } = observe(source, version);
  assert.equal(data.status, "admitted", data.reason);
  assert.deepEqual(Object.keys(data).sort(),
    ["functions", "imports", "parser_version", "profile", "schema_version", "source_bytes", "source_sha256", "status"]);
  return data;
}

function refused(source, reason, version = 2) {
  const { data } = observe(source, version);
  assert.equal(data.status, "unsupported", source + "\n" + JSON.stringify(data));
  assert.deepEqual(Object.keys(data).sort(),
    ["parser_version", "profile", "reason", "schema_version", "source_bytes", "source_sha256", "status"]);
  assert.ok(typeof data.reason === "string" && 1 <= data.reason.length && data.reason.length <= 200);
  assert.ok([...data.reason].every(c => 32 <= c.charCodeAt(0) && c.charCodeAt(0) <= 126));
  if (reason !== undefined) assert.equal(data.reason, reason);
}

function spanText(raw, node) {
  assert.ok(Number.isInteger(node.span[0]) && Number.isInteger(node.span[1]));
  assert.ok(0 <= node.span[0] && node.span[0] < node.span[1] && node.span[1] <= raw.length);
  return raw.slice(...node.span);
}

test("V2 records a final packed rest parameter and its exact source span", () => {
  const d = admitted(REST);
  const [f] = d.functions;
  assert.equal(f.name.text, "remove");
  assert.equal(f.type_parameter.text, "Q");
  assert.deepEqual(f.params.map(p => [p.rest, p.type.kind, spanText(REST, p)]),
    [[false, "readonly-array", "rows: readonly Q[]"], [true, "array", "...omitted: Q[]"]]);
  assert.equal(spanText(REST, f.params[1].name), "omitted");
  assert.equal(spanText(REST, f.params[1].type), "Q[]");
  assert.equal(f.params[1].type.element.text, "Q");
  assert.equal(f.result.kind, "array");
  assert.deepEqual(f.body[0].value.args.map(a => a.text), ["rows", "omitted"]);
  const concrete = admitted(REST.replace("remove<Q>", "remove").replaceAll("Q[]", "number[]")).functions[0];
  assert.equal(concrete.type_parameter, null);
  assert.equal(concrete.params[1].type.element.kind, "number");
  assert.equal(concrete.params[1].rest, true);
});

test("V2 records a strict boolean length comparison with exact nested spans", () => {
  const d = admitted(BOOL);
  const f = d.functions[0], e = f.body[0].value;
  assert.deepEqual(Object.keys(f.result).sort(), ["kind", "span", "tag"]);
  assert.equal(f.result.kind, "boolean");
  assert.equal(spanText(BOOL, f.result), "boolean");
  assert.deepEqual(f.params.map(p => p.rest), [false, false]);
  assert.equal(e.tag, "length-equal-zero");
  assert.deepEqual(Object.keys(e).sort(), ["member", "operator", "receiver", "span", "tag", "zero"]);
  assert.equal(spanText(BOOL, e), "omit(needles, haystack).length === 0");
  assert.equal(e.receiver.tag, "call");
  assert.equal(spanText(BOOL, e.receiver), "omit(needles, haystack)");
  assert.deepEqual(e.receiver.args.map(a => a.text), ["needles", "haystack"]);
  assert.deepEqual([e.member.tag, e.member.text, spanText(BOOL, e.member)], ["name", "length", "length"]);
  assert.deepEqual([e.operator.tag, e.operator.text, spanText(BOOL, e.operator)], ["operator", "===", "==="]);
  assert.deepEqual([e.zero.tag, e.zero.text, spanText(BOOL, e.zero)], ["number", "0", "0"]);
  const direct = "export function vacant(xs: readonly number[]): boolean { return xs.length === 0; }\n";
  assert.equal(admitted(direct).functions[0].body[0].value.receiver.text, "xs");
  assert.deepEqual(admitted(BOOL), d);
});

test("V2 records raw relative paths without resolving or loading them", () => {
  for (const path of ["../array/difference.ts", "./sub/difference.ts", "../../outer/difference.ts"]) {
    const raw = BOOL.replace("../array/difference.ts", path);
    const imp = admitted(raw).imports[0];
    assert.equal(imp.module.text, path);
    assert.equal(spanText(raw, imp.module), "'" + path + "'");
  }
  // Above-root resolution is the independent project binder's responsibility.
  // This parser only records bounded lexical relative specifiers.
  for (const path of ["./../difference.ts", "../array/../difference.ts", ".//difference.ts",
    "../array//difference.ts", "../array/difference", "../array/difference.ts?x",
    "../array/difference.ts#x", "../array/difference%2ets", "pkg", "/array/difference.ts",
    "file:///array/difference.ts", "node:fs", "../array/difference\\u002ets",
    "./" + "a".repeat(252) + ".ts"]) {
    refused(BOOL.replace("../array/difference.ts", path));
  }
});

test("V2 rejects nonordinary rest declaration and invocation forms", () => {
  const replacements = [
    ["...omitted: Q[]", "...omitted: readonly Q[]"],
    ["...omitted: Q[]", "...omitted: number[]"],
    ["rows: readonly Q[], ...omitted: Q[]", "...rows: Q[], omitted: readonly Q[]"],
    ["rows: readonly Q[], ...omitted: Q[]", "...omitted: Q[]"],
    ["...omitted: Q[]", "...omitted?: Q[]"],
    ["...omitted: Q[]", "...omitted: Q[] = []"],
    ["...omitted: Q[]", "...[omitted]: Q[]"],
    ["...omitted: Q[]", "...omitted: Q[], other: readonly Q[]"],
    ["...omitted: Q[])", "...omitted: Q[],)"],
    ["...omitted: Q[]", "...rows: Q[]"],
    ["prune(rows, omitted)", "prune(rows, ...omitted)"],
    ["prune(rows, omitted)", "remove(rows, omitted)"],
    ["return prune(rows, omitted);", "omitted.push(rows[0]); return prune(rows, omitted);"],
    ["): Q[] { return prune(rows, omitted);", "): boolean { return prune(rows, omitted).length === 0;"],
  ];
  for (const [before, after] of replacements) refused(REST.replace(before, after));
  const privateRest = "function helper(a: readonly number[], ...b: number[]): number[] { return a.concat(b); }\n" +
    "export function root(a: readonly number[], b: readonly number[]): number[] { return helper(a, b); }\n";
  refused(privateRest);
});

test("V2 rejects non-strict, computed, coercing and effectful boolean syntax", () => {
  for (const expression of [
    "omit(needles, haystack).length == 0", "omit(needles, haystack).length !== 0",
    "0 === omit(needles, haystack).length", "omit(needles, haystack).length === 0n",
    "omit(needles, haystack).length === -0", "omit(needles, haystack).length === +0",
    "omit(needles, haystack).length === 0x0", "omit(needles, haystack).length === 0.0",
    "omit(needles, haystack).length === 0e0", "omit(needles, haystack).length === (0)",
    "omit(needles, haystack).length === false", "omit(needles, haystack)['length'] === 0",
    "omit(needles, haystack)?.length === 0", "omit(needles, haystack).length() === 0",
    "omit(needles, haystack).size === 0", "(omit(needles, haystack).length === 0)",
    "omit(needles, haystack).length === 0 || true", "omit(needles, haystack).length === needles.length",
  ]) refused(BOOL.replace("omit(needles, haystack).length === 0", expression));
  refused(BOOL.replace("return omit", "return\nomit"));
  refused(BOOL.replace(": boolean", ": Boolean"));
  refused(BOOL.replace("{ return omit", "{ const keys = new Set(needles); return omit"));
  refused(BOOL.replace("omit(needles, haystack)", "complete(needles, haystack)"));
  const privateBool = "function helper(a: readonly number[]): boolean { return a.length === 0; }\n" +
    "export function root(a: readonly number[]): number[] { return Array.from(new Set(helper(a))); }\n";
  refused(privateBool);
});

test("V2 preserves vector grammar while V1 refuses V2 additions", () => {
  const v1 = admitted(VECTOR, 1);
  // Independently constructed V1 positional receipt for the exact 84-byte
  // authored input, including original field order and terminal LF.
  const legacyBytes = observe(VECTOR, 1).bytes;
  assert.equal(Buffer.byteLength(legacyBytes), 1093);
  assert.equal(createHash("sha256").update(legacyBytes).digest("hex"),
    "10e3bf3130a41fcfc78b22a33199b87b060ebd4234c99515551450e0953c2f84");
  const v2 = admitted(VECTOR);
  assert.equal(v2.functions[0].params[0].rest, false);
  // Only additive V2 parameter flag and frame version differ for this exact input.
  const comparable = structuredClone(v2);
  comparable.schema_version = 1;
  comparable.profile = v1.profile;
  delete comparable.functions[0].params[0].rest;
  assert.deepEqual(comparable, v1);
  refused(REST, "parameter modifiers, optional, rest and default arguments are unsupported", 1);
  refused(BOOL, "import must name an exact sibling TypeScript file", 1);
  refused(BOOL.replace("../array/difference.ts", "./difference.ts"),
    "expected an array annotation", 1);
  refused(VECTOR.replace("readonly Q[]", "Q[]"), "parameter type must be a readonly array", 1);
  for (const prefix of ["console.log(1);\n", "// @TS-IGNORE\n", "/// <reference lib='dom' />\n"]) refused(prefix + VECTOR);
});

test("V2 remains bounded and refuses absent local parser without fallback", () => {
  refused(Buffer.from([0]));
  refused(Buffer.from([0xff]));
  refused("");
  refused(VECTOR.replace("\n", "\r\n"));
  const over = observe(Buffer.alloc(4097, 0x20)).data;
  assert.equal(over.status, "not_run");
  assert.deepEqual(Object.keys(over).sort(), ["profile", "reason", "schema_version", "status"]);
  const dir = mkdtempSync(join(tmpdir(), "blood-m11-no-parser-"));
  try {
    mkdirSync(join(dir, "blood_anything"));
    const old = join(dir, "blood_anything", "typescript_array_project_frontend.mjs");
    const next = join(dir, "blood_anything", "typescript_array_project_v2_frontend.mjs");
    copyFileSync(V1, old);
    copyFileSync(V2, next);
    const unavailable = observe(VECTOR, 2, next).data;
    assert.equal(unavailable.status, "not_run");
    assert.deepEqual(Object.keys(unavailable).sort(), ["profile", "reason", "schema_version", "status"]);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});
