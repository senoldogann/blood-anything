"""Shared bounded decimal parser emitted into native Blood entry points.

Exactly one to four ASCII digits is the accepted lexical domain. Accumulating
at most four digits keeps every partial value in 0..9999; no parse trap or
language-specific whitespace, sign, underscore or Unicode handling is used.
"""

PARSE_ARG = r'''priv fn parse_arg(raw: str) -> Option<i32> {
    if raw.len() < 1 || raw.len() > 4 { return .None }
    let n: i32 = 0
    for i in 0..raw.len() {
        let c = std.text.byte(raw, i)
        if c < '0' || c > '9' { return .None }
        n = n * 10 + (c - '0').to_i32()
    }
    .Some(n)
}'''
