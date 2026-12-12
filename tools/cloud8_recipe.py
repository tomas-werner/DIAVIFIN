"""Shard and consolidate synthetic PostgreSQL recipes without cloud secrets.
Evidence is structural and scoped to the same build/CI commit, not an attestation
of production readiness. Each shard runs an explicit isolated Docker or native PostgreSQL runner.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.release import RELEASE, RECIPE_VERSION
from tools.recipe_postgres_rc301 import PROFILES, run, steps_complete, runner_major

SHARD_COUNT = 7


def shards():
    """Deterministic distribution; put longer migration chains in separate lots."""
    groups = [[] for _ in range(SHARD_COUNT)]
    weights = [0] * SHARD_COUNT
    order = {name: i for i, name in enumerate(PROFILES)}
    for name in sorted(PROFILES, key=lambda n: (-len(PROFILES[n][1]), order[n])):
        i = min(range(SHARD_COUNT), key=lambda j: (weights[j], len(groups[j]), j))
        groups[i].append(name)
        weights[i] += len(PROFILES[name][1]) + 3
    return [sorted(group, key=order.__getitem__) for group in groups]


def validate_commit(commit):
    if not isinstance(commit, str) or not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('Full source commit required.')
    return commit


def check_report(report, index, commit, *, major=16):
    """Require actual execution flags, exact profile list and physical readback."""
    expected = shards()[index]
    if not isinstance(report, dict) or major not in (16,18):
        return False
    try:
        if runner_major(report.get('runner','docker'))!=major:return False
    except ValueError:return False
    return (report.get('version') == RECIPE_VERSION and report.get('build') == RELEASE
            and report.get('source_commit') == commit and report.get('shard_index') == index
            and report.get('shard_count') == SHARD_COUNT
            and report.get('scope') == 'synthetic_disposable_postgresql'
            and report.get('profiles_requested') == expected
            and report.get('profiles_passed') == expected
            and report.get('postgresql_attempted') is True
            and report.get('postgresql_connected') is True
            and report.get('cleanup_passed') is True
            and report.get('status') == 'passed'
            and report.get('production_authorized') is False
            and report.get('production_cutover') is False
            and steps_complete(report, expected))


def aggregate(reports, commit, *, major=16):
    if major not in (16,18):raise ValueError('Unsupported PostgreSQL major')
    commit = validate_commit(commit)
    by_index = {}
    malformed = 0
    for report in reports:
        if not isinstance(report, dict) or type(report.get('shard_index')) is not int or not 0 <= report['shard_index'] < SHARD_COUNT:
            malformed += 1
            continue
        by_index.setdefault(report['shard_index'], []).append(report)
    results = []
    verified = set()
    for index, profiles in enumerate(shards()):
        candidates = by_index.get(index, [])
        if not candidates:
            status = 'missing'
        elif len(candidates) != 1:
            status = 'duplicate'
        elif not check_report(candidates[0], index, commit, major=major):
            status = 'invalid_or_incomplete'
        else:
            status = 'verified_report'
            verified.update(profiles)
        results.append({'index': index, 'status': status, 'profiles': profiles})
    complete = not malformed and len(verified) == len(PROFILES) and all(r['status'] == 'verified_report' for r in results)
    return {'build': RELEASE, 'version': RECIPE_VERSION, 'source_commit': commit,
            'scope': 'consolidated_synthetic_recipe_reports', 'postgresql_major':major, 'profiles_expected': len(PROFILES),
            'profiles_verified': [p for p in PROFILES if p in verified], 'shards': results,
            'malformed_reports': malformed, 'status': 'complete_reports' if complete else 'blocked_or_incomplete',
            'all_profiles_passed': complete, 'production_authorized': False, 'production_cutover': False,
            'note': 'Structural validation of same-commit reports; not independent execution or production certification.'}


def read_reports(directory):
    directory = Path(directory)
    if not directory.is_dir():
        return []
    result = []
    for p in sorted(directory.rglob('cloud8-shard-*.json')):
        try:
            if p.is_symlink() or not p.is_file() or p.stat().st_size > 2_000_000:
                raise ValueError('Invalid report file')
            result.append(json.loads(p.read_text(encoding='utf-8')))
        except (OSError, ValueError):
            result.append(None)
    return result


def write_report(path, data):
    with Path(path).open('x', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write('\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    plan = sub.add_parser('plan')
    run_parser = sub.add_parser('run')
    run_parser.add_argument('--shard', type=int, required=True, choices=range(SHARD_COUNT))
    run_parser.add_argument('--commit', required=True)
    run_parser.add_argument('--report', type=Path, required=True)
    run_parser.add_argument('--timeout', type=int, default=600)
    run_parser.add_argument('--execute', action='store_true')
    run_parser.add_argument('--runner', choices=('docker','native','native18'),default='docker')
    merge = sub.add_parser('merge')
    merge.add_argument('--postgres-major', type=int, choices=(16,18), default=16)
    merge.add_argument('--reports', type=Path, required=True)
    merge.add_argument('--commit', required=True)
    merge.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'plan':
        print(json.dumps({'build': RELEASE, 'shards': shards(), 'production_authorized': False}, indent=2))
        return 0
    if args.report.exists():
        parser.error('Choose a new report file.')
    try:
        commit = validate_commit(args.commit)
        # CI must use the exact checked-out commit. Do not trust a caller override.
        if os.getenv('GITHUB_ACTIONS') == 'true' and os.getenv('GITHUB_SHA') != commit:
            raise ValueError('CI commit mismatch')
        if args.command == 'run':
            if not 60 <= args.timeout <= 1800:
                raise ValueError('Invalid timeout')
            report = run(shards()[args.shard], args.execute, args.timeout,runner=args.runner)
            report.update(shard_index=args.shard, shard_count=SHARD_COUNT, source_commit=commit)
            success = report['status'] == 'plan_only' or check_report(report, args.shard, commit, major=runner_major(args.runner))
        else:
            report = aggregate(read_reports(args.reports), commit, major=args.postgres_major)
            success = report['all_profiles_passed']
        write_report(args.report, report)
        print(report['status'], '| production_authorized=false')
        return 0 if success else 1
    except (OSError, ValueError) as exc:
        print(type(exc).__name__, file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
