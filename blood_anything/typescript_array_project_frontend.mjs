/** Neutral syntax for an explicitly bounded TypeScript array-module project.
 *
 * One whole ASCII source module on stdin. The locally pinned TypeScript AST
 * describes syntax; it neither resolves nor executes source, imports, or
 * initializers. "admitted" here means admitted module syntax only. Independent
 * raw-token, project graph, type, resource and ownership proof are required.
 */
import { readSync } from "node:fs";
import { createHash } from "node:crypto";
import { pathToFileURL } from "node:url";

const SCHEMA_VERSION = 1;
const PARSER_VERSION = "6.0.3";
const PROFILE = "typescript/bounded-array-project/v1";
const V2_PROFILE = "typescript/bounded-array-project/v2";
const MAX_SOURCE = 4096;
const MAX_RESPONSE = 65536;
const MAX_DEPTH = 32;
const MAX_NODES = 4096;
const VIRTUAL_FILE = "/source.ts";
const IDENTIFIER = /^[A-Za-z_$][A-Za-z0-9_$]*$/;
const SIBLING_MODULE = /^\.\/[A-Za-z_][A-Za-z0-9_-]*\.ts$/;
const RELATIVE_MODULE = /^(?:\.\/|(?:\.\.\/)+)(?:[A-Za-z0-9_-]+\/)*[A-Za-z_][A-Za-z0-9_-]*\.ts$/;
const FORBIDDEN = new Set((
  "arguments eval await break case catch class const continue debugger default delete " +
  "do else enum export extends false finally for function if implements import in " +
  "instanceof interface let new null package private protected public return static " +
  "super switch this throw true try typeof var void while with yield NaN Infinity undefined"
).split(" "));
const BUILTINS = new Set(["Array", "Set"]);
const TYPE_WORDS = new Set("any asserts bigint boolean infer intrinsic is keyof never number object readonly satisfies string symbol undefined unique unknown void".split(" "));

class UnsupportedSource extends Error {}
class ParserUnavailable extends Error {}

let ts;
try {
  const local = new URL("../node_modules/typescript/lib/typescript.js", import.meta.url);
  const loaded = await import(local.href);
  if (loaded.default?.version === PARSER_VERSION) ts = loaded.default;
} catch {
  // Never fall back to a global parser, npm resolution, or a downloaded tool.
}

function fail(reason) {
  throw new UnsupportedSource(reason);
}

function requireParser() {
  if (!ts) throw new ParserUnavailable("local TypeScript 6.0.3 parser unavailable or version mismatch");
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
  const scanner = ts.createScanner(ts.ScriptTarget.ESNext, false, ts.LanguageVariant.Standard, source);
  for (let kind = scanner.scan(); kind !== ts.SyntaxKind.EndOfFileToken; kind = scanner.scan()) {
    if (kind === ts.SyntaxKind.ShebangTrivia) fail("source directives are unsupported");
    if (kind === ts.SyntaxKind.SingleLineCommentTrivia || kind === ts.SyntaxKind.MultiLineCommentTrivia) {
      const comment = scanner.getTokenText();
      if (/^\/\/\/\s*</.test(comment) ||
          /@ts-(?:check|nocheck|ignore|expect-error)\b/i.test(comment) ||
          /@jsx(?:frag|importsource|runtime)?\b/i.test(comment) ||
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
  // No module discovery, package context, tsconfig, library, plugin, or emit.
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

function name(node, file, binding = false) {
  if (!node || !ts.isIdentifier(node)) fail("expected a plain lexical identifier");
  const text = node.getText(file);
  if (!IDENTIFIER.test(text) || FORBIDDEN.has(text) || (binding && BUILTINS.has(text))) {
    fail("unsupported lexical identifier");
  }
  return neutral("name", node, file, { text });
}

function exactBuiltin(node, expected, file) {
  const n = name(node, file);
  if (n.text !== expected) fail("unsupported builtin expression");
  return n;
}

function importOf(node, file, v2) {
  const clause = node.importClause;
  if (node.modifiers?.length || !clause || clause.isTypeOnly || clause.name ||
      !clause.namedBindings || !ts.isNamedImports(clause.namedBindings) ||
      node.attributes || node.assertClause) {
    fail("only simple named local imports are supported");
  }
  const path = node.moduleSpecifier;
  const pattern = v2 ? RELATIVE_MODULE : SIBLING_MODULE;
  if (!path || !ts.isStringLiteral(path) || !pattern.test(path.text) || (v2 && path.text.length > 255)) {
    fail(v2 ? "import must name a bounded relative TypeScript file" : "import must name an exact sibling TypeScript file");
  }
  const raw = path.getText(file);
  if (raw !== "'" + path.text + "'" && raw !== '"' + path.text + '"') {
    fail("import path escapes are unsupported");
  }
  const elements = clause.namedBindings.elements;
  if (elements.length < 1 || elements.length > 4 || elements.hasTrailingComma) fail("import binding count or trailing comma outside supported limit");
  const bindings = elements.map((element) => {
    if (element.propertyName || element.isTypeOnly) fail("import aliases and type imports are unsupported");
    return name(element.name, file, true);
  });
  return neutral("import", node, file, {
    module: neutral("module-path", path, file, { text: path.text }),
    bindings,
  });
}

function arrayType(node, file, parameter, generic) {
  if (!node) fail("an explicit array annotation is required");
  let array = node;
  const kind = parameter ? "readonly-array" : "array";
  if (parameter) {
    if (!ts.isTypeOperatorNode(node) || node.operator !== ts.SyntaxKind.ReadonlyKeyword) {
      fail("parameter type must be a readonly array");
    }
    array = node.type;
  }
  if (!ts.isArrayTypeNode(array)) fail("expected an array annotation");
  const element = array.elementType;
  let elementType;
  if (generic === null) {
    if (element.kind !== ts.SyntaxKind.NumberKeyword || element.getText(file) !== "number") {
      fail("a concrete array annotation must contain number");
    }
    elementType = neutral("element-type", element, file, { kind: "number", text: "number" });
  } else {
    if (!ts.isTypeReferenceNode(element) || element.typeArguments !== undefined) {
      fail("array element must be its declared type parameter");
    }
    const n = name(element.typeName, file);
    if (n.text !== generic.text) fail("array element must be its declared type parameter");
    elementType = neutral("element-type", element, file, { kind: "name", text: n.text });
  }
  // Refuse alternative spelling, comments inside annotations, and hidden type
  // operators until the independent decoder has an explicit grammar for them.
  const raw = node.getText(file).replace(/[ \t\n]+/g, "");
  const expected = (parameter ? "readonly" : "") + elementType.text + "[]";
  if (raw !== expected) fail("unsupported array annotation spelling");
  return neutral("type", node, file, { kind, element: elementType });
}

function plainParameter(param, allowRest = false) {
  if (param.modifiers?.length || (!allowRest && param.dotDotDotToken) || param.questionToken || param.initializer) {
    fail("parameter modifiers, optional, rest and default arguments are unsupported");
  }
}

function header(node, file, v2) {
  if (!ts.isFunctionDeclaration(node) || !node.body || !ts.isBlock(node.body) || node.asteriskToken) {
    fail("module statements must be simple named functions");
  }
  const modifiers = node.modifiers ?? [];
  if (!(modifiers.length === 0 || (modifiers.length === 1 && modifiers[0].kind === ts.SyntaxKind.ExportKeyword))) {
    fail("unsupported function modifiers");
  }
  let generic = null;
  if (node.typeParameters !== undefined) {
    if (node.typeParameters.length !== 1 || node.typeParameters.hasTrailingComma) fail("expected one plain type parameter");
    const param = node.typeParameters[0];
    if (param.constraint || param.default || param.modifiers?.length) fail("type constraints and defaults are unsupported");
    generic = name(param.name, file, true);
    if (TYPE_WORDS.has(generic.text)) fail("reserved type spelling is not a type parameter");
  }
  if (node.parameters.length < 1 || node.parameters.length > 2 || node.parameters.hasTrailingComma) fail("array function must have one or two parameters without a trailing comma");
  const exported = modifiers.length === 1;
  const params = node.parameters.map((param, i) => {
    const rest = v2 && Boolean(param.dotDotDotToken);
    plainParameter(param, rest);
    if (rest && (!exported || node.parameters.length !== 2 || i !== 1 ||
        param.dotDotDotToken.getText(file) !== "...")) {
      fail("rest parameter must be the final vector of a two-parameter named export");
    }
    const fields = {
      name: name(param.name, file, true),
      type: arrayType(param.type, file, !rest, generic),
    };
    if (v2) fields.rest = rest;
    return neutral("parameter", param, file, fields);
  });
  const symbol = name(node.name, file, true);
  if (exported && symbol.text === "then") fail("export named then is outside the module observation profile");
  let result;
  if (v2 && node.type?.kind === ts.SyntaxKind.BooleanKeyword && node.type.getText(file) === "boolean") {
    if (!exported || params.some(p => p.rest)) fail("boolean result requires an ordinary named export");
    result = neutral("type", node.type, file, { kind: "boolean" });
  } else {
    result = arrayType(node.type, file, false, generic);
  }
  return { node, name: symbol, exported, generic, params, result };
}

function hasOptionalChain(node) {
  return Boolean(node.questionDotToken) || Boolean(node.flags & ts.NodeFlags.OptionalChain);
}

function ordinaryCall(node) {
  if (!node || !ts.isCallExpression(node) || hasOptionalChain(node) || node.typeArguments !== undefined || node.arguments.hasTrailingComma) {
    fail("only ordinary direct calls are supported");
  }
}

function memberCall(node, file) {
  ordinaryCall(node);
  const access = node.expression;
  if (!ts.isPropertyAccessExpression(access) || hasOptionalChain(access)) {
    fail("only direct named member calls are supported");
  }
  return { receiver: access.expression, member: name(access.name, file) };
}

function bodyOf(func, functions, imports, file, v2) {
  // No source binding may shadow another binding or a builtin in this profile.
  const occupied = new Set([...functions.keys(), ...imports]);
  if (func.generic !== null) {
    if (occupied.has(func.generic.text)) fail("type parameter shadows a module binding");
    occupied.add(func.generic.text);
  }
  const params = new Set();
  for (const param of func.params) {
    if (occupied.has(param.name.text)) fail("parameter shadows a module or prior binding");
    occupied.add(param.name.text);
    params.add(param.name.text);
  }
  const calls = new Set();
  let setBinding = null;

  function newSet(node) {
    if (!ts.isNewExpression(node) || node.typeArguments !== undefined ||
        !node.arguments || node.arguments.length !== 1 || node.arguments.hasTrailingComma) {
      fail("expected new Set with one vector argument");
    }
    return neutral("new", node, file, {
      callee: exactBuiltin(node.expression, "Set", file),
      args: [vectorExpression(node.arguments[0])],
    });
  }

  function vectorExpression(node) {
    if (ts.isIdentifier(node)) {
      const ref = name(node, file);
      if (!params.has(ref.text)) fail("vector reference is not a function parameter");
      return ref;
    }
    ordinaryCall(node);
    if (ts.isIdentifier(node.expression)) {
      const callee = name(node.expression, file);
      const local = functions.get(callee.text);
      if (!local && !imports.has(callee.text)) fail("call target is not a declared function or import");
      if (v2 && local && (local.result.kind === "boolean" || local.params.some(p => p.rest))) {
        fail("local calls require ordinary vector signatures");
      }
      if (node.arguments.length < 1 || node.arguments.length > 2 ||
          (local && node.arguments.length !== local.params.length)) fail("invalid direct call arity");
      calls.add(callee.text);
      return neutral("call", node, file, { callee, args: node.arguments.map(vectorExpression) });
    }
    const { receiver, member } = memberCall(node, file);
    if (node.arguments.length !== 1) fail("member call requires exactly one argument");
    if (ts.isIdentifier(receiver) && receiver.getText(file) === "Array" && member.text === "from") {
      return neutral("member-call", node, file, {
        receiver: exactBuiltin(receiver, "Array", file), member, args: [newSet(node.arguments[0])],
      });
    }
    if (member.text === "concat") {
      return neutral("member-call", node, file, {
        receiver: vectorExpression(receiver), member, args: [vectorExpression(node.arguments[0])],
      });
    }
    fail("unsupported vector member call");
  }

  function membership(node, item) {
    if (ts.isPrefixUnaryExpression(node) && node.operator === ts.SyntaxKind.ExclamationToken) {
      return neutral("not", node, file, { value: hasCall(node.operand, item) });
    }
    return hasCall(node, item);
  }

  function hasCall(node, item) {
    const { receiver, member } = memberCall(node, file);
    const set = name(receiver, file);
    if (set.text !== setBinding.text || member.text !== "has" || node.arguments.length !== 1) {
      fail("predicate must test its owned set binding");
    }
    const argument = name(node.arguments[0], file);
    if (argument.text !== item.text) fail("predicate must test its current element");
    return neutral("member-call", node, file, { receiver: set, member, args: [argument] });
  }

  function filterArrow(node) {
    if (!ts.isArrowFunction(node) || node.modifiers?.length ||
        node.typeParameters !== undefined || node.type || node.parameters.length !== 1 || node.parameters.hasTrailingComma) {
      fail("filter requires one plain item arrow parameter");
    }
    const parameter = node.parameters[0];
    plainParameter(parameter);
    if (parameter.type) fail("filter item annotation is unsupported");
    const item = name(parameter.name, file, true);
    if (occupied.has(item.text)) fail("filter item shadows another lexical binding");
    let form = "expr";
    let expression = node.body;
    if (ts.isBlock(expression)) {
      if (expression.statements.length !== 1 || !ts.isReturnStatement(expression.statements[0]) ||
          !expression.statements[0].expression) fail("filter block must return one membership predicate");
      form = "return-block";
      expression = expression.statements[0].expression;
    }
    return neutral("arrow", node, file, { param: item, form, body: membership(expression, item) });
  }

  function filterExpression(node) {
    const { receiver, member } = memberCall(node, file);
    if (member.text !== "filter" || node.arguments.length !== 1) {
      fail("a local set must be consumed by one direct filter");
    }
    return neutral("member-call", node, file, {
      receiver: vectorExpression(receiver), member, args: [filterArrow(node.arguments[0])],
    });
  }

  function lengthComparison(node) {
    if (!ts.isBinaryExpression(node) ||
        node.operatorToken.kind !== ts.SyntaxKind.EqualsEqualsEqualsToken ||
        node.operatorToken.getText(file) !== "===" ||
        !ts.isPropertyAccessExpression(node.left) || hasOptionalChain(node.left) ||
        !ts.isNumericLiteral(node.right) || node.right.getText(file) !== "0") {
      fail("boolean result requires an exact vector.length === 0 expression");
    }
    const member = name(node.left.name, file);
    if (member.text !== "length") fail("boolean result must test the vector length");
    return neutral("length-equal-zero", node, file, {
      receiver: vectorExpression(node.left.expression), member,
      operator: neutral("operator", node.operatorToken, file, { text: "===" }),
      zero: neutral("number", node.right, file, { text: "0" }),
    });
  }

  const statements = func.node.body.statements;
  const boolean = v2 && func.result.kind === "boolean";
  if (boolean && statements.length !== 1) fail("boolean result requires one terminal return");
  if (statements.length < 1 || statements.length > 2 ||
      !ts.isReturnStatement(statements.at(-1)) || !statements.at(-1).expression) {
    fail("function requires an optional set declaration and one terminal return");
  }
  const body = [];
  if (statements.length === 2) {
    const statement = statements[0];
    if (!ts.isVariableStatement(statement) || statement.modifiers?.length ||
        !/^const[ \t\n]/.test(statement.declarationList.getText(file)) ||
        (statement.declarationList.flags & ts.NodeFlags.BlockScoped) !== ts.NodeFlags.Const ||
        statement.declarationList.declarations.length !== 1) {
      fail("expected one unmodified const set declaration");
    }
    const decl = statement.declarationList.declarations[0];
    if (!decl.initializer || decl.type || decl.exclamationToken) fail("set binding requires a plain initializer");
    const symbol = name(decl.name, file, true);
    if (occupied.has(symbol.text)) fail("set binding shadows another lexical binding");
    // Parse the initializer before introducing the Set name, then require its
    // sole use as a direct read-only membership filter. No escape/mutation.
    const init = newSet(decl.initializer);
    occupied.add(symbol.text);
    setBinding = symbol;
    body.push(neutral("const", statement, file, { name: symbol, init }));
  }
  const terminal = statements.at(-1);
  body.push(neutral("return", terminal, file, {
    value: boolean ? lengthComparison(terminal.expression) :
      (setBinding === null ? vectorExpression(terminal.expression) : filterExpression(terminal.expression)),
  }));
  return {
    tree: neutral("function", func.node, file, {
      name: func.name, exported: func.exported, type_parameter: func.generic,
      params: func.params, result: func.result, body,
    }),
    calls,
  };
}

function parseArrayProjectModule(raw, v2) {
  const file = parseTree(sourceText(raw));
  if (file.statements.length < 1 || file.statements.length > 32) fail("module statement count exceeds supported limit");
  const imports = [];
  const imported = new Set();
  const importedPaths = new Set();
  const functions = new Map();
  let exported = null;
  for (const stmt of file.statements) {
    if (ts.isImportDeclaration(stmt) && functions.size === 0) {
      const entry = importOf(stmt, file, v2);
      if (imports.length >= 16) fail("module import count exceeds supported limit");
      if (importedPaths.has(entry.module.text)) fail("duplicate imported module");
      importedPaths.add(entry.module.text);
      for (const binding of entry.bindings) {
        if (imported.has(binding.text)) fail("duplicate imported binding");
        imported.add(binding.text);
      }
      imports.push(entry);
      continue;
    }
    const func = header(stmt, file, v2);
    if (functions.size >= 16) fail("module function count exceeds supported limit");
    if (functions.has(func.name.text) || imported.has(func.name.text)) fail("duplicate function or import binding");
    functions.set(func.name.text, func);
    if (func.exported) {
      if (exported !== null) fail("module must have exactly one named export");
      exported = func.name.text;
    }
  }
  if (exported === null) fail("module must have exactly one named export");
  const trees = new Map();
  for (const [id, func] of functions) trees.set(id, bodyOf(func, functions, imported, file, v2));

  // Local lexical reachability is checked here. Cross-module resolution, call
  // arity, graph cycles and complete project proof belong to the Python gate.
  const active = new Set();
  const complete = new Set();
  const usedImports = new Set();
  function visit(id) {
    if (active.has(id)) fail("recursive local calls are unsupported");
    if (complete.has(id)) return;
    active.add(id);
    for (const next of trees.get(id).calls) {
      if (functions.has(next)) visit(next);
      else usedImports.add(next);
    }
    active.delete(id);
    complete.add(id);
  }
  visit(exported);
  if (complete.size !== functions.size || usedImports.size !== imported.size) {
    fail("all local functions and import bindings must be reachable");
  }
  return { imports, functions: [...trees.values()].map(({ tree }) => tree) };
}

function main(v2 = false) {
  let identity;
  let result;
  const prefix = v2 ? { schema_version: 2, profile: V2_PROFILE } : { schema_version: SCHEMA_VERSION, profile: PROFILE };
  try {
    requireParser();
    const raw = readBoundedSource();
    identity = {
      ...prefix,
      parser_version: PARSER_VERSION,
      source_sha256: createHash("sha256").update(raw).digest("hex"),
      source_bytes: raw.length,
    };
    result = { ...identity, status: "admitted", ...parseArrayProjectModule(raw, v2) };
    if (Buffer.byteLength(JSON.stringify(result), "utf8") + 1 > MAX_RESPONSE) {
      fail("neutral syntax response exceeds supported limit");
    }
  } catch (error) {
    if (identity && (error instanceof UnsupportedSource || error instanceof RangeError)) {
      result = { ...identity, status: "unsupported",
        reason: error instanceof RangeError ? "excessively nested TypeScript syntax" : error.message };
    } else {
      result = { ...prefix, status: "not_run",
        reason: error instanceof ParserUnavailable
          ? error.message : "TypeScript array project frontend failed before producing a syntax decision" };
    }
  }
  process.stdout.write(JSON.stringify(result) + "\n");
}

// Fixed V2 entry; callers cannot select an arbitrary grammar or parser.
export function observeArrayProjectV2() { main(true); }

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) main();
