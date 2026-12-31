import assert from "node:assert/strict";
import test from "node:test";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { fileURLToPath } from "node:url";
import { copyFileSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const script = fileURLToPath(new URL("../blood_anything/typescript_data_frontend.mjs", import.meta.url));
const profile = "typescript/bounded-data-function/v1";
const hash = (raw) => createHash("sha256").update(raw).digest("hex");
const run = (input, path = script) => {
  const result = spawnSync(process.execPath, [path], {
    input, encoding: "utf8", env: { PATH: "", LC_ALL: "C" },
    timeout: 5000, maxBuffer: 65536,
  });
  assert.equal(result.error, undefined);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stderr, "");
  assert.match(result.stdout, /^[^\n]+\n$/);
  return JSON.parse(result.stdout);
};
const identity = (raw) => ({
  parser_version: "6.0.3", profile, source_sha256: hash(raw),
  source_bytes: Buffer.byteLength(raw),
});
const admitted = (source) => {
  const result = run(source);
  assert.equal(result.status, "admitted", result.reason);
  const { functions, ...envelope } = result;
  assert.deepEqual(envelope, { status: "admitted", ...identity(source) });
  return functions;
};
const rejected = (source) => {
  const result = run(source);
  const { reason, ...envelope } = result;
  assert.deepEqual(envelope, { status: "unsupported", ...identity(source) },
    String(source));
  assert.match(reason, /^[ -~]{1,200}$/);
};

test("scalar function neutral AST has precise original spans and expression tree", () => {
  const source = "export function t(a:number):number { return (a+2)*3; }\n";
  assert.deepEqual(admitted(source), [{
    tag: "function", span: [0,54],
    name: {tag:"name",span:[16,17],text:"t"}, exported: true,
    params:[{
      tag:"parameter",span:[18,26],
      name:{tag:"name",span:[18,19],text:"a"},
      type:{tag:"type",span:[20,26],kind:"number"},
    }],
    result:{tag:"type",span:[28,34],kind:"number"},
    body:[{tag:"return",span:[37,52],value:{
      tag:"binary",span:[44,51],op:"*",
      left:{tag:"group",span:[44,49],value:{
        tag:"binary",span:[45,48],op:"+",
        left:{tag:"name",span:[45,46],text:"a"},
        right:{tag:"number",span:[47,48],text:"2"},
      }},
      right:{tag:"number",span:[50,51],text:"3"},
    }}],
  }]);
});

test("fold preserves actual declaration, guard, increment, assignment, call, and index", () => {
  const source = `function twice(x: number): number { return x * 2; }
export function turn(xs: readonly number[]): number {
  const seed: number = 1;
  let tally = seed;
  for (let cursor: number = 0; cursor < xs.length; cursor++) {
    tally += twice(xs[cursor]);
  }
  return tally;
}
`;
  const functions = admitted(source);
  assert.equal(functions.length, 2);
  const [helper, root] = functions;
  assert.equal(helper.exported, false);
  assert.equal(root.exported, true);
  assert.deepEqual(root.params.map((p) => p.type.kind), ["readonly-number-array"]);
  const [seed, tally, loop, returned] = root.body;
  assert.equal(seed.decl, "const");
  assert.equal(seed.type.kind, "number");
  assert.equal(tally.type, null);
  assert.equal(loop.init.name.text, "cursor");
  assert.equal(loop.init.init.text, "0");
  assert.equal(loop.test.op, "<");
  assert.equal(loop.test.left.text, "cursor");
  assert.equal(loop.test.right.tag, "length");
  assert.equal(loop.test.right.array.text, "xs");
  assert.equal(loop.step.op, "++");
  assert.equal(loop.step.target.text, "cursor");
  assert.equal(loop.body.length, 1);
  assert.equal(loop.body[0].target.text, "tally");
  assert.equal(loop.body[0].op, "+=");
  assert.equal(loop.body[0].value.callee.text, "twice");
  assert.equal(loop.body[0].value.args[0].array.text, "xs");
  assert.equal(loop.body[0].value.args[0].index.text, "cursor");
  assert.equal(returned.value.text, "tally");
  const walk = (node, parent = [0, source.length]) => {
    const [start, end] = node.span;
    assert.ok(parent[0] <= start && start < end && end <= parent[1]);
    if (node.tag === "name" || node.tag === "number") {
      assert.equal(source.slice(start, end), node.text);
    }
    for (const value of Object.values(node)) {
      if (value?.tag) walk(value, node.span);
      if (Array.isArray(value)) for (const child of value) if (child?.tag) walk(child, node.span);
    }
  };
  functions.forEach((f) => walk(f));
  for (const op of ["=", "+=", "-=", "*="]) {
    const variant = `export function f(xs: readonly number[]): number {
      let a = 0;
      for(let i=0; i<xs.length; i++){a ${op} xs[i];}return a;}`;
    assert.equal(admitted(variant)[0].body[1].body[0].op, op);
  }
  // An exact finite fold may ignore the current element (e.g. counting).
  assert.equal(admitted("export function n(xs:readonly number[]):number {let r=0;for(let i=0;i<xs.length;i++){r=r+1;}return r;}")[0].body[1].tag,"for");
});

test("whole module rejects hidden top-level effects and unsupported declarations", () => {
  const good = "export function f(x:number):number { return x; }";
  for (const source of [
    "", "function f(x:number):number{return x;}",
    good + " f(1);", good + ";", good + " const x=1;",
    good + " import fs from 'node:fs';", "export { f }; function f():number{return 0;}",
    good + " enum E { A }", good + " class C {}", good + " namespace N {}",
    "export default function f():number{return 1;}",
    "export async function f():number{return 1;}",
    "export function* f():number{return 1;}",
    "export declare function f():number;",
    "export function f(x?:number):number{return x;}",
    "export function f(x:number=1):number{return x;}",
    "export function f(...x:number[]):number{return 0;}",
    "export function f<T>(x:number):number{return x;}",
    "export function f(x:number):number; export function f(x:number):number{return x;}",
    "export function f(x:number[]):number{return 1;}",
    "export function f(x:readonly number[], y:number):number{return y;}",
    "export function f(x:number):any{return x;}",
    "export function f(x:number){return x;}",
    "export function f(x):number{return x;}",
    "export function f():number{return 1;} export function g():number{return 2;}",
    good + " function unused():number{return 1;}",
    good + " function bad():number { return (1; }",
    good + " function sneaky():number{return 1;} function sneaky():number{return 2;}",
  ]) rejected(source);
});

test("source directives, invalid bytes, oversize and depth reject before admission", () => {
  const good = "export function f():number{return 0;}\n";
  for (const source of [
    "#!/usr/bin/node\n" + good, "/// <reference path='x.ts'/>\n" + good,
    "/// <reference types='x'/>\n" + good, "/// <amd-module name='x'/>\n" + good,
    "// @ts-nocheck\n" + good, good + "//# sourceMappingURL=foo\n",
    "/* @ts-ignore */\n" + good,
    "\ufeff" + good, good.replace("\n","\r\n"), good + "\0",
    good + "// nonASCII \u00e4\n", Buffer.from([255]), Buffer.alloc(4096, 32),
    "export function f():number{return " + "(".repeat(64) + "0" + ")".repeat(64) + ";}",
  ]) rejected(source);
  const overflow = run(Buffer.alloc(4097, 32));
  const { reason, ...envelope } = overflow;
  assert.deepEqual(envelope, {status:"not_run", profile});
  assert.match(reason, /size|limit/);
  assert.equal(admitted(good + " ".repeat(4096-good.length)).length, 1);
});

test("scalar expression and lexical scope are closed, with exact literals", () => {
  const make = (body) => "export function f(x:number):number {" + body + "}";
  for (const body of [
    "return -0;", "return 0x10;", "return 0b10;", "return 1e1;", "return 1_000;",
    "return 1.0;", "return 01;", "return 1n;", "return 2147483648;",
    "return undefined;", "return Infinity;", "return NaN;", "return y;",
    "return +x;", "return x/2;", "return x**2;", "return x<2;",
    "return x as number;", "return x!;", "return x satisfies number;",
    "return x.length;", "return [x][0];", "return Math.abs(x);",
    "return f?.(x);", "return f<number>(x);", "return f(x);",
    "let x=1;return x;", "let y=y;return y;",
    "const y=1;y=2;return y;", "let y=1;y=2;return y;",
    "let y:number;return x;", "let y:string=1;return x;", "let y=1,z=2;return y;",
    "let g=x;return g(x);", "let y=x;return y(1);",
    "if(x)return x;return 0;", "return x; return 0;", "return;", "let y=0;",
    "return x;throw 1;", "return (x=2);", "return x++;", "return x,1;",
  ]) rejected(make(body));
  for (const source of [
    "export function f(x:number,x:number):number{return x;}",
    "export function f(eval:number):number{return eval;}",
    "export function f(x:number):number{return arguments[0];}",
    "export function f(x:number):number{return g();}function g(x:number):number{return x;}",
    "export function f():number{return g();}function g():number{return f();}",
    "function g(x:number):number{return x;}export function f(g:number):number{return g(1);}",
    "export function f(\\u0078:number):number{return x;}",
  ]) rejected(source);
  assert.equal(admitted(make("const y=x;return (y*2)+1;")).length,1);
});

test("for loop binding exactness and ownership are not guessed", () => {
  const loop = (head, body, before = "let a=0;", after = "return a;") =>
    `export function f(xs:readonly number[]):number{${before}for(${head}){${body}}${after}}`;
  const valid = "let i=0;i<xs.length;i++";
  for (const head of [
    "let i=1;i<xs.length;i++", "let i=0;i<=xs.length;i++",
    "let i=0;i<xs.length;++i", "let i=0;i<xs.length;i--",
    "let i=0;i<xs.length;a++", "let i=0;a<xs.length;i++",
    "let i=0;i<ys.length;i++", "let i=0;i<xs['length'];i++",
    "let i=0;i<xs.length;i+=1", "var i=0;i<xs.length;i++",
    "const i=0;i<xs.length;i++", "let i=0;i<xs.length-1;i++",
  ]) rejected(loop(head,"a+=xs[i];"));
  for (const body of [
    "xs[i]=1;", "i=2;", "a+=xs[i+1];", "a+=xs[0];", "a+=i;", "a+=xs.length;",
    "a+=xs[a];", "a+=ys[i];", "a+=xs[i];a+=1;", "break;", "continue;", "return 1;",
    "a+=xs[i];xs.push(1);", "a+=xs;", "b=xs[i];",
  ]) rejected(loop(valid,body));
  for (const source of [
    loop(valid,"a+=xs[i];","const a=0;"),
    loop(valid,"a+=xs[i];","let a=0;let i=1;"),
    loop(valid,"a+=xs[i];","let a=0;","return i;"),
    "export function f(xs:readonly number[]):number{return xs.length;}",
    "export function f(xs:readonly number[]):number{return xs[0];}",
    "export function f(xs:readonly number[]):number{let alias=xs;return 0;}",
  ]) rejected(source);
});

test("missing and wrong local parser fail closed without importing fallback", () => {
  const temp = mkdtempSync(join(tmpdir(),"blood-ts-data-pin-"));
  try {
    mkdirSync(join(temp,"blood_anything"));
    const copy = join(temp,"blood_anything","typescript_data_frontend.mjs");
    copyFileSync(script,copy);
    const good = "export function f():number{return 0;}";
    for (const setup of [false,true]) {
      if (setup) {
        mkdirSync(join(temp,"node_modules","typescript","lib"),{recursive:true});
        // Trusted authored stub asserts no wrong-version API may be used.
        writeFileSync(join(temp,"node_modules","typescript","lib","typescript.js"),
          "module.exports={version:'0.0.0'};");
      }
      const result = run(good,copy);
      const { reason, ...envelope } = result;
      assert.deepEqual(envelope,{status:"not_run",profile});
      assert.match(reason,/parser unavailable|version mismatch/);
    }
  } finally { rmSync(temp,{recursive:true,force:true}); }
});

test("strict ESM bindings, erased this parameter and import thenable trap fail closed", () => {
  for (const id of ["eval","arguments","await","yield","let","static","implements","interface",
    "package","private","protected","public","this"]) {
    rejected(`export function f(${id}:number):number{return 0;}`);
  }
  rejected("export function f(this:number,x:number):number{return x;}");
  rejected("export function then(x:number):number{return x;}");
  rejected("export function f(x:number):number{using a=x;return x;}");
  rejected("export function f(x:number):number{await using a=x;return x;}");
  assert.equal(admitted("function then(x:number):number{return x;}export function f(x:number):number{return then(x);}").length,2);
});
