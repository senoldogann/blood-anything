"""Supported data-only timing verification entry; preserve frozen verifiers.

The earlier published scripts are historical, digest-pinned artifacts. Their
assertions must not be stripped by Python optimization. Only the two exact
reviewed verifier snapshots can execute here; arguments identify data, not code.
"""

import argparse
import hashlib
import os
from pathlib import Path
import stat
import sys

ROOT = Path(__file__).resolve().parent
VERIFIERS = {
    "manual": (ROOT / "summarize_roman_timing.py",
               "0bdb4f74d7464de9e1a5c1e208641487136019f4b50d1cf326debb9cc28191b6"),
    "automatic": (ROOT / "automatic" / "summarize_roman_timing.py",
                  "0e4bd5474fa4c307d5faa3d0bd04440bcf80243717fb67fcc297dae993e90d82"),
}
MAX_VERIFIER_BYTES = 65536


def reviewed_verifier(variant):
    path, digest = VERIFIERS[variant]
    if path.is_symlink():
        raise ValueError("historical verifier must not be a symlink")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0))
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("historical verifier must be a regular file")
        raw = stream.read(MAX_VERIFIER_BYTES + 1)
    if len(raw) > MAX_VERIFIER_BYTES or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("historical verifier digest mismatch")
    return path, raw


def main(argv=None):
    if sys.flags.optimize != 0:
        print("Python optimization (-O/-OO) is unsupported for timing verification", file=sys.stderr)
        return 2
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("variant", choices=VERIFIERS)
    parser.add_argument("sessions", type=int, nargs="+", choices=range(3))
    parser.add_argument("--results-dir", type=Path)
    parser.add_argument("--canonical-dir", type=Path, help="automatic variant only")
    args = parser.parse_args(argv)
    if len(set(args.sessions)) != len(args.sessions):
        parser.error("duplicate requested session")
    if args.variant == "manual" and args.canonical_dir is not None:
        parser.error("--canonical-dir is supported only with automatic")
    previous_argv = sys.argv
    try:
        path, raw = reviewed_verifier(args.variant)
        forwarded = [str(path), *map(str, args.sessions)]
        if args.results_dir is not None:
            forwarded += ["--results-dir", str(args.results_dir)]
        if args.canonical_dir is not None:
            forwarded += ["--canonical-dir", str(args.canonical_dir)]
        sys.argv = forwarded
        # Execute exactly the captured, hash-verified repository script bytes.
        # Do not import from an argument-selected path or reopen the script.
        # Keep its recorded summary math and all original checks unchanged.
        code = compile(raw, str(path), "exec", dont_inherit=True, optimize=0)
        exec(code, {"__name__": "__main__", "__file__": str(path)})
    except (AssertionError, OSError, ValueError, TypeError, KeyError, IndexError, ArithmeticError) as error:
        detail = str(error) or "historical record validation failed"
        print(f"Timing evidence verification failed: {detail}", file=sys.stderr)
        return 1
    finally:
        sys.argv = previous_argv
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
