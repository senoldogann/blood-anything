/** Whole-module neutral syntax for bounded TypeScript scalar/data functions.
 *
 * The local version-pinned parser is trusted to describe the actual syntax;
 * this sidecar neither executes, emits, imports nor type-checks source. Python
 * separately validates this protocol, closes scope and verifies typed IR facts.
 */
import { readSync } from "node:fs";
import { createHash } from "node:crypto";
import { pathToFileURL } from "node:url";

const PARSER_VERSION = "6.0.3";
const PROFILE = "typescript/bounded-data-function/v1";
const MAX_SOURCE = 4096;
const MAX_RESPONSE = 65536;
const MAX_DEPTH = 32;
const MAX_NODES = 4096;
const VIRTUAL_FILE = "/source.ts";
const I32_MAX = 2147483647;
const FORBIDDEN_BINDINGS = new Set((
  "arguments eval await break case catch class const continue debugger default delete " +
  "do else enum export extends false finally for function if implements import in " +
  "instanceof interface let new null package private protected public return static " +
  "super switch this throw true try typeof var void while with yield NaN Infinity undefined"
).split(" "));

class UnsupportedSource extends Error {}
class ParserUnavailable extends Error {}

let ts;
try {
  const local = new URL("../node_modules/typescript/lib/typescript.js", import.meta.url);
  const loaded = await import(local.href);
  if (loaded.default?.version === PARSER_VERSION) ts = loaded.default;
} catch {
  // A missing/unloadable local parser is explicitly unavailable; never fall back.
}

function requireParser() {
  if (!ts) throw new ParserUnavailable("local TypeScript 6.0.3 parser unavailable or version mismatch");
}

function fail(reason) {
  throw new UnsupportedSource(reason);
}

function readBoundedSource() {
  const buffer = Buffer.alloc(MAX_SOURCE + 1);
  let length = 0;
  while (length < buffer.length) {
    const count = readSync(0, buffer, length, buffer.length - length, null);
    if (!count) break;
    length += count;
  }
  if (length > MAX_SOURCE) {
    // No identity is claimed for a partial oversized source snapshot.
    throw new ParserUnavailable("source byte size exceeds supported limit");
  }
  return buffer.subarray(0, length);
}

function sourceText(raw) {
  if (raw.length < 1 || raw.length > MAX_SOURCE ||
      raw.some((b) => b !== 9 && b !== 10 && (b < 32 || b > 126))) {
    fail("source must contain 1 to 4096 ASCII bytes with LF line endings");
  }
  const source = raw.toString("ascii");
  // Scan trivia rather than treating JSDoc example text as executable syntax.
  // Source/reference directives and a shebang are outside this closed profile.
  const scanner = ts.createScanner(ts.ScriptTarget.ESNext, false, ts.LanguageVariant.Standard, source);
  for (let kind = scanner.scan(); kind !== ts.SyntaxKind.EndOfFileToken; kind = scanner.scan()) {
    if (kind === ts.SyntaxKind.ShebangTrivia) fail("source directives are unsupported");
    if (kind === ts.SyntaxKind.SingleLineCommentTrivia || kind === ts.SyntaxKind.MultiLineCommentTrivia) {
      const comment = scanner.getTokenText();
      if (/^\/\/\/\s*</.test(comment) ||
          /@ts-(?:check|nocheck|ignore|expect-error)\b/i.test(comment) ||
          /(?:sourceMappingURL|sourceURL)\s*=/i.test(comment)) {
        fail("source directives are unsupported");
      }
    }
  }
  return source;
}

function parseTree(source) {
  const file = ts.createSourceFile(VIRTUAL_FILE, source, ts.ScriptTarget.ESNext, true, ts.ScriptKind.TS);
  if (file.referencedFiles.length || file.typeReferenceDirectives.length ||
      file.libReferenceDirectives.length || file.amdDependencies.length ||
      file.hasNoDefaultLib || file.moduleName || file.checkJsDirective ||
      file.commentDirectives?.length || file.pragmas?.size) {
    fail("source directives are unsupported");
  }
  // Syntactic diagnostics from a hermetic single-file host. Never discover
  // tsconfig, libraries, modules, plugins, ambient declarations or emit code.
  const host = {
    getSourceFile: (name) => name === VIRTUAL_FILE ? file : undefined,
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
  const program = ts.createProgram([VIRTUAL_FILE], {
    target: ts.ScriptTarget.ESNext,
    module: ts.ModuleKind.ESNext,
    noResolve: true, noLib: true, noEmit: true, types: [],
  }, host);
  if (program.getSyntacticDiagnostics(file).length) fail("invalid TypeScript syntax");
  let nodes = 0;
  const stack = [[file, 1]];
  while (stack.length) {
    const [node, depth] = stack.pop();
    if (++nodes > MAX_NODES || depth > MAX_DEPTH) fail("TypeScript syntax exceeds size or depth limit");
    ts.forEachChild(node, (child) => { stack.push([child, depth + 1]); });
  }
  return file;
}

function neutral(tag, syntax, file, fields) {
  const start = syntax.getStart(file);
  const end = syntax.end;
  if (!Number.isInteger(start) || !Number.isInteger(end) ||
      start < 0 || start >= end || end > file.text.length) {
    fail("invalid or empty TypeScript syntax span");
  }
  return { tag, span: [start, end], ...fields };
}

function name(node, file) {
  if (!node || !ts.isIdentifier(node)) fail("expected a plain lexical identifier");
  const text = node.getText(file);
  if (!/^[A-Za-z_$][A-Za-z0-9_$]*$/.test(text) || FORBIDDEN_BINDINGS.has(text)) {
    fail("unsupported lexical identifier");
  }
  return neutral("name", node, file, { text });
}

function scalarType(node, file, allowVector = false) {
  if (node?.kind === ts.SyntaxKind.NumberKeyword && node.getText(file) === "number") {
    return neutral("type", node, file, { kind: "number" });
  }
  if (allowVector && node && ts.isTypeOperatorNode(node) &&
      node.operator === ts.SyntaxKind.ReadonlyKeyword && ts.isArrayTypeNode(node.type) &&
      node.type.elementType.kind === ts.SyntaxKind.NumberKeyword &&
      /^readonly[ \t\n]+number[ \t\n]*\[[ \t\n]*\]$/.test(node.getText(file))) {
    return neutral("type", node, file, { kind: "readonly-number-array" });
  }
  fail("expected an explicit number or permitted readonly number array type");
}

function literal(node, file) {
  if (!node || !ts.isNumericLiteral(node)) fail("expected a canonical integer literal");
  const text = node.getText(file);
  if (!/^(?:0|[1-9][0-9]*)$/.test(text) || Number(text) > I32_MAX) {
    fail("integer literal outside canonical nonnegative i32 profile");
  }
  return neutral("number", node, file, { text });
}

function header(node, file) {
  if (!ts.isFunctionDeclaration(node) || !node.body || !ts.isBlock(node.body) ||
      node.asteriskToken || node.typeParameters !== undefined) {
    fail("module statements must be ordinary named function definitions");
  }
  const modifiers = node.modifiers ?? [];
  if (!(modifiers.length === 0 || (modifiers.length === 1 &&
      modifiers[0].kind === ts.SyntaxKind.ExportKeyword))) {
    fail("unsupported function modifiers");
  }
  const exported = modifiers.length === 1;
  if (node.parameters.length > 4) fail("function arity exceeds supported limit");
  const params = node.parameters.map((param) => {
    if (param.modifiers?.length || param.dotDotDotToken || param.questionToken || param.initializer) {
      fail("parameter modifiers, optional, rest and default arguments are unsupported");
    }
    return neutral("parameter", param, file, {
      name: name(param.name, file), type: scalarType(param.type, file, exported),
    });
  });
  const vectors = params.filter((p) => p.type.kind === "readonly-number-array");
  if (vectors.length && (params.length !== 1 || !exported)) {
    fail("only the exported function may take a single readonly array parameter");
  }
  return {
    node, name: name(node.name, file), exported, params,
    result: scalarType(node.type, file), vector: vectors[0]?.name.text,
  };
}

const OPS = new Map([
  ["PlusToken", "+"], ["MinusToken", "-"], ["AsteriskToken", "*"],
]);
const ASSIGN_OPS = new Map([
  ["EqualsToken", "="], ["PlusEqualsToken", "+="],
  ["MinusEqualsToken", "-="], ["AsteriskEqualsToken", "*="],
]);
function operation(token, allowed, file) {
  for (const [kind, spelling] of allowed) {
    if (token.kind === ts.SyntaxKind[kind] && token.getText(file) === spelling) return spelling;
  }
  fail("unsupported operator");
}

function bodyOf(func, functions, file) {
  const locals = new Map();
  // Reserve every binding for the complete function, even when a loop index
  // has gone out of scope. Function-name shadowing is excluded conservatively.
  const reserved = new Set(functions.keys());
  const calls = new Set();
  const bind = (id, kind, mutable) => {
    if (reserved.has(id.text)) fail("duplicate or shadowing lexical binding");
    reserved.add(id.text);
    locals.set(id.text, { kind, mutable });
  };
  for (const param of func.params) bind(param.name, param.type.kind, false);

  const expression = (node, loop = null) => {
    if (!node) fail("expected a scalar expression");
    if (ts.isNumericLiteral(node)) return literal(node, file);
    if (ts.isIdentifier(node)) {
      const id = name(node, file);
      if (locals.get(id.text)?.kind !== "number") fail("expected a bound scalar name");
      return id;
    }
    if (ts.isParenthesizedExpression(node)) {
      return neutral("group", node, file, { value: expression(node.expression, loop) });
    }
    if (ts.isBinaryExpression(node)) {
      return neutral("binary", node, file, {
        op: operation(node.operatorToken, OPS, file),
        left: expression(node.left, loop), right: expression(node.right, loop),
      });
    }
    if (ts.isCallExpression(node) && !node.questionDotToken &&
        node.typeArguments === undefined && ts.isIdentifier(node.expression)) {
      const callee = name(node.expression, file);
      const target = functions.get(callee.text);
      if (!target || target.vector !== undefined || node.arguments.length !== target.params.length) {
        fail("expected an admitted scalar function call");
      }
      calls.add(callee.text);
      return neutral("call", node, file, {
        callee, args: node.arguments.map((arg) => expression(arg, loop)),
      });
    }
    if (ts.isElementAccessExpression(node) && !node.questionDotToken && loop) {
      const array = name(node.expression, file);
      const index = name(node.argumentExpression, file);
      if (array.text !== func.vector || index.text !== loop) fail("array access must use the active exact loop index");
      return neutral("index", node, file, { array, index });
    }
    fail("unsupported scalar expression");
  };

  const declaration = (list, syntax, inLoop = false) => {
    if (!ts.isVariableDeclarationList(list) || list.declarations.length !== 1) {
      fail("expected a single initialized local declaration");
    }
    const flags = list.flags & ts.NodeFlags.BlockScoped;
    const decl = flags === ts.NodeFlags.Let ? "let" : flags === ts.NodeFlags.Const ? "const" : null;
    if (!decl || (inLoop && decl !== "let") ||
        !new RegExp("^" + decl + "\\b").test(list.getText(file))) {
      fail("only ordinary let or const declarations are supported");
    }
    const item = list.declarations[0];
    if (!item.initializer || item.exclamationToken) fail("local requires an initializer");
    const id = name(item.name, file);
    const type = item.type ? scalarType(item.type, file) : null;
    const init = inLoop ? literal(item.initializer, file) : expression(item.initializer);
    if (inLoop && init.text !== "0") fail("loop index must start at zero");
    // Parse the initializer before binding to exclude self/forward references.
    if (inLoop) {
      if (reserved.has(id.text)) fail("loop index must be a fresh lexical binding");
      reserved.add(id.text);
    } else bind(id, "number", decl === "let");
    return neutral("let", syntax, file, { decl, name: id, type, init });
  };

  const fold = (node) => {
    if (!func.vector || !node.initializer || !node.condition || !node.incrementor ||
        !ts.isBlock(node.statement) || node.statement.statements.length !== 1) {
      fail("expected a finite loop over the readonly root array");
    }
    const init = declaration(node.initializer, node.initializer, true);
    const index = init.name.text;
    const condition = node.condition;
    if (!ts.isBinaryExpression(condition) ||
        condition.operatorToken.kind !== ts.SyntaxKind.LessThanToken ||
        condition.operatorToken.getText(file) !== "<" ||
        !ts.isPropertyAccessExpression(condition.right) || condition.right.questionDotToken) {
      fail("expected exact loop index less than readonly array length");
    }
    const left = name(condition.left, file);
    const array = name(condition.right.expression, file);
    if (left.text !== index || array.text !== func.vector ||
        name(condition.right.name, file).text !== "length") {
      fail("loop guard must use the same index and readonly array");
    }
    const test = neutral("binary", condition, file, {
      op: "<", left, right: neutral("length", condition.right, file, { array }),
    });
    const increment = node.incrementor;
    if (!ts.isPostfixUnaryExpression(increment) || increment.operator !== ts.SyntaxKind.PlusPlusToken) {
      fail("expected one postfix index increment");
    }
    const target = name(increment.operand, file);
    if (target.text !== index) fail("loop step must increment its own index");
    const step = neutral("postfix", increment, file, { op: "++", target });
    const stmt = node.statement.statements[0];
    if (!ts.isExpressionStatement(stmt) || !ts.isBinaryExpression(stmt.expression)) {
      fail("loop body must contain one scalar accumulator update");
    }
    const update = stmt.expression;
    const accumulator = name(update.left, file);
    const slot = locals.get(accumulator.text);
    if (slot?.kind !== "number" || !slot.mutable) fail("loop accumulator must be an existing mutable scalar local");
    const body = [neutral("assign", stmt, file, {
      target: accumulator, op: operation(update.operatorToken, ASSIGN_OPS, file),
      value: expression(update.right, index),
    })];
    return neutral("for", node, file, { init, test, step, body });
  };

  const statements = func.node.body.statements;
  if (!statements.length || !ts.isReturnStatement(statements.at(-1)) ||
      !statements.at(-1).expression) fail("function must end in one scalar return");
  const body = [];
  for (const stmt of statements.slice(0, -1)) {
    if (ts.isVariableStatement(stmt) && !stmt.modifiers?.length) {
      body.push(declaration(stmt.declarationList, stmt));
    } else if (ts.isForStatement(stmt)) {
      body.push(fold(stmt));
    } else fail("unsupported statement before final return");
  }
  const returnStmt = statements.at(-1);
  body.push(neutral("return", returnStmt, file, { value: expression(returnStmt.expression) }));
  return {
    tree: neutral("function", func.node, file, {
      name: func.name, exported: func.exported, params: func.params, result: func.result, body,
    }), calls,
  };
}

function parseTypeScriptData(raw) {
  const source = sourceText(raw);
  const file = parseTree(source);
  if (file.statements.length < 1 || file.statements.length > 16) fail("expected 1 to 16 ordinary function declarations");
  const functions = new Map();
  let exported = null;
  for (const stmt of file.statements) {
    const func = header(stmt, file);
    if (functions.has(func.name.text)) fail("duplicate function declaration");
    functions.set(func.name.text, func);
    if (func.exported) {
      // Dynamic import resolves a namespace through Promise assimilation.
      // An exported callable named then would execute with synthetic arguments.
      if (func.name.text === "then") fail("export named then is outside the module observation profile");
      if (exported !== null) fail("expected exactly one named export");
      exported = func.name.text;
    }
  }
  if (exported === null) fail("expected exactly one named export");
  const trees = new Map();
  for (const [id, func] of functions) trees.set(id, bodyOf(func, functions, file));
  const active = new Set();
  const complete = new Set();
  const visit = (id) => {
    if (active.has(id)) fail("recursive function calls are unsupported");
    if (complete.has(id)) return;
    active.add(id);
    for (const next of trees.get(id).calls) visit(next);
    active.delete(id);
    complete.add(id);
  };
  visit(exported);
  if (complete.size !== functions.size) fail("all helper functions must be reachable from the named export");
  return [...trees.values()].map(({ tree }) => tree);
}

function main() {
  let identity;
  let result;
  try {
    requireParser();
    const raw = readBoundedSource();
    identity = {
      parser_version: PARSER_VERSION, profile: PROFILE,
      source_sha256: createHash("sha256").update(raw).digest("hex"),
      source_bytes: raw.length,
    };
    result = { status: "admitted", ...identity, functions: parseTypeScriptData(raw) };
    if (Buffer.byteLength(JSON.stringify(result), "utf8") + 1 > MAX_RESPONSE) {
      fail("neutral syntax response exceeds supported limit");
    }
  } catch (error) {
    if (identity && (error instanceof UnsupportedSource || error instanceof RangeError)) {
      result = {
        status: "unsupported", ...identity,
        reason: error instanceof RangeError ? "excessively nested TypeScript syntax" : error.message,
      };
    } else {
      result = {
        status: "not_run", profile: PROFILE,
        reason: error instanceof ParserUnavailable
          ? error.message : "TypeScript data frontend failed before producing an admission decision",
      };
    }
  }
  process.stdout.write(JSON.stringify(result) + "\n");
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) main();
