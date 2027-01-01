/** Describe a bounded static TypeScript re-export barrel without resolving it.
 *
 * The pinned parser supplies syntax only. A separate raw-byte verifier and
 * package planner must recheck the complete receipt before using any route.
 * This module never loads, emits, typechecks or executes the captured source.
 */
import { readSync } from "node:fs";
import { createHash } from "node:crypto";
import { pathToFileURL } from "node:url";

const PROFILE = "typescript/package-surface/v1";
const SCHEMA_VERSION = 1;
const PARSER_PIN = "6.0.3";
const MAX_SOURCE = 16384;
const MAX_RESPONSE = 65536;
const MAX_STATEMENTS = 128;
const MAX_BINDINGS = 16;
const VIRTUAL_FILE = "/barrel.ts";
const IDENT = /^[A-Za-z_$][A-Za-z0-9_$]*$/;
const RESERVED = new Set(["type", "as", "default"]);
const RELATIVE = /^(?:\.\/|(?:\.\.\/)+)(?:[A-Za-z0-9_-]+\/)*[A-Za-z_][A-Za-z0-9_-]*\.ts$/;

class UnsupportedSource extends Error {}
class ParserUnavailable extends Error {}

let ts;
try {
  const local = new URL("../node_modules/typescript/lib/typescript.js", import.meta.url);
  const loaded = await import(local.href);
  if (loaded.default?.version === PARSER_PIN) ts = loaded.default;
} catch {
  // No global npm resolution, automatic installer or network lookup.
}

function fail(reason) { throw new UnsupportedSource(reason); }

function readSource() {
  const buffer = Buffer.alloc(MAX_SOURCE + 1);
  let length = 0;
  while (length < buffer.length) {
    const n = readSync(0, buffer, length, buffer.length - length, null);
    if (!n) break;
    length += n;
  }
  if (length > MAX_SOURCE) throw new ParserUnavailable("barrel source byte size exceeds supported limit");
  return buffer.subarray(0, length);
}

function decodeSource(raw) {
  if (raw.length < 1 || raw.length > MAX_SOURCE) fail("barrel must contain 1 to 16384 UTF8 bytes");
  let source;
  try {
    source = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(raw);
  } catch {
    fail("barrel source must be strict UTF8");
  }
  // Reject other ECMAScript line terminators even inside comments: a byte
  // lexer that assumed LF could otherwise skip source after U+2028/U+2029.
  if (/[\u0000\r\u2028\u2029\uFEFF]/u.test(source) ||
      !Buffer.from(source, "utf8").equals(raw)) {
    fail("barrel source requires exact UTF8 with LF lines and no BOM");
  }
  return source;
}

function checkTrivia(source) {
  let invalid = false;
  const scanner = ts.createScanner(ts.ScriptTarget.ESNext, false, ts.LanguageVariant.Standard,
    source, () => { invalid = true; });
  for (let kind = scanner.scan(); kind !== ts.SyntaxKind.EndOfFileToken; kind = scanner.scan()) {
    if (invalid) fail("invalid barrel lexical syntax");
    const text = scanner.getTokenText();
    if (kind === ts.SyntaxKind.SingleLineCommentTrivia || kind === ts.SyntaxKind.MultiLineCommentTrivia) {
      if (/^\/\/\/\s*</.test(text) ||
          /@(?:ts-(?:check|nocheck|ignore|expect-error)|jsx(?:frag|importsource|runtime)?|import)\b/i.test(text) ||
          /(?:sourceMappingURL|sourceURL)\s*=/i.test(text)) {
        fail("source directives are unsupported");
      }
    } else if (kind === ts.SyntaxKind.WhitespaceTrivia || kind === ts.SyntaxKind.NewLineTrivia) {
      if (/[^ \t\n]/u.test(text)) fail("barrel whitespace must be ASCII space, tab or LF");
    } else if (kind === ts.SyntaxKind.ShebangTrivia || kind === ts.SyntaxKind.ConflictMarkerTrivia) {
      fail("source directives are unsupported");
    } else if (/[^\x20-\x7e]/u.test(text)) {
      fail("barrel syntax tokens must be ASCII");
    }
  }
  if (invalid) fail("invalid barrel lexical syntax");
}

function byteOffsets(source, byteLength) {
  // TS positions are UTF16 code-unit offsets. Only actual scalar boundaries
  // get entries; a surrogate midpoint must never map to a replacement byte.
  const table = new Array(source.length + 1);
  let units = 0, bytes = 0;
  table[0] = 0;
  for (const scalar of source) {
    units += scalar.length;
    bytes += Buffer.byteLength(scalar, "utf8");
    table[units] = bytes;
  }
  if (units !== source.length || bytes !== byteLength) fail("inconsistent UTF8 source mapping");
  return (position) => {
    if (!Number.isInteger(position) || position < 0 ||
        position > source.length || table[position] === undefined) {
      fail("invalid UTF8 byte span boundary");
    }
    return table[position];
  };
}

function neutral(tag, syntax, file, offset, fields) {
  const start = offset(syntax.getStart(file));
  const end = offset(syntax.end);
  if (start >= end) fail("invalid or empty barrel syntax span");
  return { tag, span: [start, end], ...fields };
}

function name(node, file, offset) {
  if (!node || !ts.isIdentifier(node)) fail("expected a plain named reexport identifier");
  const text = node.getText(file);
  if (!IDENT.test(text) || RESERVED.has(text)) fail("unsupported or ambiguous reexport name");
  return neutral("name", node, file, offset, { text });
}

function modulePath(node, file, offset) {
  if (!node || !ts.isStringLiteral(node) || node.text.length > 255 || !RELATIVE.test(node.text)) {
    fail("reexport must name a bounded lexical relative TypeScript file");
  }
  const raw = node.getText(file);
  if (raw !== "'" + node.text + "'" && raw !== '"' + node.text + '"') fail("reexport path escapes are unsupported");
  return neutral("module-path", node, file, offset, { text: node.text });
}

function statement(node, file, offset) {
  if (!ts.isExportDeclaration(node) || node.modifiers?.length || node.attributes || node.assertClause) {
    fail("barrel must contain only simple named or star reexports");
  }
  if (node.getLastToken(file)?.kind !== ts.SyntaxKind.SemicolonToken || !node.getText(file).endsWith(";")) {
    fail("barrel reexport requires an explicit semicolon");
  }
  const module = modulePath(node.moduleSpecifier, file, offset);
  const clause = node.exportClause;
  if (!clause) {
    if (node.isTypeOnly) fail("type-only star reexports are unsupported");
    return neutral("star-reexport", node, file, offset, { module });
  }
  if (!ts.isNamedExports(clause)) fail("namespace reexports are unsupported");
  const elements = clause.elements;
  if (elements.length < 1 || elements.length > MAX_BINDINGS || elements.hasTrailingComma) {
    fail("named reexport binding count or trailing comma outside supported limit");
  }
  const type_only = Boolean(node.isTypeOnly);
  const bindings = elements.map(element => {
    const spec_type_only = Boolean(element.isTypeOnly);
    if (type_only && spec_type_only) fail("redundant type-only reexport markers are unsupported");
    const publicName = name(element.name, file, offset);
    const source = element.propertyName ? name(element.propertyName, file, offset) : publicName;
    return neutral("export-binding", element, file, offset, {
      source, public: publicName, type_only: spec_type_only,
    });
  });
  return neutral("named-reexport", node, file, offset, { module, type_only, bindings });
}

function parse(raw) {
  const source = decodeSource(raw);
  checkTrivia(source);
  const offset = byteOffsets(source, raw.length);
  const file = ts.createSourceFile(VIRTUAL_FILE, source, ts.ScriptTarget.ESNext, true, ts.ScriptKind.TS);
  // No createProgram, resolver, language service, typecheck or emit.
  if (file.parseDiagnostics?.length) fail("invalid TypeScript barrel syntax");
  if (file.referencedFiles.length || file.typeReferenceDirectives.length ||
      file.libReferenceDirectives.length || file.amdDependencies.length ||
      file.hasNoDefaultLib || file.moduleName || file.checkJsDirective ||
      file.commentDirectives?.length || file.pragmas?.size) {
    fail("source directives are unsupported");
  }
  if (file.statements.length < 1 || file.statements.length > MAX_STATEMENTS) {
    fail("barrel statement count outside supported limit");
  }
  // Any unsupported statement aborts the complete barrel observation.
  return file.statements.map(node => statement(node, file, offset));
}

function main() {
  let identity;
  let result;
  const prefix = { schema_version: SCHEMA_VERSION, profile: PROFILE };
  try {
    if (!ts) throw new ParserUnavailable("local TypeScript 6.0.3 parser unavailable or version mismatch");
    const raw = readSource();
    identity = { ...prefix, parser_version: PARSER_PIN, source_bytes: raw.length,
      source_sha256: createHash("sha256").update(raw).digest("hex") };
    result = { ...identity, status: "admitted", statements: parse(raw) };
    if (Buffer.byteLength(JSON.stringify(result), "utf8") + 1 > MAX_RESPONSE) {
      fail("neutral syntax response exceeds supported limit");
    }
  } catch (error) {
    if (identity && (error instanceof UnsupportedSource || error instanceof RangeError)) {
      result = { ...identity, status: "unsupported",
        reason: error instanceof RangeError ? "excessively nested barrel syntax" : error.message };
    } else {
      result = { ...prefix, status: "not_run",
        reason: error instanceof ParserUnavailable
          ? error.message : "TypeScript package-surface frontend failed before producing a syntax decision" };
    }
  }
  process.stdout.write(JSON.stringify(result) + "\n");
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) main();
