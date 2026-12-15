#!/usr/bin/env python3
"""DIAVIFIN V5.1 - private synthetic pilot handoff, never production.

Run on the actual private Linux host, with dependencies installed in a venv.
The script does not provision servers, activate SQL roles, change ACLs, publish
ports, or install dependencies. It calls the existing exact-commit procedures.
No database URL, credential, key or raw subprocess output is printed.
"""
import argparse
import json
import os
import re
from pathlib import Path
import stat
import subprocess
import sys
from urllib.parse import parse_qs, urlsplit

class GuardError(ValueError):
    """Only messages authored by this module are safe to display."""


def require(ok, message):
    if not ok:
        raise GuardError(message)


def private_path(path, directory=False):
    require(path.is_absolute() and path == path.resolve(), 'Private canonical path required')
    st = path.stat()
    require(st.st_uid == os.geteuid() and not (stat.S_IMODE(st.st_mode) & 0o077),
            'Private owner and permissions required (0700/0600)')
    require(stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode),
            'Unexpected private file type')
    return path


def checked_checkout(repo, candidate):
    require(re.fullmatch(r"[0-9a-f]{40}", candidate) is not None, "Full Git commit SHA required")
    def git(*args):
        p = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True)
        require(p.returncode == 0, 'Git checkout unavailable')
        return p.stdout.strip()
    require(Path(git('rev-parse', '--show-toplevel')).resolve() == repo,
            'Run with the repository root')
    require(git('rev-parse', 'HEAD') == candidate, 'Checkout does not match the pinned candidate')
    require(not git('status', '--porcelain', '--untracked-files=normal'),
            'Checkout contains modified or untracked files')


def checked_url(raw, host, db, role):
    require(re.fullmatch(r'ep-[a-z0-9-]+(?:[.][a-z0-9-]+)+[.]neon[.]tech', host or '')
            and '-pooler' not in host, 'Explicit direct Neon endpoint required')
    require(re.fullmatch(r'diavifin_test_[a-z0-9_]{1,40}', db or ''), 'Dedicated recipe database required')
    require(re.fullmatch(r'[a-z][a-z0-9_]{0,62}', role or ''), 'Explicit loader role required')
    try:
        u = urlsplit(raw)
        q = parse_qs(u.query, keep_blank_values=True)
        ok = (u.scheme == 'postgresql+psycopg' and u.username == role and bool(u.password)
              and u.hostname == host and u.port in (None, 5432)
              and u.path == '/' + db and not u.fragment
              and q.get('sslmode') == ['verify-full'] and q.get('channel_binding') == ['require']
              and set(q) <= {'sslmode', 'sslrootcert', 'channel_binding'}
              and all(len(v) == 1 for v in q.values()))
    except (ValueError, TypeError):
        ok = False
    require(ok, 'Use the pinned direct Neon recipe endpoint, loader role, database and verified TLS with channel binding')
    return raw


def source_paths(dest):
    private_path(dest, True)
    for name in ('data', 'keys', 'scratch'):
        private_path(dest / name, True)
    source = private_path(dest / 'data' / 'recipe.sqlite3')
    key = private_path(dest / 'keys' / 'archive.key')
    backup = private_path(dest / 'keys' / 'backup.key')
    require(key.stat().st_size == 32 and backup.stat().st_size == 32 and key.read_bytes() != backup.read_bytes(),
            'Original independent 32-byte keys required')
    report = json.loads(private_path(dest / 'report.json').read_text(encoding='utf-8'))
    require(report.get('status') == 'synthetic_source_verified' and report.get('tables') == 19
            and report.get('sessions') == 0 and report.get('neon_written') is False
            and report.get('production_authorized') is False,
            'Synthetic source generation report is not complete')
    return source, key


def child_env(dest, key=None, target=None):
    # Deliberately exclude all ambient database URLs and provider credentials.
    allowed = {'PATH', 'HOME', 'LANG', 'LANGUAGE', 'LC_ALL', 'LC_CTYPE', 'TZ',
               'SSL_CERT_FILE', 'SSL_CERT_DIR', 'VIRTUAL_ENV'}
    env = {k: v for k, v in os.environ.items() if k in allowed}
    env.update(DIAVIFIN_RECIPE_NO_DOTENV='1', DIAVIFIN_SYNTHETIC_PILOT='1',
               DIAVIFIN_DEPLOYMENT_MODE='local', DIAVIFIN_DB_MODE='sqlite',
               DIAVIFIN_CLOUD_MIRROR='0', PYTHONNOUSERSITE='1')
    if key is not None:
        env['DIAVIFIN_ARCHIVE_KEY_FILE'] = str(key)
        env['DIAVIFIN_BACKUP_KEY_FILE'] = str(dest / 'keys' / 'backup.key')
        env['TMPDIR'] = str(dest / 'scratch')
    if target is not None:
        env['DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST'] = '1'
        env['DIAVIFIN_MIGRATION_TARGET_URL'] = target
    return env


def run_module(repo, env, module, *args):
    proc = subprocess.run([sys.executable, '-m', module, *map(str, args)], cwd=repo,
                          env=env, capture_output=True, text=True)
    require(proc.returncode == 0, f'{module}: refused or failed; no automatic retry')
    try:
        result = json.loads(proc.stdout)
    except (ValueError, TypeError):
        raise GuardError(f'{module}: expected a JSON report') from None
    require(isinstance(result, dict) and result.get('production_authorized') is False,
            f'{module}: unexpected scope of report')
    return result


def plan(repo, dest, source, key):
    result = run_module(repo, child_env(dest, key), 'backend.pilot_transfer', '--source', source)
    require(result.get('status') == 'source_verified_only' and len(result.get('tables', {})) == 19
            and result['tables'].get('pilot_sessions') == 0,
            'Source verification failed')
    return result


def preflight(repo, env):
    result = run_module(repo, env, 'backend.pilot_transfer', '--check-target')
    require(result.get('status') == 'empty_target_preflight_passed'
            and result.get('tables_checked') == 19 and result.get('read_only') is True
            and result.get('remote_tls_verified') is True
            and result.get('transfer_executed') is False,
            'Remote target preflight did not pass')
    return result


def reconciliation(repo, env, source):
    result = run_module(repo, env, 'backend.pilot_reconciliation', '--source', source)
    require(result.get('content_parity') is True and result.get('tables_matched') == 19
            and result.get('sessions_empty') is True, 'Post-transfer reconciliation failed')
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage', choices=['prepare', 'check-target', 'transfer', 'reconcile'])
    p.add_argument('--repo', type=Path, default=Path.cwd())
    p.add_argument('--candidate-sha', required=True, help='Full SHA of the reviewed GitHub candidate')
    p.add_argument('--expected-host', help='Independently verified direct Neon recipe endpoint')
    p.add_argument('--expected-database', help='Dedicated diavifin_test_* database')
    p.add_argument('--expected-role', help='Dedicated restricted loader LOGIN')
    p.add_argument('--destination', type=Path, required=True)
    p.add_argument('--confirm-encrypted-volume', action='store_true',
                   help='Operator confirms encrypted private storage and scratch')
    p.add_argument('--approve-transfer', action='store_true',
                   help='Operator confirms exact-SHA CI, restricted loader and cross-database ACL review, '
                        'offline exclusive empty target, source/keys secured, and synthetic transfer approval')
    a = p.parse_args()
    stage = a.stage
    try:
        require(os.name == 'posix' and sys.platform.startswith('linux'), 'Private Linux host required')
        require(os.geteuid() != 0, 'Use a non-root service/operator account')
        require(sys.version_info >= (3, 11) and sys.prefix != sys.base_prefix,
                'Use a Python 3.11+ virtual environment with project dependencies installed')
        require(a.confirm_encrypted_volume, 'Confirm the encrypted private volume before proceeding')
        require(not a.approve_transfer or stage == 'transfer', '--approve-transfer is only for transfer')
        os.umask(0o077)
        repo = a.repo.resolve()
        dest = a.destination
        require(dest.is_absolute() and dest == dest.resolve() and dest != repo and repo not in dest.parents,
                'Destination must be canonical, absolute and outside Git')
        private_path(dest.parent, True)
        checked_checkout(repo, a.candidate_sha)
        if stage == 'prepare':
            require(not dest.exists(), 'Never overwrite a previous source or regenerate its keys')
            result = run_module(repo, child_env(dest), 'tools.v51_prepare_private_recipe',
                                '--synthetic-only', '--destination', dest)
            source, key = source_paths(dest)
            require(result.get('status') == 'synthetic_source_verified', 'Source generation did not pass')
            verify = plan(repo, dest, source, key)
            summary = {'status': 'synthetic_source_verified', 'tables': 19,
                       'source_rows': verify['total_rows'], 'sessions': 0, 'neon_written': False}
        else:
            source, key = source_paths(dest)
            target = checked_url(os.environ.get('DIAVIFIN_MIGRATION_TARGET_URL', ''),
                                 a.expected_host, a.expected_database, a.expected_role)
            env = child_env(dest, key, target)
            if stage == 'check-target':
                plan(repo, dest, source, key)
                preflight(repo, env)
                summary = {'status': 'empty_target_preflight_passed', 'tables': 19, 'neon_written': False}
            elif stage == 'transfer':
                require(a.approve_transfer, 'Explicit synthetic transfer approval required')
                verify = plan(repo, dest, source, key)
                preflight(repo, env)
                result = run_module(repo, env, 'backend.pilot_transfer', '--source', source,
                                    '--apply-synthetic', '--preinstalled-empty')
                require(result.get('status') == 'verified_candidate_committed'
                        and result.get('readback_match') is True and result.get('tables') == verify.get('tables'),
                        'Transfer report unexpected: inspect target; do not retry automatically')
                # A transfer may be committed even if the independent check fails.
                print(json.dumps({'status': 'transfer_committed', 'tables': 19,
                                  'rows': result.get('total_rows'), 'production_authorized': False}), flush=True)
                proof = reconciliation(repo, env, source)
                summary = {'status': 'matched', 'tables_matched': 19, 'sessions_empty': True,
                           'rows': proof.get('target_rows'), 'neon_written': True}
            else:
                proof = reconciliation(repo, env, source)
                summary = {'status': 'matched', 'tables_matched': 19, 'sessions_empty': True,
                           'rows': proof.get('target_rows'), 'neon_written': False}
        summary.update(candidate=a.candidate_sha, production_authorized=False)
        print(json.dumps(summary, indent=2))
        return 0
    except Exception as exc:
        # Never output unexpected exceptions (which could contain credentials).
        detail = str(exc) if isinstance(exc, GuardError) else type(exc).__name__
        if isinstance(exc, json.JSONDecodeError):
            detail = 'Invalid private JSON report'
        print(json.dumps({'status': 'refused_or_failed', 'stage': stage, 'reason': detail,
                          'inspect_target_before_retry': stage in ('transfer', 'reconcile'),
                          'production_authorized': False}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
