import assert from "node:assert/strict";
import test from "node:test";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { copyFileSync, mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { parseTypeScript, UnsupportedSource, PARSER_VERSION } from "../blood_anything/typescript_frontend.mjs";
const script = fileURLToPath(new URL("../blood_anything/typescript_frontend.mjs", import.meta.url));

const native = (source) => {
  const result = spawnSync(process.execPath, ["--input-type=commonjs-typescript", "-"], {
    input: source, encoding: "utf8", env: { PATH: "", LC_ALL: "C" }, timeout: 5000,
    maxBuffer: 65536,
  });
  assert.equal(result.error, undefined);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stderr, "");
  return result.stdout;
};

test("closed AST maps into exact canonical i32 expression", () => {
  assert.deepEqual(parseTypeScript("console.log(2 + 3 * (4 - 1));"), {
    value: 11, expression: "(2 + (3 * (4 - 1)))",
  });
  for (const [source, value, expression] of [
    ["console.log(0)", 0, "0"],
    ["console.log(-(-7));", 7, "(0 - (0 - 7))"],
    ["console.log(+7)", 7, "7"],
    ["console.log(2147483647)", 2147483647, "2147483647"],
    ["console.log(-2147483647 - 1)", -2147483648, "((0 - 2147483647) - 1)"],
    ["// harmless comment\r\nconsole.log((12))\r\n", 12, "12"],
  ]) {
    assert.deepEqual(parseTypeScript(source), { value, expression });
    assert.equal(native(source), String(value) + "\n");
  }
});

test("reject JavaScript signed zero even if a later operation would erase it", () => {
  for (const source of [
    "console.log(-0)", "console.log(0 * -1)", "console.log(-1 * 0)",
    "console.log(-(2 - 2))", "console.log((-0) + 1)",
  ]) assert.throws(() => parseTypeScript(source), UnsupportedSource, source);
  assert.equal(native("console.log(-0)"), "-0\n");
  assert.equal(native("console.log(0 * -1)"), "-0\n");
  assert.equal(native("console.log(0 - 0)"), "0\n");
  assert.equal(parseTypeScript("console.log(0 - 0)").value, 0);
});

test("range and Number semantics reject overflow and noncanonical literals", () => {
  for (const source of [
    "console.log(2147483648)", "console.log(-2147483648)",
    "console.log(2147483647 + 1)", "console.log((2147483647 + 1) - 1)",
    "console.log(65536 * 65536)", "console.log(9007199254740991 + 1)",
    "console.log(9007199254740993)", "console.log(1.0)", "console.log(1e1)",
    "console.log(01)", "console.log(0x10)", "console.log(1_000)",
    "console.log(1n)", "console.log(Infinity)", "console.log(NaN)",
    "console.log(0 / 0)", "console.log(2 ** 3)", "console.log(1 << 2)",
  ]) assert.throws(() => parseTypeScript(source), UnsupportedSource, source);
});

test("reject coercion, calls, optional chains, extra statements and TS transformations", () => {
  for (const source of [
    "", "console.log()", "console.log(1,2)", "console.log(...[1])",
    "console.log(1 + '2')", "console.log(+true)", "console.log(+null)",
    "console.log(Math.abs(1))", "console.log(1 as number)",
    "console.log(1 satisfies number)", "console.log<number>(1)",
    "console.log(1!)", "console?.log(1)", "console.log?.(1)",
    "console['log'](1)", "(console).log(1)", "console.log(1); console.log(2)",
    "console.log(1); ;", "if(false) console.log(1)", "console.log((1,2))",
    "const n: number = 1; console.log(n)", "type N = number; console.log(1)",
    "enum E {A} console.log(1)", "import fs from 'node:fs'; console.log(1)",
    "console.log(1); require('node:fs')", "console.log(1",
    '/// <reference path="external.ts" />\nconsole.log(1)',
    '/// <reference types="external" />\nconsole.log(1)',
  ]) assert.throws(() => parseTypeScript(source), UnsupportedSource, source);
});

test("bounded expression depth and source length", () => {
  assert.throws(() => parseTypeScript("console.log(1)" + " ".repeat(4096)), UnsupportedSource);
  assert.throws(() => parseTypeScript("console.log(" + "- ".repeat(64) + "1)"), UnsupportedSource);
});

test("seeded generated fixtures match real native Node stdout", () => {
  let state = 0x9c5e1;
  const next = (max) => { state = (Math.imul(state, 1664525) + 1013904223) >>> 0; return state % max; };
  const expression = (d) => {
    if (d === 0 || next(4) === 0) return String(next(9));
    if (next(4) === 0) return "+" + "(" + expression(d - 1) + ")";
    return "(" + expression(d - 1) + " " + ["+", "-", "*"][next(3)] + " " + expression(d - 1) + ")";
  };
  const accepted = [];
  let negativeZeroRejections = 0;
  for (let count = 0; count < 400; count++) {
    const source = `console.log(${expression(4)});`;
    try { accepted.push({ source, value: parseTypeScript(source).value }); }
    catch (error) {
      assert.ok(error instanceof UnsupportedSource);
      assert.match(error.message, /negative zero/);
      negativeZeroRejections++;
    }
  }
  assert.equal(accepted.length, 396);
  assert.equal(negativeZeroRejections, 4);
  assert.equal(native(accepted.map((entry) => entry.source).join("\n")), accepted.map((entry) => entry.value + "\n").join(""));
});

test("real frontend protocol includes pinned parser and exact UTF-8 snapshot", () => {
  const cases = [
    [Buffer.from("console.log(41 + 1)"), {status:"admitted",value:42,expression:"(41 + 1)",parser_version:"6.0.3"}],
    [Buffer.concat([Buffer.from([0xef,0xbb,0xbf]),Buffer.from("console.log(7)\r\n")]), {status:"admitted",value:7,expression:"7",parser_version:"6.0.3"}],
  ];
  assert.equal(PARSER_VERSION, "6.0.3");
  for (const [input, expected] of cases) {
    const run = spawnSync(process.execPath, [script], {input, encoding:"utf8", env:{PATH:"",LC_ALL:"C"}, timeout:5000, maxBuffer:65536});
    assert.equal(run.error, undefined);
    assert.equal(run.status, 0, run.stderr);
    assert.equal(run.stderr, "");
    assert.deepEqual(JSON.parse(run.stdout), expected);
  }
  for (const input of [Buffer.from([0xff]), Buffer.alloc(16385, 32), Buffer.from("console.log(-0)"), Buffer.from("console.log(1); require('fs')")]) {
    const run = spawnSync(process.execPath, [script], {input, encoding:"utf8", env:{PATH:"",LC_ALL:"C"}, timeout:5000, maxBuffer:65536});
    assert.equal(run.error, undefined);
    assert.equal(run.status, 0, run.stderr);
    assert.equal(run.stderr, "");
    const result = JSON.parse(run.stdout);
    assert.deepEqual(Object.keys(result).sort(), ["parser_version","reason","status"]);
    assert.equal(result.status, "unsupported");
    assert.equal(result.parser_version, "6.0.3");
    assert.ok(result.reason.length > 0);
  }
});

test("maximum-size syntax adversaries reject without a parser crash", () => {
  for (const source of [
    "console.log(" + "1+".repeat(2041) + "1)",
    "console.log(" + "- ".repeat(2041) + "1)",
    "console.log(" + "(".repeat(2041) + "1" + ")".repeat(2042),
    "console.log(" + "9".repeat(4083) + ")",
  ]) {
    assert.equal(source.length, 4096);
    assert.throws(() => parseTypeScript(source), UnsupportedSource);
  }
});

test("missing local parser cannot fall back to another installation", () => {
  const temp = mkdtempSync(join(tmpdir(), "blood-typescript-missing-"));
  try {
    const directory = join(temp, "blood_anything");
    mkdirSync(directory);
    const copy = join(directory, "typescript_frontend.mjs");
    copyFileSync(script, copy);
    const run = spawnSync(process.execPath, [copy], {
      input: "console.log(1)", encoding: "utf8", env: {PATH:"",LC_ALL:"C"},
      timeout: 5000, maxBuffer: 65536,
    });
    assert.equal(run.error, undefined);
    assert.equal(run.status, 0, run.stderr);
    assert.equal(run.stderr, "");
    const result = JSON.parse(run.stdout);
    assert.deepEqual(Object.keys(result).sort(), ["reason", "status"]);
    assert.equal(result.status, "not_run");
  } finally {
    rmSync(temp, {recursive:true, force:true});
  }
});
