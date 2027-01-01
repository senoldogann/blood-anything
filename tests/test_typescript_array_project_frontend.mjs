/** Syntax-only M1 tests. No input module is imported, emitted or executed. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { copyFileSync, mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const SCRIPT = fileURLToPath(new URL("../blood_anything/typescript_array_project_frontend.mjs", import.meta.url));
const PROFILE = "typescript/bounded-array-project/v1";
const PIN = "6.0.3";
const LIMIT = 65536;

function observe(source, script = SCRIPT) {
  const raw = Buffer.isBuffer(source) ? source : Buffer.from(source, "utf8");
  const env = { PATH: "", LC_ALL: "C" };
  if (process.platform === "win32") env.SystemRoot = process.env.SystemRoot;
  const result = spawnSync(process.execPath, [script], { input: raw, env, timeout: 15000, maxBuffer: LIMIT + 1 });
  assert.equal(result.error, undefined);
  assert.equal(result.signal, null);
  assert.equal(result.status, 0, result.stderr.toString());
  assert.equal(result.stderr.length, 0);
  assert.ok(result.stdout.length <= LIMIT);
  const line = result.stdout.toString("utf8");
  assert.ok(line.startsWith("{") && line.endsWith("}\n") && line.split("\n").length === 2 && !line.includes("\r"));
  const data = JSON.parse(line);
  assert.equal(data.schema_version, 1);
  assert.equal(data.profile, PROFILE);
  if (data.status !== "not_run") {
    assert.equal(data.parser_version, PIN);
    assert.equal(data.source_bytes, raw.length);
    assert.equal(data.source_sha256, createHash("sha256").update(raw).digest("hex"));
  }
  return data;
}

function admitted(source) {
  const data = observe(source);
  assert.equal(data.status, "admitted", data.reason);
  assert.deepEqual(Object.keys(data).sort(),
    ["functions", "imports", "parser_version", "profile", "schema_version", "source_bytes", "source_sha256", "status"]);
  return data;
}

function unsupported(source) {
  const data = observe(source);
  assert.equal(data.status, "unsupported", source + "\n" + JSON.stringify(data));
  assert.deepEqual(Object.keys(data).sort(),
    ["parser_version", "profile", "reason", "schema_version", "source_bytes", "source_sha256", "status"]);
  assert.equal(typeof data.reason, "string");
  assert.ok(1 <= data.reason.length && data.reason.length <= 200 && [...data.reason].every(c => 32 <= c.charCodeAt(0) && c.charCodeAt(0) <= 126));
  assert.ok(!("functions" in data));
}

function spanText(raw, node) {
  assert.ok(Number.isInteger(node.span[0]) && Number.isInteger(node.span[1]));
  assert.ok(0 <= node.span[0] && node.span[0] < node.span[1] && node.span[1] <= raw.length);
  return raw.slice(...node.span);
}

function checkSpans(raw, node) {
  if (Array.isArray(node)) {
    for (const child of node) checkSpans(raw, child);
  } else if (node !== null && typeof node === "object") {
    if ("tag" in node) spanText(raw, node);
    for (const [key, value] of Object.entries(node)) if (key !== "span") checkSpans(raw, value);
  }
}

const DISTINCT = "export function fresh<Q>(xs: readonly Q[]): Q[] { return Array.from(new Set(xs)); }\n";
const FILTER = "export function select<X>(left: readonly X[], right: readonly X[]): X[] { const known = new Set(right); return left.filter(x => !known.has(x)); }\n";

test("describes generic names, exact readonly annotations and Set materialization spans", () => {
  const d = admitted(DISTINCT);
  assert.deepEqual(d.imports, []);
  assert.equal(d.functions.length, 1);
  const f = d.functions[0];
  assert.equal(f.name.text, "fresh");
  assert.equal(f.exported, true);
  assert.equal(f.type_parameter.text, "Q");
  assert.equal(spanText(DISTINCT, f.type_parameter), "Q");
  assert.equal(f.params[0].type.kind, "readonly-array");
  assert.equal(f.params[0].type.element.kind, "name");
  assert.equal(f.params[0].type.element.text, "Q");
  assert.equal(spanText(DISTINCT, f.params[0].type), "readonly Q[]");
  assert.equal(f.result.kind, "array");
  const value = f.body[0].value;
  assert.equal(value.tag, "member-call");
  assert.equal(value.receiver.text, "Array");
  assert.equal(value.member.text, "from");
  assert.equal(value.args[0].tag, "new");
  assert.equal(value.args[0].callee.text, "Set");
  assert.equal(value.args[0].args[0].text, "xs");
  assert.equal(spanText(DISTINCT, value), "Array.from(new Set(xs))");
  checkSpans(DISTINCT, d.functions);
});

test("describes named local imports, high-level calls and deterministic exact spans", () => {
  const raw = "/* unrelated doc */\nimport { glue } from './side.ts';\nexport function combine<U>(a: readonly U[], b: readonly U[]): U[] { return glue(a.concat(b)); }\n";
  const d = admitted(raw);
  assert.equal(d.imports.length, 1);
  const imp = d.imports[0];
  assert.equal(imp.module.text, "./side.ts");
  assert.equal(spanText(raw, imp.module), "'./side.ts'");
  assert.equal(imp.bindings[0].text, "glue");
  const call = d.functions[0].body[0].value;
  assert.equal(call.tag, "call");
  assert.equal(call.callee.text, "glue");
  assert.equal(call.args[0].tag, "member-call");
  assert.equal(call.args[0].member.text, "concat");
  checkSpans(raw, [...d.imports, ...d.functions]);
  assert.deepEqual(admitted(raw), d);
});

test("describes both supported membership predicates and concrete number arrays", () => {
  const first = admitted(FILTER).functions[0];
  assert.equal(first.body[0].tag, "const");
  assert.equal(first.body[0].name.text, "known");
  assert.equal(first.body[0].init.tag, "new");
  const arrow = first.body[1].value.args[0];
  assert.equal(arrow.tag, "arrow");
  assert.equal(arrow.form, "expr");
  assert.equal(arrow.body.tag, "not");
  assert.equal(arrow.body.value.member.text, "has");
  assert.equal(arrow.body.value.args[0].text, "x");
  const second = "export function retain(a: readonly number[], b: readonly number[]): number[] { const keys = new Set(b); return a.filter(element => { return keys.has(element); }); }\n";
  const concrete = admitted(second).functions[0];
  assert.equal(concrete.type_parameter, null);
  assert.equal(concrete.params[0].type.element.kind, "number");
  assert.equal(concrete.body[1].value.args[0].form, "return-block");
  assert.equal(concrete.body[1].value.args[0].body.member.text, "has");
  checkSpans(second, concrete);
});

test("admits declared local helper calls, refuses recursion and unreachable declarations", () => {
  const raw = "function helper(a: readonly number[]): number[] { return Array.from(new Set(a)); }\nexport function root(v: readonly number[]): number[] { return helper(v); }\n";
  const data = admitted(raw);
  assert.deepEqual(data.functions.map(f => [f.name.text, f.exported]), [["helper", false], ["root", true]]);
  unsupported(raw.replace("return helper(v)", "return root(v)"));
  unsupported(raw.replace("return helper(v)", "return Array.from(new Set(v))"));
  unsupported(raw.replace("helper(v)", "helper(v, v)"));
  unsupported(raw.replace("helper(v)", "missing(v)"));
});

test("rejects unsafe or ambiguous module syntax and paths", () => {
  const raw = "import { helper } from './a.ts';\nexport function f(v: readonly number[]): number[] { return helper(v); }\n";
  const changes = [
    ["./a.ts", "../a.ts"], ["./a.ts", "./sub/a.ts"], ["./a.ts", "./a"], ["./a.ts", "./a.ts?x"],
    ["./a.ts", "./a.ts#x"], ["./a.ts", "./a\\u002ets"], ["./a.ts", "pkg"],
    ["{ helper }", "{ helper as renamed }"], ["{ helper }", "helper"],
    ["{ helper }", "* as helper"], ["import {", "import type {"],
    ["import { helper } from './a.ts';", "import './a.ts';"],
  ];
  for (const [before, after] of changes) unsupported(raw.replace(before, after));
  unsupported(raw.replace("helper(v)", "Array.from(new Set(v))"));
  unsupported(raw.replace("{ helper }", "{ helper, }"));
  unsupported(raw.replace("helper(v)", "helper(v,)"));
  unsupported(raw.replace("readonly number[])", "readonly number[],)"));
  unsupported(raw.replace("export function f", "import { other } from './a.ts';\nexport function f").replace("helper(v)", "helper(other(v))"));
  unsupported(raw.replace("export function f", "export function then"));
  for (const prefix of ["console.log(1);\n", "export { helper };\n", "// @TS-IGNORE\n", "/// <reference lib='dom' />\n", "/* @jsxRuntime automatic */\n", "#!/bin/sh\n"]) {
    unsupported(prefix + raw);
  }
  unsupported(raw + "const x = 1;\n");
});

test("rejects unsupported bindings, generic types, effects and callbacks", () => {
  const changes = [
    ["<X>", "<X extends number>"], ["<X>", "<X=number>"], ["readonly X[]", "X[]"],
    ["right: readonly X[]", "right?: readonly X[]"], ["right: readonly X[]", "...right: readonly X[]"],
    ["right: readonly X[]", "right: readonly number[]"], ["X[] {", "number[] {"],
    ["known = new Set(right)", "known = new Set(left); known.add(1)"],
    ["const known", "let known"], ["const known", "using known"],
    ["const known", "const left"], ["x =>", "known =>"], ["x =>", "left =>"],
    ["known.has(x)", "known.has(left)"], ["known.has(x)", "known?.has(x)"],
    ["known.has(x)", "known.has(x, x)"], ["known.has(x)", "other.has(x)"],
    ["known.has(x)", "(known.has(x) && true)"], ["left.filter", "left.map"],
    ["return left.filter", "return right.concat"], ["new Set(right)", "new Array(right)"],
  ];
  for (const [before, after] of changes) unsupported(FILTER.replace(before, after));
  for (const bad of ["eval", "arguments", "await", "yield", "this", "Set", "Array"]) {
    unsupported(DISTINCT.replaceAll("xs", bad));
  }
  for (const badType of ["string", "number", "any", "unknown", "never", "boolean", "object", "keyof", "readonly"]) {
    unsupported(DISTINCT.replaceAll("Q", badType));
  }
  unsupported(DISTINCT.replace("fresh<Q>", "fresh<Q, R>"));
  unsupported(DISTINCT.replace("fresh<Q>", "fresh<Q,>"));
  unsupported(DISTINCT.replace("new Set(xs)", "new Set(xs,)"));
  unsupported(FILTER.replace("x =>", "(x,) =>"));
  unsupported(DISTINCT.replace("Array.from", "Array?.from"));
  unsupported(DISTINCT.replace("Array.from", "Array['from']"));
  unsupported(DISTINCT.replace("new Set(xs)", "new Set<Q>(xs)"));
  unsupported(DISTINCT.replace("Array.from(new Set(xs))", "new Set(xs)"));
  unsupported(DISTINCT.replace("return Array", "return (Array").replace(")); }", "))); }"));
});

test("bounds bytes and handles unavailable local pin without fallback", () => {
  unsupported(Buffer.from([0]));
  unsupported(Buffer.from([0xff]));
  unsupported("");
  unsupported(DISTINCT.replace("\n", "\r\n"));
  const oversized = observe(Buffer.alloc(4097, 0x20));
  assert.equal(oversized.status, "not_run");
  assert.deepEqual(Object.keys(oversized).sort(), ["profile", "reason", "schema_version", "status"]);
  const directory = mkdtempSync(join(tmpdir(), "blood-m1-no-parser-"));
  try {
    mkdirSync(join(directory, "blood_anything"));
    const copy = join(directory, "blood_anything", "typescript_array_project_frontend.mjs");
    copyFileSync(SCRIPT, copy);
    const unavailable = observe(DISTINCT, copy);
    assert.equal(unavailable.status, "not_run");
    assert.deepEqual(Object.keys(unavailable).sort(), ["profile", "reason", "schema_version", "status"]);
  } finally { rmSync(directory, { recursive: true, force: true }); }
});
