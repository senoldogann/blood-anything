//! Bounded stdin/stdout protocol adapter for the trusted parser sidecar.
use std::fmt;
use std::io::{self, Read, Write};
use std::process::ExitCode;

use blood_anything_rust_frontend::{parse_closed_i32, MAX_SOURCE_BYTES};

const VERSION: &str = concat!(
    "blood-anything-rust-frontend ",
    env!("CARGO_PKG_VERSION"),
    " (syn 2.0.98)\n"
);

fn failure(message: impl fmt::Display, code: u8) -> ExitCode {
    match writeln!(io::stderr().lock(), "{message}") {
        Ok(()) => ExitCode::from(code),
        Err(_) => ExitCode::FAILURE,
    }
}

fn respond(message: &str) -> ExitCode {
    match io::stdout().lock().write_all(message.as_bytes()) {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => failure(format_args!("parser output write failed: {error}"), 1),
    }
}

fn main() -> ExitCode {
    let mut args = std::env::args_os().skip(1);
    match (args.next(), args.next()) {
        (None, None) => {}
        (Some(argument), None) if argument == "--version" => return respond(VERSION),
        _ => return failure("usage: blood-anything-rust-frontend [--version]", 64),
    }
    let mut source = Vec::new();
    if let Err(error) = io::stdin()
        .lock()
        .take((MAX_SOURCE_BYTES + 1) as u64)
        .read_to_end(&mut source)
    {
        return failure(format_args!("parser source read failed: {error}"), 1);
    }
    match parse_closed_i32(&source) {
        Ok(lowered) => respond(&lowered.protocol_line()),
        Err(reason) => failure(format_args!("unsupported: {reason}"), 2),
    }
}
