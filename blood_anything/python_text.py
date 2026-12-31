"""Typed lowering of a deliberately small, table-driven ASCII CLI profile.

This frontend recognizes audited control-flow plans, not arbitrary Python:
ordered greedy divmod/repeat, ordered prefix-scan with positive progress, and
an argv-join dispatcher. Names and literal data are independent of any
particular project. All source AST fields must match the admitted grammar.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from enum import Enum

from .evidence import Observation
from .python_argv import validate_argv
from .python_source import I32_MAX, MAX_SOURCE_CHARS, UnsupportedSource

MAX_JOINED_LENGTH = 64
MAX_INPUT_INTEGER = 999999
MAX_OUTPUT_LENGTH = 4096
MAX_TABLE_ENTRIES = 32
MAX_TOKEN_LENGTH = 16
MAX_WEIGHT = 999999
MAX_SEPARATOR_LENGTH = 8
MAX_USAGE_LENGTH = 80


class CaseNormalization(Enum):
    EXACT = "exact"
    ASCII_UPPER = "ascii_upper"


@dataclass(frozen=True, slots=True)
class TableEntry:
    token: str
    weight: int


@dataclass(frozen=True, slots=True)
class GreedyEncode:
    """Ordered positive divmod and token repetition with a length bound."""

    max_output_length: int


@dataclass(frozen=True, slots=True)
class OrderedPrefixDecode:
    """Ordered prefix consumption, never restarting or validating a token table."""

    normalization: CaseNormalization
    max_score: int


@dataclass(frozen=True, slots=True)
class EntryPlan:
    """Join argv, print usage if empty, dispatch digit input to greedy encode."""

    separator: str
    usage_message: str


@dataclass(frozen=True, slots=True)
class TextProgram:
    table: tuple[TableEntry, ...]
    encode: GreedyEncode
    decode: OrderedPrefixDecode
    entry: EntryPlan


# The role names below are placeholders for distinct bindings in each scope.
# Only three explicit constant slots and the literal weights list capture data.
# Unlike a source-text substitution or known-program hash, this checks every
# AST field (including decorators, annotations, parameters, calls and contexts).
_GRAMMAR = '''import sys
_role_global_tokens = "__literal_tokens__".split()
_role_global_weights = []
_role_global_table = list(zip(_role_global_tokens, _role_global_weights))
def _role_global_encode(_role_encode_input):
    _role_encode_output = ""
    for _role_encode_token, _role_encode_weight in _role_global_table:
        _role_encode_count, _role_encode_input = divmod(int(_role_encode_input), _role_encode_weight)
        _role_encode_output += _role_encode_token * _role_encode_count
    return _role_encode_output
def _role_global_decode(_role_decode_input):
    _role_decode_input = _role_decode_input.upper()
    _role_decode_position = _role_decode_score = 0
    for _role_decode_token, _role_decode_weight in _role_global_table:
        _role_decode_length = len(_role_decode_token)
        while _role_decode_input[_role_decode_position:_role_decode_position + _role_decode_length] == _role_decode_token:
            _role_decode_score += _role_decode_weight
            _role_decode_position += _role_decode_length
            if _role_decode_position >= len(_role_decode_input): break
        if _role_decode_position >= len(_role_decode_input): break
    return _role_decode_score
def _role_global_entry():
    _role_entry_joined = "__literal_separator__".join(sys.argv[1:])
    if not _role_entry_joined: return print("__literal_usage__")
    print(_role_global_encode(_role_entry_joined) if _role_entry_joined.isdigit() else _role_global_decode(_role_entry_joined))
if __name__ == "__main__": _role_global_entry()
'''
_UPPER_GRAMMAR = ast.parse(_GRAMMAR, feature_version=(3, 12), type_comments=True)
_EXACT_GRAMMAR = ast.parse(
    _GRAMMAR.replace("    _role_decode_input = _role_decode_input.upper()\n", ""),
    feature_version=(3, 12), type_comments=True,
)
_LITERAL_SLOTS = {
    "__literal_tokens__": "tokens",
    "__literal_separator__": "separator",
    "__literal_usage__": "usage",
}
_RESERVED = {"sys", "print", "int", "len", "list", "zip", "divmod"}


class _Bindings:
    def __init__(self) -> None:
        self.names: dict[str, str] = {}
        self.literals: dict[str, object] = {}

    def bind(self, role: str, actual: object) -> None:
        if (
            type(actual) is not str or not actual.isascii() or not actual.isidentifier()
            or actual in _RESERVED or actual.startswith("__")
        ):
            raise UnsupportedSource("expected an unshadowed ASCII binding")
        prior = self.names.setdefault(role, actual)
        if prior != actual:
            raise UnsupportedSource("source binding does not match the admitted data flow")

    def prove_distinct(self) -> None:
        # Same spelling in different function scopes is safe. Equal bindings
        # within a scope, or locals shadowing a global, are outside this subset.
        scopes: dict[str, list[str]] = {}
        for role, name in self.names.items():
            scope = role.split("_", 3)[2]
            scopes.setdefault(scope, []).append(name)
        global_names = set(scopes["global"])
        for scope, names in scopes.items():
            if len(names) != len(set(names)) or (
                scope != "global" and global_names.intersection(names)
            ):
                raise UnsupportedSource("aliased or shadowed bindings are unsupported")


def _mismatch() -> UnsupportedSource:
    return UnsupportedSource("source does not match the audited table-driven CLI grammar")


def _match_tree(actual: object, pattern: object, bindings: _Bindings) -> None:
    """Match a fixed bounded template; walk no unmatched input subtree."""

    if type(actual) is not type(pattern):
        raise _mismatch()
    if isinstance(pattern, ast.Constant) and type(pattern.value) is str:
        slot = _LITERAL_SLOTS.get(pattern.value)
        if slot is not None:
            if type(actual.value) is not str or actual.kind != pattern.kind:
                raise _mismatch()
            bindings.literals[slot] = actual.value
            return
    if isinstance(pattern, ast.List) and not pattern.elts:
        # The sole empty-list template is the weights literal. It deliberately
        # captures no expressions, starred entries, booleans, or calls.
        if type(actual.ctx) is not ast.Load or not 1 <= len(actual.elts) <= MAX_TABLE_ENTRIES:
            raise _mismatch()
        weights = []
        for element in actual.elts:
            if type(element) is not ast.Constant or type(element.value) is not int:
                raise UnsupportedSource("table weights must be positive integer literals")
            weights.append(element.value)
        bindings.literals["weights"] = tuple(weights)
        return
    if isinstance(pattern, ast.AST):
        binding_field = (
            "id" if isinstance(pattern, ast.Name) else
            "arg" if isinstance(pattern, ast.arg) else
            "name" if isinstance(pattern, ast.FunctionDef) else None
        )
        for field, value in ast.iter_fields(pattern):
            current = getattr(actual, field)
            if field == binding_field and isinstance(value, str) and value.startswith("_role_"):
                bindings.bind(value, current)
            else:
                _match_tree(current, value, bindings)
        return
    if isinstance(pattern, list):
        if len(actual) != len(pattern):
            raise _mismatch()
        for item, expected in zip(actual, pattern, strict=True):
            _match_tree(item, expected, bindings)
        return
    if actual != pattern:
        raise _mismatch()


def _ascii_field(value: object, limit: int, minimum: str = " ") -> bool:
    return type(value) is str and len(value) <= limit and all(minimum <= c <= "~" for c in value)


def _certificates(table: tuple[TableEntry, ...]) -> tuple[int, int]:
    if type(table) is not tuple or not 1 <= len(table) <= MAX_TABLE_ENTRIES:
        raise UnsupportedSource("table must contain 1–32 ordered entries")
    remaining_bound = MAX_INPUT_INTEGER
    output_bound = 0
    for entry in table:
        if (
            type(entry) is not TableEntry or not _ascii_field(entry.token, MAX_TOKEN_LENGTH, "!")
            or not entry.token or type(entry.weight) is not int or not 1 <= entry.weight <= MAX_WEIGHT
        ):
            raise UnsupportedSource("table entries require nonempty bounded ASCII tokens and positive integer weights")
        # Nonnegative divmod: q cannot exceed remaining_bound//weight;
        # the next remainder cannot exceed either old bound or weight-1.
        output_bound += (remaining_bound // entry.weight) * len(entry.token)
        remaining_bound = min(remaining_bound, entry.weight - 1)
    if output_bound > MAX_OUTPUT_LENGTH:
        raise UnsupportedSource("greedy output cannot be proven within the supported size limit")
    # Each successful match consumes at least one ASCII byte. Across the
    # entire ordered walk there can be at most MAX_JOINED_LENGTH successes.
    max_score = MAX_JOINED_LENGTH * max(entry.weight for entry in table)
    if max_score > I32_MAX:
        raise UnsupportedSource("prefix score cannot be proven within signed i32")
    return output_bound, max_score


def validate_text_program(program: TextProgram) -> None:
    """Recheck typed IR and recompute certificates at the emitter boundary."""

    if type(program) is not TextProgram:
        raise UnsupportedSource("invalid text plan")
    output_bound, max_score = _certificates(program.table)
    if (
        type(program.encode) is not GreedyEncode
        or type(program.encode.max_output_length) is not int
        or program.encode.max_output_length != output_bound
        or type(program.decode) is not OrderedPrefixDecode
        or type(program.decode.normalization) is not CaseNormalization
        or type(program.decode.max_score) is not int
        or program.decode.max_score != max_score
    ):
        raise UnsupportedSource("invalid text plan certificates")
    if (
        type(program.entry) is not EntryPlan
        or not _ascii_field(program.entry.separator, MAX_SEPARATOR_LENGTH)
        or not _ascii_field(program.entry.usage_message, MAX_USAGE_LENGTH)
    ):
        raise UnsupportedSource("entry separator and usage must be bounded printable ASCII")


def parse_python_text(source: str) -> TextProgram:
    """Statically recognize the audited plans, without executing Python source."""

    if type(source) is not str or len(source) > MAX_SOURCE_CHARS:
        raise UnsupportedSource("source size exceeds supported limit")
    try:
        module = ast.parse(source, feature_version=(3, 12), type_comments=True)
    except (SyntaxError, UnicodeEncodeError, RecursionError) as error:
        raise UnsupportedSource("invalid or excessively nested Python source") from error
    if len(module.body) != 8 or type(module.body[5]) is not ast.FunctionDef:
        raise _mismatch()
    # The only optional operation is the source's explicit ASCII case-normalize
    # assignment at decode entry. All other nodes are checked identically.
    normalization = (
        CaseNormalization.EXACT if len(module.body[5].body) == 3 else CaseNormalization.ASCII_UPPER
    )
    grammar = _EXACT_GRAMMAR if normalization is CaseNormalization.EXACT else _UPPER_GRAMMAR
    bindings = _Bindings()
    _match_tree(module, grammar, bindings)
    bindings.prove_distinct()
    token_text = bindings.literals["tokens"]
    if not all(c in " \t\r\n\v\f" or "!" <= c <= "~" for c in token_text):
        raise UnsupportedSource("table split requires ASCII tokens and whitespace")
    tokens = token_text.split()
    weights = bindings.literals["weights"]
    if len(tokens) != len(weights):
        raise UnsupportedSource("table zip requires equal literal token and weight counts")
    table = tuple(TableEntry(token, weight) for token, weight in zip(tokens, weights, strict=True))
    output_bound, max_score = _certificates(table)
    program = TextProgram(
        table,
        GreedyEncode(output_bound),
        OrderedPrefixDecode(normalization, max_score),
        EntryPlan(bindings.literals["separator"], bindings.literals["usage"]),
    )
    validate_text_program(program)
    return program


def _joined_input(program: TextProgram, argv: tuple[str, ...]) -> tuple[str, int | None]:
    validate_text_program(program)
    validate_argv(argv)
    joined = program.entry.separator.join(argv)
    if len(joined) > MAX_JOINED_LENGTH:
        raise UnsupportedSource("joined argv exceeds the supported profile")
    # Only ASCII enters this method. Long leading-zero decimals are valid;
    # a numeric guard depends on mathematical value, not digit count.
    decimal = int(joined) if joined.isdigit() else None
    if decimal is not None and decimal > MAX_INPUT_INTEGER:
        raise UnsupportedSource("decimal input exceeds the supported profile")
    return joined, decimal


def validate_text_argv(program: TextProgram, argv: tuple[str, ...]) -> None:
    """Reject outside-domain inputs before either process is executed."""

    _joined_input(program, argv)


def predict_text(program: TextProgram, argv: tuple[str, ...]) -> Observation:
    """Reference plan evaluation, not independent source/native evidence."""

    joined, decimal = _joined_input(program, argv)
    if not joined:
        output = program.entry.usage_message
    elif decimal is not None:
        pieces = []
        remaining = decimal
        for entry in program.table:
            quotient, remaining = divmod(remaining, entry.weight)
            pieces.append(entry.token * quotient)
        output = "".join(pieces)
    else:
        text = joined.upper() if program.decode.normalization is CaseNormalization.ASCII_UPPER else joined
        position = score = 0
        for entry in program.table:
            while text[position:position + len(entry.token)] == entry.token:
                score += entry.weight
                position += len(entry.token)
                if position >= len(text):
                    break
            if position >= len(text):
                break
        output = str(score)
    return Observation((output + "\n").encode("ascii"), b"", 0)
