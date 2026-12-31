"""Data-only verification of the frozen automatic CLI evidence; no code execution."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def read_pin(path, sha):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError(f"{path.name}: frozen digest mismatch")
    return raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--canonical-dir", type=Path, default=ROOT.parent)
    args = parser.parse_args()
    canonical = args.canonical_dir
    read_pin(canonical / "app_min.py", "da906268fffe4ba021989168d87895c9b09b7418f1983e30449bd43ae7e146cf")
    read_pin(canonical / "LICENSE", "26d6023aa29464b9dd2d6915d5413c0040e622620422bf5c783f9bbbd15b846e")
    gold = read_pin(canonical / "roman-gold-96.jsonl", "46808e2aae204fb8f6247a24fb0e9ae0fa5cd6e3c82c0bbde26578520b21f3bd")
    extra = read_pin(ROOT / "automatic-extra-gold-28.jsonl", "c12886e29b99a90e7123fc9a02b803c3ab9aaac2bdc76c34af235624c31f3e7f")
    if hashlib.sha256(gold + extra).hexdigest() != "006c078024f03885b55914334f7c944dfb48e16f831e20403db96c7898979b64":
        raise ValueError("combined gold mismatch")
    original = list(map(json.loads, gold.splitlines()))
    additional = list(map(json.loads, extra.splitlines()))
    cases = original + additional
    if len(original) != 96 or len(additional) != 28 or len({c["id"] for c in cases}) != 124 or len({tuple(c["argv"]) for c in cases}) != 124:
        raise ValueError("invalid frozen cohort")
    for case in cases:
        args = case["argv"]
        joined = " ".join(args)
        if len(args) > 4 or len(joined) > 64 or any(len(a) > 64 or any(not 32 <= ord(ch) <= 126 for ch in a) for a in args) or (joined.isdigit() and int(joined) > 999999):
            raise ValueError("outside admitted domain")
    manifest = (json.dumps({"schema_version": 1, "cases": [
        {"id": c["id"], "argv": c["argv"], "expected": {key: c[key] for key in ("stdout", "stderr", "exit_code")}}
        for c in original]}, ensure_ascii=True, indent=2) + "\n").encode()
    if hashlib.sha256(manifest).hexdigest() != "c7a4ab68a33b95b87db74cbef5c5d74623b9eb2c7329d3e57958bb94956af387":
        raise ValueError("manifest conversion mismatch")
    read_pin(ROOT / "main.blood", "6cf51e5ea158c1003f297b85acf5750d3ca04ac574e73d007ef6e3f01068a8b4")
    read_pin(ROOT / "package.blood", "21e3d18b0585c61c61ae0e05d059677c60c79d310cdda09e6bef398e0918ae79")
    receipt = json.loads(read_pin(canonical / "automatic-receipt.json", "c5c95ad548167be7a90606a7490c4cd2e66a763bd079e493b253c808469890b8"))
    if receipt["status"] != "verified" or receipt["runtime_isolation_verified"] or receipt["binary_sha256"] != "808feb06fb85e88b08727f4005795c8afff3a7e99ac7b39e459bf7103406ebc3":
        raise ValueError("receipt lineage mismatch")
    manifest_ids = {c["id"] for c in original}
    records = receipt["cases"]
    if len(records) != 96 or {r["id"] for r in records} != manifest_ids or not all(
        r["status"] == "verified" and r["mismatches"] == [] and r["source_executed"] and r["native_executed"] for r in records
    ):
        raise ValueError("receipt case mismatch")
    rows = list(map(json.loads, read_pin(ROOT / "automatic-observations-124.jsonl", "de6209fd8ab7b2619835630437aff0a650dec320df7b92e366a3866fdf2f8405").splitlines()))
    if len(rows) != len(cases):
        raise ValueError("observation count mismatch")
    for row, case in zip(rows, cases, strict=True):
        expected = {"stdout_hex": case["stdout"].encode().hex(), "stderr_hex": case["stderr"].encode().hex(), "exit": case["exit_code"]}
        if row["id"] != case["id"] or row["argv"] != case["argv"] or row["expected"] != expected or row["manifest_case"] != (case["id"] in manifest_ids):
            raise ValueError("observation identity mismatch")
        if row["source"] != {**expected, "match": True} or row["target"] != {**expected, "match": True} or row["source_equals_target"] is not True:
            raise ValueError("observation channels mismatch")
    print("124/124 exact source and native observations; 96 receipt cases plus 28 additional; all archived pins verified.")


if __name__ == "__main__":
    main()
