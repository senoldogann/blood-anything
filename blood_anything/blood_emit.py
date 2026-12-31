"""Emit a Blood 0.0.28 standalone program for the closed integer IR."""

import re


_ARITHMETIC_ALPHABET = re.compile(r"[0-9() +*\-]+", re.ASCII)


def emit_blood(expression: str) -> str:
    """Render normalized, i32-checked frontend output, not raw user source.

    Frontends own grammar and range checks. Keep this final alphabet boundary
    so an accidental non-IR expression can never inject target declarations.
    """
    if not _ARITHMETIC_ALPHABET.fullmatch(expression) or not expression.strip():
        raise ValueError("not a closed integer IR expression")
    return (
        "namespace migrant\n\n"
        f"pub fn value() -> i32 {{ {expression} }}\n\n"
        "pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {\n"
        '    std.sys.Stdio.write_out("${value()}\\n")?\n'
        "}\n"
    )
