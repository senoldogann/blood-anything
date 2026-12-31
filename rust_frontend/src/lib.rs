//! Syntax-only lowering for a bounded, single-file Rust CLI profile.
//!
//! This library never expands macros, compiles, or executes source input. The
//! caller must separately compile the same admitted bytes with trusted rustc
//! and compare source, target, and independent expected observations.
use std::fmt;

use syn::parse::{Parse, ParseStream};
use syn::{
    BinOp, Expr, Item, Lit, LitInt, LitStr, MacroDelimiter, ReturnType, Stmt, Token, UnOp,
    Visibility,
};

pub const PROFILE: &str = "rust/closed-i32-print/v1";
pub const PARSER_VERSION: &str = "syn/2.0.98";
pub const MAX_SOURCE_BYTES: usize = 4096;
const MAX_DEPTH: usize = 32;
const MAX_PUNCTUATION: usize = 96;

type Outcome<T> = Result<T, Rejection>;

/// Checked i32 result and canonical arithmetic IR. Fields are private so only
/// the parser can construct a protocol expression.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Lowered {
    value: i32,
    expression: String,
    normalized_depth: usize,
}

impl Lowered {
    fn checked(value: i32, expression: String, normalized_depth: usize) -> Outcome<Self> {
        if normalized_depth > MAX_DEPTH {
            return Err(Rejection("normalized expression nesting exceeds limit"));
        }
        Ok(Self {
            value,
            expression,
            normalized_depth,
        })
    }

    pub fn value(&self) -> i32 {
        self.value
    }

    pub fn expression(&self) -> &str {
        &self.expression
    }

    /// The expression contains only decimal digits, arithmetic operators,
    /// spaces and parentheses by construction. No raw source text enters the
    /// JSON string, so it needs no general-purpose escaping or serializer.
    pub fn protocol_line(&self) -> String {
        format!(
            concat!(
                "{{\"schema_version\":1,\"profile\":\"{}\",",
                "\"parser_version\":\"{}\",\"value\":{},\"expression\":\"{}\"}}\n"
            ),
            PROFILE, PARSER_VERSION, self.value, self.expression
        )
    }
}

/// A deterministic, bounded profile rejection. The message never includes
/// arbitrary input or compiler diagnostics.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Rejection(&'static str);

impl fmt::Display for Rejection {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str(self.0)
    }
}

impl std::error::Error for Rejection {}

struct PrintArgs {
    format: LitStr,
    expression: Expr,
}

impl Parse for PrintArgs {
    fn parse(input: ParseStream<'_>) -> syn::Result<Self> {
        let format = input.parse()?;
        input.parse::<Token![,]>()?;
        let expression = input.parse()?;
        if input.peek(Token![,]) {
            input.parse::<Token![,]>()?;
        }
        Ok(Self { format, expression })
    }
}

fn magnitude(literal: &LitInt) -> Outcome<u64> {
    let suffix = literal.suffix();
    if !(suffix.is_empty() || suffix == "i32") {
        return Err(Rejection("only i32 literals are supported"));
    }
    let spelling = literal.token().to_string();
    let digits = spelling
        .strip_suffix(suffix)
        .ok_or(Rejection("invalid literal"))?;
    if digits.is_empty()
        || digits.len() > 10
        || !digits.bytes().all(|byte| byte.is_ascii_digit())
        || (digits.len() > 1 && digits.starts_with('0'))
    {
        return Err(Rejection("only canonical decimal literals are supported"));
    }
    digits
        .parse()
        .map_err(|_| Rejection("integer magnitude out of range"))
}

// Rust's signed-minimum exception applies only to a literal immediately under
// unary minus, including parentheses around that literal. It does not permit
// negating the result of an already negative expression.
fn is_min_magnitude(expression: &Expr, depth: usize) -> Outcome<bool> {
    if depth > MAX_DEPTH {
        return Err(Rejection("expression nesting exceeds limit"));
    }
    match expression {
        Expr::Paren(node) if node.attrs.is_empty() => is_min_magnitude(&node.expr, depth + 1),
        Expr::Lit(node) if node.attrs.is_empty() => match &node.lit {
            Lit::Int(literal) => Ok(magnitude(literal)? == 2147483648),
            _ => Ok(false),
        },
        _ => Ok(false),
    }
}

fn lower(expression: &Expr, depth: usize) -> Outcome<Lowered> {
    if depth > MAX_DEPTH {
        return Err(Rejection("expression nesting exceeds limit"));
    }
    match expression {
        Expr::Paren(node) if node.attrs.is_empty() => lower(&node.expr, depth + 1),
        Expr::Lit(node) if node.attrs.is_empty() => {
            let Lit::Int(literal) = &node.lit else {
                return Err(Rejection("only integer literals are supported"));
            };
            let value = i32::try_from(magnitude(literal)?)
                .map_err(|_| Rejection("integer literal outside i32"))?;
            Lowered::checked(value, value.to_string(), 1)
        }
        Expr::Unary(node) if node.attrs.is_empty() && matches!(node.op, UnOp::Neg(_)) => {
            if is_min_magnitude(&node.expr, depth + 1)? {
                // The positive magnitude is outside i32. Lower to two safe
                // arithmetic operations instead of emitting it as a literal.
                return Lowered::checked(i32::MIN, "((0 - 2147483647) - 1)".to_owned(), 3);
            }
            let operand = lower(&node.expr, depth + 1)?;
            let value = operand
                .value
                .checked_neg()
                .ok_or(Rejection("negation overflows signed i32"))?;
            Lowered::checked(
                value,
                format!("(0 - {})", operand.expression),
                1 + operand.normalized_depth,
            )
        }
        Expr::Binary(node) if node.attrs.is_empty() => {
            let left = lower(&node.left, depth + 1)?;
            let right = lower(&node.right, depth + 1)?;
            let (value, operator) = match node.op {
                BinOp::Add(_) => (left.value.checked_add(right.value), "+"),
                BinOp::Sub(_) => (left.value.checked_sub(right.value), "-"),
                BinOp::Mul(_) => (left.value.checked_mul(right.value), "*"),
                _ => return Err(Rejection("unsupported arithmetic operator")),
            };
            Lowered::checked(
                value.ok_or(Rejection("integer intermediate overflows signed i32"))?,
                format!("({} {operator} {})", left.expression, right.expression),
                1 + left.normalized_depth.max(right.normalized_depth),
            )
        }
        _ => Err(Rejection("unsupported expression node or attribute")),
    }
}

/// Accept exactly one unqualified, attribute-free `fn main()` whose single
/// statement is `println!("{}", expression);`. The optional macro trailing
/// comma is allowed. All expressions are statically checked i32 arithmetic.
pub fn parse_closed_i32(source: &[u8]) -> Outcome<Lowered> {
    if source.len() > MAX_SOURCE_BYTES
        || !source
            .iter()
            .all(|byte| matches!(byte, b'\n' | b'\r' | b'\t' | 32..=126))
    {
        return Err(Rejection("source outside bounded ASCII domain"));
    }
    // Bound the general parser before invoking it, including unsupported Rust
    // types, paths and macro token nesting. Counting punctuation even in comments
    // deliberately rejects some otherwise valid but overly complex inputs.
    if source
        .iter()
        .filter(|byte| byte.is_ascii_punctuation())
        .count()
        > MAX_PUNCTUATION
    {
        return Err(Rejection("source complexity exceeds limit"));
    }
    let text = std::str::from_utf8(source).map_err(|_| Rejection("invalid source encoding"))?;
    let file = syn::parse_file(text).map_err(|_| Rejection("invalid Rust syntax"))?;
    if file.shebang.is_some() || !file.attrs.is_empty() || file.items.len() != 1 {
        return Err(Rejection("expected one attribute-free main function"));
    }
    let Item::Fn(function) = &file.items[0] else {
        return Err(Rejection("expected a main function"));
    };
    let signature = &function.sig;
    if !function.attrs.is_empty()
        || !matches!(function.vis, Visibility::Inherited)
        || signature.ident != "main"
        || signature.constness.is_some()
        || signature.asyncness.is_some()
        || signature.unsafety.is_some()
        || signature.abi.is_some()
        || signature.generics.lt_token.is_some()
        || !signature.generics.params.is_empty()
        || signature.generics.where_clause.is_some()
        || !signature.inputs.is_empty()
        || signature.variadic.is_some()
        || !matches!(signature.output, ReturnType::Default)
    {
        return Err(Rejection(
            "only fn main() with empty signature is supported",
        ));
    }
    let [Stmt::Macro(statement)] = function.block.stmts.as_slice() else {
        return Err(Rejection("expected one println macro statement"));
    };
    if !statement.attrs.is_empty()
        || statement.semi_token.is_none()
        || !statement.mac.path.is_ident("println")
        || !matches!(statement.mac.delimiter, MacroDelimiter::Paren(_))
    {
        return Err(Rejection(
            "expected unqualified println! with parentheses and semicolon",
        ));
    }
    // parse2 requires the entire macro token stream to be consumed.
    let arguments: PrintArgs = syn::parse2(statement.mac.tokens.clone())
        .map_err(|_| Rejection("invalid println argument profile"))?;
    if !arguments.format.suffix().is_empty()
        || arguments.format.token().to_string() != "\"{}\""
        || arguments.format.value() != "{}"
    {
        return Err(Rejection("expected the exact format literal \"{}\""));
    }
    lower(&arguments.expression, 1)
}
