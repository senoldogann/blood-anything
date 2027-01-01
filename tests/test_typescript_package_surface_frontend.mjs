/** Static package-surface parser tests. Input barrels are never loaded. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { copyFileSync, mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const SCRIPT = fileURLToPath(new URL("../blood_anything/typescript_package_surface_frontend.mjs", import.meta.url));
const PROFILE = "typescript/package-surface/v1";
const LIMIT = 65536;
const BASIC = "export { alpha } from './leaf.ts';\n";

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
  const bytes = result.stdout.toString("utf8");
  assert.ok(bytes.startsWith("{") && bytes.endsWith("}\n") && bytes.split("\n").length === 2 && !bytes.includes("\r"));
  const data = JSON.parse(bytes);
  assert.equal(data.schema_version, 1);
  assert.equal(data.profile, PROFILE);
  if (data.status !== "not_run") {
    assert.equal(data.parser_version, "6.0.3");
    assert.equal(data.source_bytes, raw.length);
    assert.equal(data.source_sha256, createHash("sha256").update(raw).digest("hex"));
  }
  return data;
}

function admitted(source) {
  const data = observe(source);
  assert.equal(data.status, "admitted", data.reason);
  assert.deepEqual(Object.keys(data).sort(),
    ["parser_version", "profile", "schema_version", "source_bytes", "source_sha256", "statements", "status"]);
  return data.statements;
}

function unsupported(source, reason) {
  const data = observe(source);
  assert.equal(data.status, "unsupported", String(source) + "\n" + JSON.stringify(data));
  assert.deepEqual(Object.keys(data).sort(),
    ["parser_version", "profile", "reason", "schema_version", "source_bytes", "source_sha256", "status"]);
  assert.ok(typeof data.reason === "string" && 1 <= data.reason.length && data.reason.length <= 200);
  assert.ok([...data.reason].every(c => 32 <= c.charCodeAt(0) && c.charCodeAt(0) <= 126));
  if (reason !== undefined) assert.equal(data.reason, reason);
}

function spanText(raw, node) {
  const bytes = Buffer.from(raw, "utf8");
  const [start, end] = node.span;
  assert.ok(Number.isInteger(start) && Number.isInteger(end));
  assert.ok(0 <= start && start < end && end <= bytes.length);
  return bytes.subarray(start, end).toString("utf8");
}

test("records exact UTF8 byte spans for named aliases and type-only markers", () => {
  const raw = "/* π 🦊 × */\nexport { alpha, beta as publicName, type Shape } from './nested/leaf.ts';\n" +
    "export type { Record as PublicRecord } from '../types.ts';\n";
  const [first, second] = admitted(raw);
  assert.deepEqual(Object.keys(first).sort(), ["bindings", "module", "span", "tag", "type_only"]);
  assert.equal(first.tag, "named-reexport");
  assert.equal(first.type_only, false);
  assert.equal(spanText(raw, first), "export { alpha, beta as publicName, type Shape } from './nested/leaf.ts';");
  assert.equal(first.span[0], Buffer.byteLength("/* π 🦊 × */\n", "utf8"));
  assert.equal(first.module.tag, "module-path");
  assert.equal(first.module.text, "./nested/leaf.ts");
  assert.equal(spanText(raw, first.module), "'./nested/leaf.ts'");
  assert.deepEqual(first.bindings.map(b => [b.tag, b.source.text, b.public.text, b.type_only, spanText(raw, b)]),
    [["export-binding", "alpha", "alpha", false, "alpha"],
     ["export-binding", "beta", "publicName", false, "beta as publicName"],
     ["export-binding", "Shape", "Shape", true, "type Shape"]]);
  assert.deepEqual(first.bindings[0].source, first.bindings[0].public);
  assert.equal(spanText(raw, first.bindings[1].source), "beta");
  assert.equal(spanText(raw, first.bindings[1].public), "publicName");
  assert.equal(second.type_only, true);
  assert.equal(second.bindings[0].type_only, false);
  assert.equal(second.bindings[0].source.text, "Record");
  assert.equal(second.bindings[0].public.text, "PublicRecord");
  assert.equal(spanText(raw, second), "export type { Record as PublicRecord } from '../types.ts';");
  assert.deepEqual(admitted(raw), [first, second]);
});

test("records star and named reexports without resolving or loading any target", () => {
  const raw = "export * from './array/index.ts';\nexport { invariant } from \"./invariant.ts\";\n" +
    "export { invariant as assert } from './invariant.ts';\nexport { $x as _y } from '../../outside.ts';\n";
  const nodes = admitted(raw);
  assert.equal(nodes.length, 4);
  assert.deepEqual(Object.keys(nodes[0]).sort(), ["module", "span", "tag"]);
  assert.equal(nodes[0].tag, "star-reexport");
  assert.equal(nodes[0].module.text, "./array/index.ts");
  assert.equal(spanText(raw, nodes[0]), "export * from './array/index.ts';");
  assert.equal(spanText(raw, nodes[1].module), "\"./invariant.ts\"");
  assert.equal(nodes[2].bindings[0].source.text, "invariant");
  assert.equal(nodes[2].bindings[0].public.text, "assert");
  // Binding/path resolution belongs to the project planner, not this parser.
  assert.equal(nodes[3].module.text, "../../outside.ts");
  assert.equal(nodes[3].bindings[0].source.text, "$x");
  assert.equal(nodes[3].bindings[0].public.text, "_y");
});

test("rejects default, namespace, context-ambiguous and type-star reexport syntax", () => {
  const bad = [
    "export { alpha as default } from './leaf.ts';",
    "export { default as alpha } from './leaf.ts';",
    "export { type as alpha } from './leaf.ts';",
    "export { alpha as type } from './leaf.ts';",
    "export { as } from './leaf.ts';",
    "export { alpha as as } from './leaf.ts';",
    "export type { type alpha } from './leaf.ts';",
    "export * as values from './leaf.ts';",
    "export type * from './leaf.ts';",
    "export { 'alpha' as beta } from './leaf.ts';",
    "export { alpha as 'beta' } from './leaf.ts';",
    "export { } from './leaf.ts';",
    "export { alpha, } from './leaf.ts';",
    "export { alpha } from './leaf.ts' with { type: 'json' };",
  ];
  for (const raw of bad) unsupported(raw + "\n");
});

test("one unsupported statement blocks the whole barrel without partial records", () => {
  for (const tail of [
    "console.log('no');", "import './leaf.ts';", "export { alpha };",
    "export default 1;", "export const alpha = 1;", "export function x() {}",
    "export { beta from './leaf.ts';",
    "export { beta } from './leaf.ts'", ";",
  ]) unsupported(BASIC + tail + "\n");
  unsupported("");
  unsupported("/* only trivia */\n");
  unsupported(BASIC.replace(";", ""));
});

test("accepts only exact bounded lexical relative TypeScript paths", () => {
  for (const path of ["./leaf.ts", "./nested/leaf.ts", "../array/leaf.ts", "../../outside.ts"]) {
    assert.equal(admitted(BASIC.replace("./leaf.ts", path))[0].module.text, path);
  }
  for (const path of ["./../leaf.ts", "../a/../leaf.ts", ".//leaf.ts", "../a//leaf.ts",
    "./leaf", "./leaf.js", "./leaf.ts?x", "./leaf.ts#x", "./leaf%2ets",
    "./leaf\\u002ets", "./a\\leaf.ts", "/leaf.ts", "pkg", "node:fs",
    "file:///leaf.ts", "./" + "a".repeat(252) + ".ts"]) {
    unsupported(BASIC.replace("./leaf.ts", path));
  }
});

test("refuses malformed UTF8, Unicode line boundaries, and source directives", () => {
  for (const raw of [Buffer.from([0xff]), Buffer.from([0xc0, 0x80]), Buffer.from([0xed, 0xa0, 0x80]),
    Buffer.concat([Buffer.from([0xef, 0xbb, 0xbf]), Buffer.from(BASIC)]), "\0" + BASIC,
    BASIC.replace("\n", "\r\n"), "// comment\u2028" + BASIC, "// comment\u2029" + BASIC,
    BASIC.replace("export ", "export\u00a0"), BASIC.replace("alpha", "é"),
    BASIC.replace("alpha", "\\u0061lpha")]) unsupported(raw);
  for (const prefix of ["#!/bin/sh\n", "/// <reference lib='dom' />\n",
    "// @TS-IGNORE\n", "/* @jsxRuntime automatic */\n", "/* @import {X} from 'pkg' */\n",
    "//# sourceMappingURL=foo.map\n", "//# sourceURL=foo\n"]) unsupported(prefix + BASIC);
});

test("bounds bytes, statement count, binding count and complete neutral output", () => {
  const over = observe(Buffer.alloc(16385, 0x20));
  assert.equal(over.status, "not_run");
  assert.deepEqual(Object.keys(over).sort(), ["profile", "reason", "schema_version", "status"]);
  const statements = Array.from({length: 129}, (_, i) => "export { n" + i + " } from './leaf.ts';\n").join("");
  unsupported(statements, "barrel statement count outside supported limit");
  const many = "export { " + Array.from({length: 17}, (_, i) => "n" + i).join(", ") + " } from './leaf.ts';\n";
  unsupported(many, "named reexport binding count or trailing comma outside supported limit");
  // Source fits but the expanded exact spans/field records cannot fit 64 KiB.
  const dense = Array.from({length: 32}, (_, i) => "export { " +
    Array.from({length: 16}, (_, j) => "n" + i + "_" + j + " as p" + i + "_" + j).join(", ") +
    " } from './leaf.ts';\n").join("");
  assert.ok(Buffer.byteLength(dense) < 16384);
  unsupported(dense, "neutral syntax response exceeds supported limit");
});

test("missing local pinned parser returns not_run without package lookup fallback", () => {
  const dir = mkdtempSync(join(tmpdir(), "blood-surface-no-parser-"));
  try {
    mkdirSync(join(dir, "blood_anything"));
    const copy = join(dir, "blood_anything", "typescript_package_surface_frontend.mjs");
    copyFileSync(SCRIPT, copy);
    const unavailable = observe(BASIC, copy);
    assert.equal(unavailable.status, "not_run");
    assert.deepEqual(Object.keys(unavailable).sort(), ["profile", "reason", "schema_version", "status"]);
  } finally { rmSync(dir, { recursive: true, force: true }); }
});
