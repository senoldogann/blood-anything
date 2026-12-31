use std::io::Write;
use std::process::{Command, Output, Stdio};

fn invoke(arguments: &[&str], input: &[u8]) -> Output {
    let mut child = Command::new(env!("CARGO_BIN_EXE_blood-anything-rust-frontend"))
        .args(arguments)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child.stdin.take().unwrap().write_all(input).unwrap();
    child.wait_with_output().unwrap()
}

#[test]
fn exact_version_and_protocol_output() {
    let version = invoke(&["--version"], b"");
    assert!(version.status.success());
    assert_eq!(
        version.stdout,
        b"blood-anything-rust-frontend 0.1.0 (syn 2.0.98)\n"
    );
    assert!(version.stderr.is_empty());

    let parsed = invoke(&[], b"fn main(){println!(\"{}\", -2147483648i32);}");
    assert!(parsed.status.success());
    assert!(parsed.stderr.is_empty());
    assert_eq!(
        parsed.stdout,
        concat!(
            "{\"schema_version\":1,\"profile\":\"rust/closed-i32-print/v1\",",
            "\"parser_version\":\"syn/2.0.98\",\"value\":-2147483648,",
            "\"expression\":\"((0 - 2147483647) - 1)\"}\n"
        )
        .as_bytes()
    );
}

#[test]
fn rejections_and_bad_invocation_have_no_protocol_output() {
    let rejected = invoke(&[], b"fn main(){println!(\"{}\", 2147483647+1);}");
    assert_eq!(rejected.status.code(), Some(2));
    assert!(rejected.stdout.is_empty());
    assert_eq!(
        rejected.stderr,
        b"unsupported: integer intermediate overflows signed i32\n"
    );

    let extra = invoke(&["source.rs"], b"");
    assert_eq!(extra.status.code(), Some(64));
    assert!(extra.stdout.is_empty());
    assert!(extra.stderr.starts_with(b"usage:"));
}

#[test]
fn oversized_stdin_is_bounded_and_rejected() {
    let oversized = invoke(&[], &vec![b' '; 5000]);
    assert_eq!(oversized.status.code(), Some(2));
    assert!(oversized.stdout.is_empty());
    assert_eq!(
        oversized.stderr,
        b"unsupported: source outside bounded ASCII domain\n"
    );
}
