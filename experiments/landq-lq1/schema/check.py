"""Reproduce the canonical fixture layout, without loading captured source as code."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

from extract import canonical_bytes, extract_schema

HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parent / "fixtures"
PIN = "50a1921b5702da0e5eadf7767ff9c0642e196942"


def fixture_layout() -> bytes:
    provenance = json.loads((FIXTURES / "provenance.json").read_bytes())
    if provenance["commit"] != PIN:
        raise ValueError("fixture commit does not match the reviewed pin")
    sources = {}
    for item in provenance["files"]:
        name = item["path"]
        if not name.startswith("src/"):
            continue
        path = (FIXTURES / "upstream" / name).resolve(strict=True)
        if not path.is_relative_to((FIXTURES / "upstream" / "src").resolve(strict=True)):
            raise ValueError(f"source path escapes fixture root: {name}")
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != item["sha256"] or len(raw) != item["size"]:
            raise ValueError(f"fixture no longer matches pinned source: {name}")
        sources[name] = raw
    return canonical_bytes(extract_schema(sources))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print", action="store_true", dest="emit", help="emit canonical JSON to stdout")
    args = parser.parse_args()
    rendered = fixture_layout()
    if args.emit:
        sys.stdout.buffer.write(rendered)
        return 0
    if rendered != (HERE / "layout.json").read_bytes():
        raise ValueError("checked-in layout does not match the five pinned files")
    print(f"PASS static layout: {len(rendered)} bytes; SHA256 {sha256(rendered).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
