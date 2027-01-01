"""Re-render the exact reviewed static ABI and check committed artifact bytes."""
import json
from pathlib import Path

from emit import canonical, render_reviewed

HERE = Path(__file__).resolve().parent
REVIEWED = 'bfa03666245d1f3b0524caf44f8958bf145de8eda572d7f179ee3bd99ecb13c2'
ROOTS = [
    'landq.core.settle.Action', 'landq.core.bisect.HalvesOutcome', 'landq.core.model.WindowPolicy',
    'landq.core.model.SettlePolicy', 'landq.core.settle.BatchResult', 'landq.core.settle.QueueFacts',
]


def main() -> None:
    data = json.loads((HERE.parent / 'schema' / 'layout.json').read_bytes())
    text, abi = render_reviewed(data, ROOTS, expected_layout_sha256=REVIEWED)
    for name, calculated in [('layout.blood', text.encode('utf-8')), ('abi.json', canonical(abi))]:
        if (HERE / name).read_bytes() != calculated:
            raise ValueError(f'{name} differs from independently pinned input')
    print(f"PASS static declaration bytes: {len(abi['symbols'])} layouts; {abi['blood_sha256']}; no compiler run")


if __name__ == '__main__':
    main()
