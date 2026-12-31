"""Generate native argv admission for a proved declarative argparse schema.

Exact valid-domain transport only: required decimal positionals, declared
store_true aliases in arbitrary order, and canonical i32 0/1 root flag slots.
The same generic state and trace renderer is used as the owned-state profile.
"""

from .blood_data_emit import _HELPERS, _Type, _quote_ascii
from .blood_state_emit import _STATE_HELPERS, _StateGenerator, _state_functions, _trace_result
from .cli_schema import CliSchema, schema_domains
from .data_ir import I32, I32Binary, Program, check_schema_cli, checked_shape


_SCHEMA_HELPERS = r'''
priv struct ParsedArgs {
    positionals: Vec<i32>,
    flags: Vec<i32>,
}

priv fn find_alias(aliases: [(str,u64)], token: str) -> Option<u64> {
    for entry in aliases {
        if entry.0 == token { return .Some(entry.1) }
    }
    .None
}

priv fn parse_declared(argv: Vec<str>, bounds: [(i32,i32)], aliases: [(str,u64)],
                       flag_count: u64, max_tokens: u64) -> Option<ParsedArgs> fails {std.NotFound} {
    if argv.len() > max_tokens { return .None }
    let positionals: Vec<i32> = []
    let flags: Vec<i32> = []
    for _ in 0..flag_count { flags.push(0i32) }
    for token in argv {
        if find_alias(aliases, token) is .Some(i) {
            // Duplicate aliases for a single store_true destination are
            // idempotent, regardless of location before/after a positional.
            flags.set(i, 1i32)?
        } else {
            if positionals.len() >= bounds.len() { return .None }
            let .Some(value) = parse_arg(token) else { return .None }
            let (lo, hi) = bounds[positionals.len()]
            if value < lo || value > hi { return .None }
            positionals.push(value)
        }
    }
    if positionals.len() != bounds.len() { return .None }
    .Some(ParsedArgs {positionals: move positionals, flags: move flags})
}

priv fn schema_refused() -> u8 needs {std.sys.Stdio} fails {std.sys.IoError} {
    std.sys.Stdio.write_err_bytes("outside declared argparse transport\n")?
    126
}
'''


class _SchemaGenerator(_StateGenerator):
    """Additional proved arithmetic, keeping old state-source emission scoped."""

    def expr(self, node: object, env: tuple[str, ...], types: tuple[_Type, ...], indent: str) -> str:
        if type(node) is I32Binary:
            left = self.expr(node.left, env, types, indent)
            right = self.expr(node.right, env, types, indent)
            # The entire proof has already validated +, -, or *, including
            # every intermediate signed i32 bound on all admitted paths.
            return self.bind(f"({left} {node.op} {right})", I32, indent)
        return super().expr(node, env, types, indent)


def emit_blood_schema(program: Program, schema: CliSchema, positional_domains: tuple[tuple[int, int], ...]) -> str:
    """Revalidate schema, internal canonical domains, and complete trace."""
    internal_domains = schema_domains(schema, positional_domains)
    certificate = check_schema_cli(program, internal_domains)
    shape = checked_shape(program)

    # Every name is a validated literal. Generated root call and table slots
    # are ordinal only: no source identifiers or unchecked aliases enter code.
    bounds = ", ".join(f"({lo}i32, {hi}i32)" for lo, hi in positional_domains)
    aliases = [f"({_quote_ascii(alias)}, {i}u64)"
               for i, flag in enumerate(schema.flags) for alias in flag.aliases]
    n, f = len(schema.positionals), len(schema.flags)
    lines = ["namespace migrant", "",
             f"priv const MAX_OUTPUT_BYTES: u64 = {certificate.max_output_bytes}",
             f"priv const POSITIONAL_BOUNDS: [(i32,i32);{n}] = [{bounds}]",
             f"priv const FLAG_ALIASES: [(str,u64);{len(aliases)}] = [{', '.join(aliases)}]",
             f"priv const FLAG_COUNT: u64 = {f}",
             f"priv const MAX_TOKENS: u64 = {schema.max_tokens}",
             _HELPERS.rstrip(), _STATE_HELPERS.rstrip(), _SCHEMA_HELPERS.rstrip(), "",
             *_state_functions(program, shape, _SchemaGenerator),
             "pub fn main() -> u8 needs {std.sys.Env,std.sys.Stdio} fails {std.sys.IoError} {",
             "    try {",
             "        let .Some(parsed) = parse_declared(std.os.args(), POSITIONAL_BOUNDS,",
             "            FLAG_ALIASES, FLAG_COUNT, MAX_TOKENS)? else { return schema_refused()? }"]
    arguments = [f"parsed.positionals.get({i}u64)?" for i in range(n)]
    arguments += [f"parsed.flags.get({i}u64)?" for i in range(f)]
    lines.extend(_trace_result(f"f{program.root}({', '.join(arguments)})"))
    return "\n".join(lines) + "\n"
