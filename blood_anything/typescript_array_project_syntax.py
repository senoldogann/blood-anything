"""Independent bounded token and span accounting for array-project parser receipts.

The trusted TypeScript parser returns neutral syntax. For this deliberately
small grammar we reconstruct every node from the exact raw snapshot: the
sidecar cannot omit tokens, redirect bindings, or invent an expression.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
import re
from types import MappingProxyType

from .evidence import Observation
from .frontend import FrontendUnavailable, printable_reason, unique_object_hook
from .python_source import UnsupportedSource

PROFILE = "typescript/bounded-array-project/v1"
PARSER_PIN = "6.0.3"
PROFILE_V2 = "typescript/bounded-array-project/v2"
MAX_SOURCE_BYTES = 4096
MAX_RESPONSE_BYTES = 65536
IDENT = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*", re.ASCII)
MODULE = re.compile(r"\./[A-Za-z_][A-Za-z0-9_-]*\.ts", re.ASCII)
TOKEN = re.compile(rb"""[A-Za-z_$][A-Za-z0-9_$]*|=>|'[^'\\\n]*'|"[^"\\\n]*"|[!<>{}\[\]():.,;=]""")
DIRECTIVE = re.compile(rb"@(?:ts-(?:check|nocheck|ignore|expect-error)|jsx(?:frag|importsource|runtime)?|import)\b|source(?:Mapping)?URL\s*=|^///\s*<", re.I)


def proof(condition, message):
    if not condition:
        raise FrontendUnavailable(message)


def require(condition, message):
    if not condition:
        raise UnsupportedSource(message)


def lex(raw, *, pattern=TOKEN):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_SOURCE_BYTES and
            all(b in (9, 10) or 32 <= b <= 126 for b in raw),
            "array-project source requires bounded ASCII and LF lines")
    i = 0
    tokens = []
    while i < len(raw):
        if raw[i] in (9, 10, 32):
            i += 1
        elif raw.startswith(b"//", i) or raw.startswith(b"/*", i):
            if raw[i + 1] == 47:
                end = raw.find(b"\n", i)
                end = len(raw) if end < 0 else end
            else:
                end = raw.find(b"*/", i + 2)
                proof(end >= 0, "unterminated block comment")
                end += 2
            proof(not DIRECTIVE.search(raw[i:end]), "unsupported source directive")
            i = end
        else:
            token = pattern.match(raw, i)
            proof(token is not None, "unaccounted array-project source byte")
            tokens.append((token.group().decode("ascii"), i, token.end()))
            i = token.end()
    return tokens


class Parser:
    token_pattern = TOKEN

    def __init__(self, raw):
        self.raw = raw
        self.tokens = lex(raw, pattern=self.token_pattern)
        self.i = 0
        self.nodes = 0

    def peek(self):
        return self.tokens[self.i][0] if self.i < len(self.tokens) else ""

    def pop(self, expected):
        proof(expected and self.peek() == expected, "expected " + expected)
        self.i += 1

    def node(self, start, tag, **fields):
        self.nodes += 1
        proof(self.nodes <= 4096, "neutral syntax exceeds node budget")
        return {"tag": tag, "span": [self.tokens[start][1], self.tokens[self.i - 1][2]], **fields}

    def name(self):
        start, word = self.i, self.peek()
        proof(IDENT.fullmatch(word), "expected a plain identifier")
        self.pop(word)
        return self.node(start, "name", text=word)

    def same_line(self):
        return self.i < len(self.tokens) and b"\n" not in self.raw[
            self.tokens[self.i - 1][2]:self.tokens[self.i][1]]

    def end_statement(self):
        if self.peek() == ";":
            self.pop(";")
        else:
            proof(self.peek() in ("}", "") or not self.same_line(), "missing statement boundary")

    def sequence(self, left, right, parse, limit):
        self.pop(left)
        values = []
        while self.peek() != right:
            proof(len(values) < limit, "too many delimited items")
            values.append(parse())
            if self.peek() != ",":
                break
            self.pop(",")
            proof(self.peek() != right, "trailing commas are outside v1")
        self.pop(right)
        return values

    def array_type(self):
        start = self.i
        readonly = self.peek() == "readonly"
        if readonly:
            self.pop("readonly")
        element = self.i
        text = self.name()["text"]
        ty = self.node(element, "element-type", kind="number" if text == "number" else "name", text=text)
        self.pop("[")
        self.pop("]")
        return self.node(start, "type", kind="readonly-array" if readonly else "array", element=ty)

    def parameter(self):
        start = self.i
        name = self.name()
        self.pop(":")
        return self.node(start, "parameter", name=name, type=self.array_type())

    def returned(self):
        start = self.i
        self.pop("return")
        proof(self.same_line(), "line terminator after return changes its value")
        value = self.expression(1)
        self.end_statement()
        return self.node(start, "return", value=value)

    def arrow(self, start, param, depth):
        proof(self.same_line(), "line terminator before arrow")
        self.pop("=>")
        if self.peek() == "{":
            self.pop("{")
            self.pop("return")
            proof(self.same_line(), "line terminator after arrow return changes its value")
            body = self.expression(depth + 1)
            self.end_statement()
            self.pop("}")
            form = "return-block"
        else:
            form, body = "expr", self.expression(depth + 1)
        return self.node(start, "arrow", param=param, form=form, body=body)

    def expression(self, depth):
        proof(depth <= 32, "expression exceeds depth budget")
        start = self.i
        def args():
            return self.sequence("(", ")", lambda: self.expression(depth + 1), 2)
        if self.peek() == "!":
            self.pop("!")
            return self.node(start, "not", value=self.expression(depth + 1))
        if self.peek() == "(":
            self.pop("(")
            param = self.name()
            self.pop(")")
            return self.arrow(start, param, depth)
        if self.peek() == "new":
            self.pop("new")
            first = self.node(start, "new", callee=self.name(), args=args())
        else:
            first = self.name()
            if self.peek() == "=>":
                return self.arrow(start, first, depth)
            if self.peek() == "(":
                first = self.node(start, "call", callee=first, args=args())
        while self.peek() == ".":
            depth += 1
            proof(depth <= 32, "member chain exceeds depth budget")
            self.pop(".")
            first = self.member_suffix(start, first, args)
        return first

    def member_suffix(self, start, receiver, args):
        return self.node(start, "member-call", receiver=receiver, member=self.name(), args=args())

    def result_type(self):
        return self.array_type()

    def module_path(self, text):
        return MODULE.fullmatch(text)

    def function(self):
        start = self.i
        exported = self.peek() == "export"
        if exported:
            self.pop("export")
        self.pop("function")
        name, typ = self.name(), None
        if self.peek() == "<":
            self.pop("<")
            typ = self.name()
            self.pop(">")
        params = self.sequence("(", ")", self.parameter, 2)
        self.pop(":")
        result = self.result_type()
        self.pop("{")
        body = []
        if self.peek() == "const":
            ix = self.i
            self.pop("const")
            local = self.name()
            self.pop("=")
            init = self.expression(1)
            self.end_statement()
            body.append(self.node(ix, "const", name=local, init=init))
        body.append(self.returned())
        self.pop("}")
        return self.node(start, "function", name=name, exported=exported, type_parameter=typ,
                         params=params, result=result, body=body)

    def imported(self):
        start = self.i
        self.pop("import")
        bindings = self.sequence("{", "}", self.name, 16)
        self.pop("from")
        ix, literal = self.i, self.peek()
        proof(len(literal) >= 3 and literal[0] in "'\"" and literal[-1] == literal[0]
              and self.module_path(literal[1:-1]), "expected an exact sibling .ts module specifier")
        self.pop(literal)
        module = self.node(ix, "module-path", text=literal[1:-1])
        self.end_statement()
        return self.node(start, "import", module=module, bindings=bindings)


MODULE_V2 = re.compile(r"(?:\./|(?:\.\./)+)(?:[A-Za-z0-9_-]+/)*[A-Za-z_][A-Za-z0-9_-]*\.ts", re.ASCII)
TOKEN_V2 = re.compile(rb"""[A-Za-z_$][A-Za-z0-9_$]*|=>|===|\.\.\.|0|'[^'\\\n]*'|"[^"\\\n]*"|[!<>{}\[\]():.,;=]""")


class ParserV2(Parser):
    """The additional raw grammar only exists in the explicit v2 gate."""

    token_pattern = TOKEN_V2

    def module_path(self, text):
        return len(text) <= 255 and MODULE_V2.fullmatch(text)

    def parameter(self):
        start = self.i
        rest = self.peek() == "..."
        if rest:
            self.pop("...")
        name = self.name()
        self.pop(":")
        return self.node(start, "parameter", name=name, type=self.array_type(), rest=rest)

    def array_type(self):
        node = super().array_type()
        raw = self.raw[slice(*node["span"])]
        expected = ("readonly" if node["kind"] == "readonly-array" else "") + node["element"]["text"] + "[]"
        proof(re.sub(rb"[ \t\n]+", b"", raw) == expected.encode("ascii"),
              "unsupported array annotation spelling")
        return node

    def function(self):
        node = super().function()
        for stmt in node["body"]:
            if stmt["tag"] == "const":
                start = stmt["span"][0]
                proof(self.raw[start + 5:start + 6] in (b" ", b"\t", b"\n"),
                      "const declaration requires whitespace after keyword")
        return node

    def result_type(self):
        if self.peek() == "boolean":
            start = self.i
            self.pop("boolean")
            return self.node(start, "type", kind="boolean")
        return super().result_type()

    def member_suffix(self, start, receiver, args):
        member = self.name()
        if member["text"] == "length" and self.peek() == "===":
            operator_at = self.i
            self.pop("===")
            operator = self.node(operator_at, "operator", text="===")
            zero_at = self.i
            self.pop("0")
            zero = self.node(zero_at, "number", text="0")
            return self.node(start, "length-equal-zero", receiver=receiver, member=member,
                             operator=operator, zero=zero)
        return self.node(start, "member-call", receiver=receiver, member=member, args=args())


def _records(raw, parser_type=Parser):
    parser = parser_type(raw)
    imports, functions = [], []
    while parser.peek() == "import":
        proof(len(imports) < 16, "module exceeds import budget")
        imports.append(parser.imported())
    while parser.peek():
        proof(len(functions) < 16, "module exceeds function budget")
        functions.append(parser.function())
    return imports, functions


def _freeze(value, depth=1):
    if type(value) is dict:
        proof(depth <= 32, "neutral syntax exceeds depth budget")
        return MappingProxyType({key: _freeze(val, depth + 1) for key, val in value.items()})
    if type(value) is list:
        return tuple(_freeze(val, depth) for val in value)
    return value


@dataclass(frozen=True, slots=True)
class ModuleSyntax:
    digest: str
    imports: tuple
    functions: tuple


def _constant(_):
    raise FrontendUnavailable("non-finite JSON value in array-project reply")


def _decode_module_response(observation, raw, profile, schema_version, parser_type):
    """Check process framing, byte identity and every admitted syntax span."""
    proof(type(observation) is Observation and observation.error is None
          and type(observation.exit_code) is int and observation.exit_code == 0
          and type(observation.stderr) is bytes and not observation.stderr
          and type(observation.stdout) is bytes, "TypeScript array parser did not run cleanly")
    output = observation.stdout
    proof(2 <= len(output) <= MAX_RESPONSE_BYTES and output.startswith(b"{")
          and output.endswith(b"}\n") and b"\r" not in output and output.count(b"\n") == 1,
          "invalid array-project reply framing")
    try:
        data = json.loads(output.decode("ascii"), object_pairs_hook=unique_object_hook("duplicate array-project key"),
                          parse_constant=_constant)
    except (UnicodeError, ValueError, RecursionError) as error:
        raise FrontendUnavailable("invalid array-project JSON") from error
    proof(type(data) is dict and data.get("profile") == profile
          and type(data.get("schema_version")) is int and data["schema_version"] == schema_version, "wrong array-project schema")
    base = {"schema_version", "status", "profile"}
    if data.get("status") == "not_run" and set(data) == base | {"reason"}:
        raise FrontendUnavailable(printable_reason(data, "invalid parser diagnostic"))
    proof(type(raw) is bytes and len(raw) <= MAX_SOURCE_BYTES, "invalid captured source")
    digest = sha256(raw).hexdigest()
    proof(data.get("parser_version") == PARSER_PIN and type(data.get("source_bytes")) is int
          and data["source_bytes"] == len(raw) and data.get("source_sha256") == digest, "wrong parser or snapshot")
    base |= {"parser_version", "source_sha256", "source_bytes"}
    if data.get("status") == "unsupported" and set(data) == base | {"reason"}:
        raise UnsupportedSource(printable_reason(data, "invalid parser diagnostic"))
    proof(data.get("status") == "admitted" and set(data) == base | {"imports", "functions"},
          "invalid array-project envelope")
    imports, funcs = _records(raw, parser_type)
    # Exact JSON comparison distinguishes malformed bool/int/float spans and flags.
    try:
        def key(tree):
            return json.dumps(tree, sort_keys=True, separators=(",", ":"), allow_nan=False)
        proof(key([data["imports"], data["functions"]]) == key([imports, funcs]),
              "TypeScript syntax or span disagrees with source snapshot")
    except (ValueError, RecursionError) as error:
        raise FrontendUnavailable("invalid neutral syntax") from error
    return ModuleSyntax(digest, _freeze(imports), _freeze(funcs))


def decode_ts_array_module_response(observation, raw):
    """Check the unchanged v1 parser protocol and raw source snapshot."""
    return _decode_module_response(observation, raw, PROFILE, 1, Parser)


def decode_ts_array_module_response_v2(observation, raw):
    """Check v2 only; never reinterpret an admitted v1 record."""
    return _decode_module_response(observation, raw, PROFILE_V2, 2, ParserV2)
