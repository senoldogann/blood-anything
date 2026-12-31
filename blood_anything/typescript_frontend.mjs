/** Checked AST lowering for a single closed TypeScript/JavaScript integer print. */

import { readSync } from "node:fs";
import { pathToFileURL } from "node:url";

export const PARSER_VERSION = "6.0.3";
const MAX_SOURCE_CHARS = 4096;
const MAX_SOURCE_BYTES = MAX_SOURCE_CHARS * 4;
const MAX_DEPTH = 32;
const I32_MIN = -2147483648;
const I32_MAX = 2147483647;
const VIRTUAL_FILE = "/source.ts";

export class UnsupportedSource extends Error {}

class ParserUnavailable extends Error {}

// Do not consult NODE_PATH or search ancestor dependencies. The release's exact
// local dependency is installed explicitly from its integrity-pinned npm lock.
let ts;
try {
  const localParser = new URL("../node_modules/typescript/lib/typescript.js", import.meta.url);
  const loaded = await import(localParser.href);
  if (loaded.default?.version === PARSER_VERSION) ts = loaded.default;
} catch {
  // A missing/unloadable dependency produces an explicit not_run receipt.
}

function requireParser() {
  if (!ts) {
    throw new ParserUnavailable("local TypeScript 6.0.3 parser unavailable or version mismatch");
  }
  return ts;
}

function readBoundedSource() {
  const buffer = Buffer.alloc(MAX_SOURCE_BYTES + 1);
  let length = 0;
  while (length < buffer.length) {
    const read = readSync(0, buffer, length, buffer.length - length, null);
    if (read === 0) break;
    length += read;
  }
  if (length > MAX_SOURCE_BYTES) {
    throw new UnsupportedSource("source byte size exceeds supported limit");
  }
  try {
    // UTF-8 only; remove an initial UTF-8 BOM, as Node's source loader does.
    return new TextDecoder("utf-8", { fatal: true }).decode(buffer.subarray(0, length));
  } catch {
    throw new UnsupportedSource("source must be valid UTF-8");
  }
}

function checkedValue(value) {
  // JavaScript's Number model differs from signed Blood integers. Check -0
  // before ordinary range tests, and reject it even if later arithmetic
  // would erase it. No arbitrary source is evaluated.
  if (Object.is(value, -0)) {
    throw new UnsupportedSource("negative zero is outside the integer profile");
  }
  if (!Number.isSafeInteger(value) || value < I32_MIN || value > I32_MAX) {
    throw new UnsupportedSource("integer literal or intermediate outside signed i32");
  }
  return value;
}

function parseTree(source, compiler) {
  const sourceFile = compiler.createSourceFile(
    VIRTUAL_FILE, source, compiler.ScriptTarget.ESNext, true, compiler.ScriptKind.TS,
  );
  if (sourceFile.referencedFiles.length || sourceFile.typeReferenceDirectives.length
      || sourceFile.libReferenceDirectives.length || sourceFile.amdDependencies.length
      || sourceFile.hasNoDefaultLib || sourceFile.moduleName) {
    throw new UnsupportedSource("source reference directives are unsupported");
  }

  // Use Program.getSyntacticDiagnostics with a hermetic, single-file host.
  // Never discover tsconfig.json, libraries, modules, plugins, or other files.
  const host = {
    getSourceFile: (name) => name === VIRTUAL_FILE ? sourceFile : undefined,
    getDefaultLibFileName: () => "/lib.d.ts",
    writeFile: () => { throw new Error("frontend must not emit through TypeScript"); },
    getCurrentDirectory: () => "/",
    getDirectories: () => [],
    getCanonicalFileName: (name) => name,
    getNewLine: () => "\n",
    useCaseSensitiveFileNames: () => true,
    directoryExists: (name) => name === "/",
    fileExists: (name) => name === VIRTUAL_FILE,
    readFile: (name) => name === VIRTUAL_FILE ? source : undefined,
  };
  const program = compiler.createProgram([VIRTUAL_FILE], {
    target: compiler.ScriptTarget.ESNext,
    module: compiler.ModuleKind.CommonJS,
    noResolve: true,
    noLib: true,
    noEmit: true,
    types: [],
  }, host);
  if (program.getSyntacticDiagnostics(sourceFile).length !== 0) {
    throw new UnsupportedSource("invalid TypeScript syntax");
  }
  return sourceFile;
}

function identifierIs(node, expected, sourceFile, compiler) {
  return compiler.isIdentifier(node) && node.getText(sourceFile) === expected;
}

function printArgument(sourceFile, compiler) {
  const statements = sourceFile.statements;
  if (statements.length !== 1 || !compiler.isExpressionStatement(statements[0])) {
    throw new UnsupportedSource("expected exactly one console.log(expression) statement");
  }
  const call = statements[0].expression;
  if (!compiler.isCallExpression(call) || call.questionDotToken
      || call.typeArguments !== undefined || call.arguments.length !== 1
      || !compiler.isPropertyAccessExpression(call.expression)
      || call.expression.questionDotToken
      || !identifierIs(call.expression.expression, "console", sourceFile, compiler)
      || !identifierIs(call.expression.name, "log", sourceFile, compiler)) {
    throw new UnsupportedSource("expected an ordinary console.log with one argument");
  }
  return call.arguments[0];
}

function lower(node, sourceFile, compiler, depth = 1) {
  if (depth > MAX_DEPTH) {
    throw new UnsupportedSource("expression depth exceeds supported limit");
  }
  if (compiler.isNumericLiteral(node)) {
    const raw = node.getText(sourceFile);
    // AST text may already be normalized; inspect original token to reject
    // floats, separators, exponent syntax, octal/hex and other spellings.
    if (!/^(?:0|[1-9][0-9]*)$/.test(raw)) {
      throw new UnsupportedSource("only canonical decimal integer literals are supported");
    }
    const value = checkedValue(Number(raw));
    return { value, expression: String(value) };
  }
  if (compiler.isParenthesizedExpression(node)) {
    return lower(node.expression, sourceFile, compiler, depth + 1);
  }
  if (compiler.isPrefixUnaryExpression(node)) {
    const operand = lower(node.operand, sourceFile, compiler, depth + 1);
    if (node.operator === compiler.SyntaxKind.PlusToken) return operand;
    if (node.operator === compiler.SyntaxKind.MinusToken) {
      return {
        value: checkedValue(-operand.value),
        expression: `(0 - ${operand.expression})`,
      };
    }
    throw new UnsupportedSource("only unary + and - are supported");
  }
  if (compiler.isBinaryExpression(node)) {
    const left = lower(node.left, sourceFile, compiler, depth + 1);
    const right = lower(node.right, sourceFile, compiler, depth + 1);
    let value;
    let operator;
    switch (node.operatorToken.kind) {
      case compiler.SyntaxKind.PlusToken:
        value = left.value + right.value;
        operator = "+";
        break;
      case compiler.SyntaxKind.MinusToken:
        value = left.value - right.value;
        operator = "-";
        break;
      case compiler.SyntaxKind.AsteriskToken:
        value = left.value * right.value;
        operator = "*";
        break;
      default:
        throw new UnsupportedSource("only binary +, -, and * are supported");
    }
    return {
      value: checkedValue(value),
      expression: `(${left.expression} ${operator} ${right.expression})`,
    };
  }
  throw new UnsupportedSource("unsupported TypeScript integer expression");
}

export function parseTypeScript(source) {
  const compiler = requireParser();
  if (typeof source !== "string" || source.length > MAX_SOURCE_CHARS * 2
      || [...source].length > MAX_SOURCE_CHARS) {
    throw new UnsupportedSource("source character size exceeds supported limit");
  }
  let sourceFile;
  try {
    sourceFile = parseTree(source, compiler);
  } catch (error) {
    if (error instanceof RangeError) {
      throw new UnsupportedSource("excessively nested TypeScript syntax");
    }
    throw error;
  }
  return lower(printArgument(sourceFile, compiler), sourceFile, compiler);
}

function main() {
  let result;
  try {
    requireParser();
    const program = parseTypeScript(readBoundedSource());
    result = { status: "admitted", ...program, parser_version: PARSER_VERSION };
  } catch (error) {
    if (error instanceof UnsupportedSource) {
      result = { status: "unsupported", reason: error.message, parser_version: PARSER_VERSION };
    } else {
      result = {
        status: "not_run",
        reason: error instanceof ParserUnavailable
          ? error.message
          : "TypeScript frontend failed before producing an admission decision",
      };
    }
  }
  process.stdout.write(JSON.stringify(result) + "\n");
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) main();
