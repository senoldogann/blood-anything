"""Convert the canonical frozen real-program oracle to the migration manifest."""

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ORACLE_SHA256 = "46808e2aae204fb8f6247a24fb0e9ae0fa5cd6e3c82c0bbde26578520b21f3bd"
MANIFEST_SHA256 = "c7a4ab68a33b95b87db74cbef5c5d74623b9eb2c7329d3e57958bb94956af387"


def prepare_manifest() -> bytes:
    raw = (ROOT / "roman-gold-96.jsonl").read_bytes()
    if hashlib.sha256(raw).hexdigest() != ORACLE_SHA256:
        raise ValueError("canonical frozen oracle digest differs from reviewed input")
    rows = [json.loads(line) for line in raw.splitlines()]
    if len(rows) != 96 or len({row["id"] for row in rows}) != 96 or len({tuple(row["argv"]) for row in rows}) != 96:
        raise ValueError("expected 96 distinct frozen cases")
    cases = []
    for row in rows:
        if set(row) != {"id", "argv", "stdout", "stderr", "exit_code"}:
            raise ValueError("unexpected frozen oracle record")
        argv = row["argv"]
        joined = " ".join(argv)
        if (len(argv) > 4 or len(joined) > 64
                or any(len(arg) > 64 or any(not 32 <= ord(ch) <= 126 for ch in arg) for arg in argv)
                or (joined.isdigit() and int(joined) > 999999)):
            raise ValueError("frozen case is outside the automatic profile domain")
        cases.append({"id": row["id"], "argv": argv,
                      "expected": {name: row[name] for name in ("stdout", "stderr", "exit_code")}})
    manifest = (json.dumps({"schema_version": 1, "cases": cases}, ensure_ascii=True, indent=2) + "\n").encode()
    if hashlib.sha256(manifest).hexdigest() != MANIFEST_SHA256:
        raise ValueError("converted case manifest digest differs from the frozen conversion")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="new, nonexisting manifest file")
    args = parser.parse_args()
    manifest = prepare_manifest()
    with args.out.open("xb") as stream:
        stream.write(manifest)
    print(f"96 cases, SHA-256 {MANIFEST_SHA256}")


if __name__ == "__main__":
    main()
