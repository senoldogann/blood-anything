"""Emit a native CLI from a validated, bounded greedy/prefix table plan.

The frontend supplies data and a size/progress certificate, not source text or
Blood snippets. Table order and duplicates are significant.
"""

from .python_argv import MAX_ARG_COUNT, MAX_ARG_LENGTH
from .python_text import (
    CaseNormalization, MAX_INPUT_INTEGER, MAX_JOINED_LENGTH, TextProgram,
    validate_text_program,
)


def _literal(value: str, *, newline: bool = False) -> str:
    # The validated plan contains only bounded printable ASCII strings. Blood
    # uses doubled dollars for literal dollars, including before braces/names.
    escaped = value.replace('\\', '\\\\').replace('"', '\\"').replace('$', '$$')
    return '"' + escaped + ('\\n' if newline else '') + '"'


def _table_source(program: TextProgram) -> str:
    entries = ',\n        '.join(
        f'({_literal(entry.token)}, {entry.weight}u64)' for entry in program.table
    )
    return (
        f'priv fn table() -> [(str, u64); {len(program.table)}] {{\n'
        f'    [\n        {entries}\n    ]\n}}\n\n'
    )


def _decode_source(program: TextProgram) -> str:
    if program.decode.normalization is CaseNormalization.ASCII_UPPER:
        normalize = '    let text = std.text.ascii_upper_str(raw)\n'
        text = 'text'
    else:
        normalize = ''
        text = 'raw'
    # For nonempty tokens, a Python clamped slice of exactly token width can
    # equal the token only if that whole token is present. The length guard
    # proves subtraction/addition safe and a successful iteration progresses.
    return f'''priv fn decode(raw: str) -> Option<u64> {{
{normalize}    let position: u64 = 0
    let score: u64 = 0
    for (token, weight) in table() {{
        let width = token.len()
        if width == 0 {{ return .None }}
        while position <= {text}.len() && width <= {text}.len() - position && std.text.matches_at({text}, position, token) {{
            position += width
            score += weight
            if score > MAX_SCORE {{ return .None }}
            if position >= {text}.len() {{ break }}
        }}
        if position >= {text}.len() {{ break }}
    }}
    .Some(score)
}}

'''


# All arithmetic here uses nonnegative integers proved bounded by the profile.
# Numeric input is checked on every digit, including long leading-zero forms.
# Native I/O is limited to the declared process argv and stdout/stderr.
_HELPERS = '''    let length: u64 = 0
    if argv.len() > MAX_ARGS { return .None }
    for i in 0..argv.len() {
        let arg = argv[i]
        if arg.len() > MAX_ARG_LENGTH { return .None }
        for j in 0..arg.len() {
            let byte = std.text.byte(arg, j)
            if byte < 32u8 || byte > 126u8 { return .None }
        }
        if i > 0 { length += separator.len() }
        length += arg.len()
        if length > MAX_JOINED_LENGTH { return .None }
    }
    .Some(std.text.join(argv, separator))
}

priv fn all_digits(s: str) -> bool {
    for i in 0..s.len() {
        let byte = std.text.byte(s, i)
        if byte < '0' || byte > '9' { return false }
    }
    s.len() > 0
}

priv fn decimal_bounded(s: str) -> Option<u64> {
    let n: u64 = 0
    for i in 0..s.len() {
        let byte = std.text.byte(s, i)
        if byte < '0' || byte > '9' { return .None }
        n = n * 10 + (byte - '0').to_u64()
        if n > MAX_INPUT_INTEGER { return .None }
    }
    .Some(n)
}

priv fn encode(n: u64) -> Option<str> {
    let remaining = n
    let output = ""
    for (token, weight) in table() {
        if weight == 0 { return .None }
        let (q, r) = (remaining / weight, remaining % weight)
        let count = token.len() * q
        if output.len() + count > MAX_OUTPUT_LENGTH { return .None }
        output.push(std.text.repeat(token, q))
        remaining = r
    }
    .Some(output)
}

'''

_ENTRY = '''priv fn unsupported() -> u8 needs { std.sys.Stdio } fails { std.sys.IoError } {
    std.sys.Stdio.write_err_bytes("input outside supported profile\\n")?
    126
}

pub fn main() -> u8 needs { std.sys.Env, std.sys.Stdio } fails { std.sys.IoError } {
    let .Some(s) = join_checked(std.os.args()) else { return unsupported()? }
    if s.len() == 0 {
'''

_ENTRY_BODY = '''    } else if all_digits(s) {
        let .Some(n) = decimal_bounded(s) else { return unsupported()? }
        let .Some(output) = encode(n) else { return unsupported()? }
        std.sys.Stdio.write_out("$output\\n")?
    } else {
        let .Some(score) = decode(s) else { return unsupported()? }
        std.sys.Stdio.write_out("$score\\n")?
    }
    0
}
'''


def emit_blood_text(program: TextProgram) -> str:
    """Compile a checked text plan; reject forged or inconsistent certificates."""
    validate_text_program(program)
    limits = (
        'namespace migrant\n\n'
        f'priv const MAX_ARGS: u64 = {MAX_ARG_COUNT}\n'
        f'priv const MAX_ARG_LENGTH: u64 = {MAX_ARG_LENGTH}\n'
        f'priv const MAX_JOINED_LENGTH: u64 = {MAX_JOINED_LENGTH}\n'
        f'priv const MAX_INPUT_INTEGER: u64 = {MAX_INPUT_INTEGER}\n'
        f'priv const MAX_OUTPUT_LENGTH: u64 = {program.encode.max_output_length}\n'
        f'priv const MAX_SCORE: u64 = {program.decode.max_score}\n\n'
    )
    join = (
        'priv fn join_checked(argv: Vec<str>) -> Option<str> {\n'
        f'    let separator = {_literal(program.entry.separator)}\n'
    )
    usage = f'        std.sys.Stdio.write_out({_literal(program.entry.usage_message, newline=True)})?\n'
    return limits + _table_source(program) + join + _HELPERS + _decode_source(program) + _ENTRY + usage + _ENTRY_BODY
