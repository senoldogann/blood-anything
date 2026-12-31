# Closed TypeScript arithmetic profile

The optional `typescript/closed-i32-log/v1` profile admits exactly one whole TypeScript source file with one ordinary `console.log` call and one closed integer expression. It is not a general TypeScript/JavaScript converter. Python profiles remain the default and optional argv profile; neither needs a Node installation.

## Toolchain and example

Install a trusted Node release within the supported major-24 range (24.12 or later). From the repository root, install the exact package-lock dependencies explicitly, with lifecycle scripts disabled:

```sh
npm ci --ignore-scripts --no-audit --no-fund
```

This obtains the pinned official [TypeScript 6.0.3 compiler API](https://www.npmjs.com/package/typescript/v/6.0.3), which is used only for source parsing. No project configuration, source imports, type checker plugins or TypeScript build commands are loaded. The CLI does not install dependencies or select an unpinned parser automatically. See [toolchain verification](TOOLCHAIN.md). Keep `node_modules/` outside source control and use trusted installations.

With the pinned Blood compiler configured:

```sh
python3 -m blood_anything migrate examples/typescript/calculation.ts \
  --profile typescript/closed-i32-log/v1 \
  --out typescript-native --blood /path/to/blood
./typescript-native/migrant    # 42
```

Without Node or the exact parser, the TypeScript profile reports `not_run` and does not execute the source or emit Blood. With those available but without Blood, it can admit the source, emit Blood and observe the source; native verification still reports `not_run`.

## Supported source shape

```ts
console.log((9 + 5) * 3);
```

- Source is a single `.ts` UTF-8 file (a UTF-8 BOM is accepted), up to 4,096 characters and expression depth 32. Ordinary comments and formatting are allowed; TypeScript source reference directives are not.
- Exactly one ordinary statement calls `console.log` with one positional argument. No prior declarations, imports, optional chaining, type arguments, additional statements, functions, raw code execution by the parser, filesystem access or external effects.
- Plain nonnegative decimal integer literals (no suffix, hexadecimal, octal, separators, exponent, fraction, BigInt or booleans); parentheses, unary `+`/`-`, binary `+`, `-`, `*` only. No TypeScript-only runtime syntax, implicit coercion, strings or floating-point semantics.
- Every literal and intermediate must be mathematically exact and fit signed i32. JavaScript's Number can represent this range exactly, but signed zero is a different observable value: `console.log(-0)` prints `-0`, whereas Blood integer zero prints `0`. The parser conservatively rejects **every** negative-zero intermediate, even in a larger expression that would end in positive zero. It also rejects integer overflow even if a later subtraction hides it. Examples outside the profile: `console.log(-0)`, `console.log(0 * -1)`, `console.log(2147483648 - 1)`, `console.log(1.0)`, and `console.log(1 as number)`.

The official TypeScript parser admits the complete AST. It computes a checked value and canonical source-neutral integer expression without `eval` or executing the source. Python independently checks the returned integer representation and every bound, then uses the existing Blood arithmetic emitter. Only after admission does a separate trusted Node process execute the **same original bytes**, not a transpiled replacement. Because every admitted program is deliberately also JavaScript-compatible, this observation uses Node's built-in `--input-type=commonjs-typescript -` stdin mode. Both parser and source processes run in fresh working directories with a minimal environment, without inherited Node preload variables or project configuration. These subprocess controls are not a security sandbox; use reviewed local fixtures only.

## Evidence

The existing schema-1 receipt records the profile, source, emitted-source and package-manifest digests, the actual observed Node version (`source_runtime_version`), the exact parser pin after admission (`source_adapter_version`), Blood compiler version when identified, and native artifact digest after verification. The actual original process must first match the independently checked stdout bytes, stderr bytes and normal exit; a known source mismatch fails even without the compiler. The native target must then match the same expected observation. The tool does not promise equivalence for arbitrary TypeScript, infer application/framework support, or certify runtime isolation. Timing has not been benchmarked.
