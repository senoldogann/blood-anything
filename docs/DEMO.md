# Reproduce the nano-roman migration

Use this demo to distinguish a **fresh 96-case verification** from a **recheck
of the published 124-case record**. The first builds and runs a new native
binary; the second reads data and does not execute either implementation.

## 1. Build and verify the actual CLI

Run the following Bash block from the repository root, in a disposable
environment with [the pinned toolchain](TOOLCHAIN.md) already configured.
Use only the reviewed [source fixture](../benchmarks/nano-roman/app_min.py),
not an arbitrary downloaded project. The work directory is new; no file in
the checkout is replaced.

```bash
set -euo pipefail
: "${BLOOD_ROOT:?Configure the pinned trusted Blood toolchain first}"
work="$(mktemp -d)"
python3 benchmarks/nano-roman/prepare_automatic_cases.py --out "$work/cases.json"
python3 -m blood_anything migrate benchmarks/nano-roman/app_min.py \
  --profile python/ordered-ascii-table-cli/v1 --cases "$work/cases.json" \
  --out "$work/native" --blood "$BLOOD_ROOT/blood"
python3 - "$work/native/receipt.json" <<'PYRECEIPT'
import json
import sys
from pathlib import Path

receipt = json.loads(Path(sys.argv[1]).read_bytes())
cases = receipt["cases"]
if not (
    receipt["status"] == "verified" and receipt["case_count"] == len(cases) == 96
    and all(case["status"] == "verified" and case["source_executed"]
            and case["native_executed"] and case["mismatches"] == []
            for case in cases)
):
    raise SystemExit("Expected 96 matching original/native cases in the fresh receipt")
print("Confirmed 96/96 original/native cases")
print("Isolation certified by CLI:", receipt["runtime_isolation_verified"])
PYRECEIPT
"$work/native/migrant" 1587
"$work/native/migrant" MmCmXi
```

The two native results are `MDLXXXVII` and `2911`. The current CLI receipt
reports `False` for certified runtime isolation. Inspect `$work/native/main.blood`
to see the generated algorithm. A new build may have a different hash from
the one used for the published timing.

## 2. Recheck the published evidence without running the programs

```sh
python3.13 -I -S -B benchmarks/nano-roman/automatic/verify_automatic_evidence.py
```

The [archived observations](../benchmarks/nano-roman/automatic/README.md)
contain 96 manifest and 28 additional cases against an independent oracle.
They describe **one exact automatically generated artifact**. The published
1,080 timing pairs used 12 inputs across three sessions and include process
startup. Rechecking the archive does not create new performance measurements.
For an actual timing rerun, follow the restricted worker and artifact requirements
in the linked benchmark, rather than timing this demo.
