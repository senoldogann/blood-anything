use blood_anything_rust_frontend::parse_closed_i32;

fn source(expression: &str) -> String {
    format!("fn main() {{ println!(\"{{}}\", {expression}); }}\n")
}

#[test]
fn admitted_arithmetic_and_signed_extrema() {
    for (expression, expected, normalized) in [
        ("6 * (9 - 2)", 42, "(6 * (9 - 2))"),
        ("-2147483648", i32::MIN, "((0 - 2147483647) - 1)"),
        ("-(2147483648i32)", i32::MIN, "((0 - 2147483647) - 1)"),
        ("-((2147483648))", i32::MIN, "((0 - 2147483647) - 1)"),
        ("2147483647i32", i32::MAX, "2147483647"),
        ("(-2147483648i32) * 0", 0, "(((0 - 2147483647) - 1) * 0)"),
        ("(-3i32) * -7", 21, "((0 - 3) * (0 - 7))"),
        ("2+3*4", 14, "(2 + (3 * 4))"),
        ("1 - 2 - 3", -4, "((1 - 2) - 3)"),
        ("0", 0, "0"),
    ] {
        let lowered = parse_closed_i32(source(expression).as_bytes()).unwrap();
        assert_eq!(
            (lowered.value(), lowered.expression()),
            (expected, normalized),
            "{expression}"
        );
    }
}

#[test]
fn comments_trailing_comma_and_protocol_are_deterministic() {
    let input =
        b"// safe comment\nfn main(){ /* nested /* comment */ */ println!(\"{}\", 1i32+2,); }\n";
    let plan = parse_closed_i32(input).unwrap();
    assert_eq!(plan.value(), 3);
    assert_eq!(plan.expression(), "(1 + 2)");
    assert_eq!(
        plan.protocol_line(),
        concat!(
            "{\"schema_version\":1,\"profile\":\"rust/closed-i32-print/v1\",",
            "\"parser_version\":\"syn/2.0.98\",\"value\":3,\"expression\":\"(1 + 2)\"}\n"
        )
    );
}

#[test]
fn reject_unsupported_operators_literals_overflow_and_nested_effects() {
    for expression in [
        "2147483647+1",
        "-(-2147483648i32)",
        "-(2147483647i32+1)",
        "2147483648",
        "3-2147483648",
        "-2147483647-2",
        "-2147483648i32-1",
        "+1",
        "1i32+1i64",
        "1_000",
        "0x2a",
        "1u32",
        "1as i32",
        "1.0",
        "true",
        "1/2",
        "1<<2",
        "(1,2)",
        "{1}",
        "include!(\"example.rs\")",
        "env!(\"ANY\")",
        "unsafe {1}",
        "std::fs::read(\"example\")",
        "1+#[allow(unused)]2",
        "01",
        "!1",
        "1%2",
        "1.wrapping_add(2)",
    ] {
        assert!(
            parse_closed_i32(source(expression).as_bytes()).is_err(),
            "{expression}"
        );
    }
}

#[test]
fn reject_everything_outside_the_single_entry_and_macro_shape() {
    for source in [
        "",
        "fn main() { println!(\"{}\", 1); } fn extra() {}",
        "pub fn main() { println!(\"{}\", 1); }",
        "unsafe fn main() { println!(\"{}\", 1); }",
        "async fn main() { println!(\"{}\", 1); }",
        "fn main() -> () { println!(\"{}\", 1); }",
        "fn main(x:i32) { println!(\"{}\", 1); }",
        "fn main<T>() { println!(\"{}\", 1); }",
        "#![allow(unused)]\nfn main() { println!(\"{}\", 1); }",
        "#[allow(unused)] fn main() { println!(\"{}\", 1); }",
        "fn main() { #![allow(unused)] println!(\"{}\", 1); }",
        "fn main() { #[allow(unused)] println!(\"{}\", 1); }",
        "macro_rules! println { ($($t:tt)*) => { loop {} } } fn main() { println!(\"{}\", 1); }",
        "fn main() { std::println!(\"{}\", 1); }",
        "fn main() { println![\"{}\", 1]; }",
        "fn main() { println!(\"{}\"); }",
        "fn main() { println!(\"{}\", 1, 2); }",
        "fn main() { println!(\"{:?}\", 1); }",
        "fn main() { println!(r\"{}\", 1); }",
        "fn main() { println!(concat!(\"{\", \"}\"), 1); }",
        "fn main() { println!(\"{}\", 1); println!(\"{}\", 2); }",
        "fn main() { println!(\"{}\", 1) }",
        "fn main() { let x=1; println!(\"{}\", x); }",
        "#!/bin/false\nfn main() { println!(\"{}\", 1); }",
        "fn main() { println!(\"{}\", 1); } #",
    ] {
        assert!(parse_closed_i32(source.as_bytes()).is_err(), "{source}");
    }
}

#[test]
fn reject_excessive_source_complexity_before_or_during_ast_lowering() {
    for bytes in [vec![0xff], vec![0], vec![b' '; 4097]] {
        assert!(parse_closed_i32(&bytes).is_err());
    }
    for rejected in [
        source(&format!("1{}", "+1".repeat(64))),
        source(&format!("{}1{}", "(".repeat(33), ")".repeat(33))),
        format!(
            "fn main(){{let x: {}i32{}; println!(\"{{}}\",1);}}",
            "V<".repeat(160),
            ">".repeat(160)
        ),
        format!(
            "fn main(){{{}x(); println!(\"{{}}\",1);}}",
            "x::".repeat(160)
        ),
    ] {
        assert!(parse_closed_i32(rejected.as_bytes()).is_err());
    }
}

#[test]
fn signed_minimum_lowering_respects_normalized_depth_bound() {
    // Rust source unary MIN gains an extra binary level in the neutral IR.
    let admitted = source(&format!("-2147483648{}", " + 0".repeat(29)));
    let plan = parse_closed_i32(admitted.as_bytes()).unwrap();
    assert_eq!(plan.value(), i32::MIN);
    let rejected = source(&format!("-2147483648{}", " + 0".repeat(30)));
    let error = parse_closed_i32(rejected.as_bytes()).unwrap_err();
    assert_eq!(
        error.to_string(),
        "normalized expression nesting exceeds limit"
    );
}
