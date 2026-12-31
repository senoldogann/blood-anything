"""Independently verify and summarize complete paired CLI timing sessions."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from math import ceil
from pathlib import Path
import random
from statistics import median

ROOT = Path(__file__).resolve().parent
PINS = {
    'source_sha256': 'da906268fffe4ba021989168d87895c9b09b7418f1983e30449bd43ae7e146cf',
    'target_sha256': '808feb06fb85e88b08727f4005795c8afff3a7e99ac7b39e459bf7103406ebc3',
    'gold_sha256': '46808e2aae204fb8f6247a24fb0e9ae0fa5cd6e3c82c0bbde26578520b21f3bd',
}
CASE_IDS = {
    'decimal-2', 'edge-decimal-forty-two', 'decimal-1587', 'decimal-3999',
    'reverse-upper-9', 'reverse-upper-499', 'reverse-lower-2025', 'reverse-mixed-2911',
    'edge-no-args', 'edge-ignored-trailing', 'edge-multi-argv', 'edge-above-classic',
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_session(session_id: int, manifest: dict, results_dir: Path) -> tuple[dict, list[list[dict]]]:
    raw = (results_dir / f'paired-session-{session_id}.jsonl').read_bytes()
    records = [json.loads(line) for line in raw.splitlines()]
    header, complete = records[0], records[-1]
    assert header['kind'] == 'session' and header['session'] == session_id
    assert header['seed'] == 20261231 + session_id
    assert header['repeats_per_case'] == 30 and header['case_count'] == len(CASE_IDS)
    assert all(header[key] == expected for key, expected in PINS.items())
    assert complete['kind'] == 'completion' and complete['session'] == session_id
    assert all(complete[key] is True for key in ('artifact_hashes_match', 'working_directory_empty', 'all_observations_verified'))
    assert (results_dir / f'paired-session-{session_id}.stderr').read_bytes() == b''
    groups = defaultdict(list)
    warmups = []
    for record in records[1:-1]:
        assert record['kind'] == 'pair' and record['session'] == session_id
        assert record['case_id'] in CASE_IDS and type(record['timed']) is bool
        case = manifest[record['case_id']]
        for lane in ('source', 'target'):
            observation = record[lane]
            assert observation['status'] == 'verified' and observation['wall_ns'] > 0
            assert observation['exit_code'] == case['exit_code']
            assert observation['stdout_sha256'] == digest(case['stdout'].encode())
            assert observation['stderr_sha256'] == digest(case['stderr'].encode())
        if record['timed']:
            groups[record['case_id']].append(record)
        else:
            warmups.append(record)
    assert len(warmups) == 5
    assert groups.keys() == CASE_IDS
    for records in groups.values():
        assert len(records) == 30 and {row['pair'] for row in records} == set(range(30))
        assert Counter(row['order'] for row in records) == {'AB': 15, 'BA': 15}
    evidence = {'session': session_id, 'raw_sha256': digest(raw), 'metadata': header,
                'timed_pairs': sum(map(len, groups.values())), 'warmup_pairs': len(warmups)}
    return evidence, [groups[case_id] for case_id in sorted(groups)]


def stats(groups, rng) -> dict:
    a, b = [], []
    ratios = []
    stratified = []
    for records in groups:
        group_ratios = []
        for record in records:
            src, tgt = record['source']['wall_ns'], record['target']['wall_ns']
            a.append(src)
            b.append(tgt)
            group_ratios.append(src / tgt)
        stratified.append(group_ratios)
        ratios.extend(group_ratios)
    assert a and b
    boot = []
    for _ in range(10_000):
        boot.append(median([sample for group in stratified for sample in rng.choices(group, k=len(group))]))
    boot.sort()
    def p95(seq):
        return sorted(seq)[ceil(.95 * len(seq)) - 1]
    return {'pairs': len(a), 'source_median_ms': median(a)/1e6, 'source_p95_ms': p95(a)/1e6,
            'target_median_ms': median(b)/1e6, 'target_p95_ms': p95(b)/1e6,
            'median_paired_ratio': median(ratios), 'bootstrap_95_percent': [boot[249], boot[9749]],
            'bootstrap_resamples': 10_000, 'bootstrap_scope': 'stratified within fixed case/session groups'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sessions', type=int, nargs='+', choices=range(3))
    parser.add_argument('--results-dir', type=Path, default=ROOT)
    parser.add_argument('--canonical-dir', type=Path, default=ROOT.parent)
    args = parser.parse_args()
    assert len(set(args.sessions)) == len(args.sessions)
    raw_manifest = (args.canonical_dir/'roman-gold-96.jsonl').read_bytes()
    assert digest(raw_manifest) == PINS['gold_sha256']
    manifest = {row['id']: row for line in raw_manifest.splitlines() if (row := json.loads(line))}
    assert len(manifest) == 96
    all_groups = []
    sessions = []
    case_groups = defaultdict(list)
    rng = random.Random(921305)
    for session in sorted(args.sessions):
        evidence, groups = read_session(session, manifest, args.results_dir)
        sessions.append({**evidence, 'stats': stats(groups, rng)})
        for records in groups:
            case_groups[records[0]['case_id']].append(records)
        all_groups.extend(groups)
    case_stats = {case_id: stats(groups, rng) for case_id, groups in sorted(case_groups.items())}
    archived = all(evidence['raw_sha256'] == dict(enumerate(('547d282d3411e8db1e12ee4f9ad15454447cf01fa23b823330cd636658a66fce','3774b9ff02dc6c479de87775a4e0a4e89ab5376eefcbb709613717bac7dc99e4','63f9b6f44f2e537b7d53b7f3b89a273a05726535a36f87494ed733f6c291d7dc')))[evidence['session']] for evidence in sessions)
    if args.results_dir.resolve() == ROOT and not archived:
        raise ValueError('archived timing observations changed')
    cpus = {evidence['metadata']['cpu_affinity_count'] for evidence in sessions}
    output = {'schema_version': 1, 'profile': 'automatically migrated bounded nano-roman CLI process-launch comparison',
              'status': 'verified paired observations', 'all_expected_bytes_and_exit_matched': True,
              'scope': 'automatically generated native artifact for this admitted nano-roman profile; fixed 12 inputs; one shared-cloud hardware class; not compute-only speed or general language speed',
              'cpu_model_observed': 'AMD EPYC 9V74 80-Core Processor' if archived else None, 'available_affinity_cpus': next(iter(cpus)) if len(cpus) == 1 else None,
              'visible_memory_kib': 10206448 if archived else None, 'cpu_quota': None, 'peak_rss': None,
              'sessions': sessions, 'case_stats': case_stats, 'pooled': stats(all_groups, rng),
              'per_case_order': '15 AB / 15 BA per session, pseudorandom order',
              'timing': 'monotonic ns from immediately before process launch through wait and both channel captures, inside already-started common sealed worker; worker setup excluded'}
    print(json.dumps(output,indent=2,sort_keys=True))


if __name__ == '__main__':
    main()
