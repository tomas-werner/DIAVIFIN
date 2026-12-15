#!/usr/bin/env python3
"""Read-only Linux host preflight for the V5.1 synthetic recipe.
Infrastructure runs as a non-root operator; layout metadata runs separately
as an authorised administrator. No secrets read, installation or deployment.
"""
import argparse
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

VOLUME = Path('/srv/diavifin-private')
ENV_FILE = Path('/etc/diavifin-private/neon.env')
SERVICE_UID = 10001
SOCKET = Path('/var/run/docker.sock')
DOCKER = ['docker', '--host', 'unix:///var/run/docker.sock']


def command(args, timeout=8):
    try:
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(('GIT_', 'DOCKER_'))}
        env.update(LC_ALL='C', GIT_OPTIONAL_LOCKS='0', GIT_TERMINAL_PROMPT='0')
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           check=False, env=env)
        return p.returncode == 0, p.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return False, ''


def private_metadata(path, uid, *, directory=False, size=None):
    """Check only metadata; never open a credential, key or certificate."""
    try:
        if not path.is_absolute() or path.resolve(strict=True) != path:
            return False
        st = path.lstat()
        kind = stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)
        if not kind or st.st_uid != uid or st.st_mode & 0o077:
            return False
        if not directory and (st.st_nlink != 1 or st.st_size == 0):
            return False
        return size is None or st.st_size == size
    except (OSError, RuntimeError):
        return False


def add(checks, name, ok, reason, blocking=True):
    checks.append({'check': name, 'status': 'PASS' if ok else ('BLOCKED' if blocking else 'REVIEW'),
                   'note': reason})


def report(sha, stage, checks, pending):
    return {'candidate_sha': sha if re.fullmatch(r'[0-9a-f]{40}', sha) else None,
            'scope': 'read_only_host_preflight', 'stage': stage,
            'status': 'ready_for_operator_review' if all(c['status'] != 'BLOCKED' for c in checks) else 'blocked',
            'checks': checks, 'external_gates_not_verified': pending,
            'production_authorized': False, 'deployment_executed': False}


def inspect(repo, sha, volume, encrypted):
    checks = []
    def check(name, ok, reason, blocking=True):
        add(checks, name, ok, reason, blocking)

    linux = sys.platform.startswith('linux')
    native_linux = linux and 'microsoft' not in platform.release().lower()
    non_root = hasattr(os, 'geteuid') and os.geteuid() != 0
    check('linux', native_linux, 'Native Linux Engine host; WSL/Desktop/PaaS unsupported by this profile.')
    check('non_root', non_root, 'Use an authorised operator; Docker access itself is privileged.')
    check('python', sys.version_info >= (3, 11), 'Python 3.11 or newer required.')
    # Do not invoke a daemon or Git from an unsupported/root execution context.
    if not native_linux or not non_root or sys.version_info < (3, 11):
        return report(sha, 'infrastructure', checks, ['Re-run in the required operator context'])
    check('cpu', (os.cpu_count() or 0) >= 2, 'Starting point: >=2 logical CPUs, not a capacity certification.', False)
    mem = 0
    try:
        mem = int(next(l.split()[1] for l in Path('/proc/meminfo').read_text().splitlines() if l.startswith('MemTotal:'))) * 1024
    except (OSError, ValueError, StopIteration, IndexError):
        pass
    check('memory', mem >= 3.5 * 1024**3, 'Recommended starting size: 4 GiB; confirm actual workload.', False)
    root = volume
    while not root.exists() and root != root.parent:
        root = root.parent
    try:
        free = shutil.disk_usage(root).free
    except OSError:
        free = 0
    check('compose_volume_path', volume == VOLUME, 'Pinned Compose profile uses /srv/diavifin-private.')
    check('volume_present', volume.is_absolute() and volume.is_dir() and volume.resolve() == volume,
          'Canonical private volume must exist before preparation.')
    check('disk_space', free >= 20 * 1024**3, 'At least 20 GiB free recommended; size by backups and workload.', False)
    check('encrypted_volume_attestation', encrypted, 'Operator attestation; encryption is not independently verified.')
    check('git_available', shutil.which('git') is not None, 'Use an authenticated Git clone, not a ZIP.')
    valid_sha = re.fullmatch(r'[0-9a-f]{40}', sha) is not None
    check('candidate_sha_format', valid_sha, 'Full approved candidate SHA required.')
    git = ['git', '--no-optional-locks', '-c', 'core.fsmonitor=false', '-c', 'core.untrackedCache=false', '-C', str(repo)]
    ok, top = command(git + ['rev-parse', '--show-toplevel'])
    check('checkout_root', ok and top == str(repo), 'Supply the actual Git checkout root.')
    ok, actual = command(git + ['rev-parse', 'HEAD']) if valid_sha else (False, '')
    check('candidate_checkout', ok and actual == sha, 'Checkout must equal the independently approved SHA.')
    ok, status = command(git + ['status', '--porcelain', '--untracked-files=normal'])
    check('clean_checkout', ok and not status, 'Keep credentials and non-ignored untracked files outside Git.')
    check('compose_file', (repo / 'compose.neon-private.yaml').is_file(), 'Use the private Compose profile.')
    docker_cli = shutil.which('docker') is not None
    check('docker_cli', docker_cli, 'Supported Docker Engine required.')
    overrides = any(os.environ.get(k) for k in ('DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_CONFIG', 'DOCKER_TLS', 'DOCKER_TLS_VERIFY', 'DOCKER_CERT_PATH'))
    ok, context = command(['docker', 'context', 'show']) if docker_cli and not overrides else (False, '')
    ctx_ok, endpoint = command(['docker', 'context', 'inspect', 'default', '--format', '{{.Endpoints.docker.Host}}']) if ok and context == 'default' else (False, '')
    try:
        local_socket = stat.S_ISSOCK(SOCKET.stat().st_mode)
    except OSError:
        local_socket = False
    local = not overrides and ok and context == 'default' and ctx_ok and endpoint == 'unix:///var/run/docker.sock' and local_socket
    check('docker_local_context', local, 'Default context, native Unix socket and no inherited Docker overrides required.')
    ok, server = command(DOCKER + ['info', '--format', '{{json .OSType}}\n{{json .OperatingSystem}}\n{{json .SecurityOptions}}']) if local else (False, '')
    try:
        os_type, operating_system, security = (json.loads(line) for line in server.splitlines()) if ok else ('', '', [])
        compatible = (os_type == 'linux' and 'desktop' not in operating_system.lower()
                      and not any('rootless' in x.lower() or 'userns' in x.lower() for x in (security or [])))
    except (ValueError, TypeError, AttributeError):
        compatible = False
    check('docker_linux_engine', local and compatible, 'Native Linux Engine, unremapped UID, no rootless/Desktop profile.')
    ok, _ = command(DOCKER + ['compose', 'version']) if local and compatible else (False, '')
    check('docker_compose', ok, 'Docker Compose plugin required.')
    ok, out = command(['ss', '-H', '-ltn'])
    occupied = set()
    if ok:
        for line in out.splitlines():
            cols = line.split()
            if len(cols) < 4:
                ok = False
                break
            match = re.search(r':(8080|8443)$', cols[3])
            if match:
                occupied.add(int(match.group(1)))
    check('ports_available', ok and not occupied, 'Ports 8080/8443 must be free; never expose them publicly.')
    return report(sha, 'infrastructure', checks, [
        'Exact-SHA CI reception complete', 'Authorised private SSH/VPN reachability',
        'Firewall and native host network verified (a local socket can still proxy)',
        'Encryption and original key custody verified', 'Separate prepared-layout metadata check',
        'Approved synthetic transfer, role isolation and reconciliation',
        'TLS certificate and backend.private_neon_host --check passed'])


def inspect_layout(sha, volume, encrypted, operator_uid):
    checks = []
    add(checks, 'administrator', sys.platform.startswith('linux') and os.geteuid() == 0,
        'Authorised administrator metadata-only check; never run the application as root.')
    add(checks, 'operator_uid', isinstance(operator_uid, int) and operator_uid > 0,
        'Explicit non-root operator UID required for the environment file owner.')
    add(checks, 'candidate_sha_format', re.fullmatch(r'[0-9a-f]{40}', sha) is not None,
        'SHA is a label here; infrastructure check verifies the actual checkout.')
    add(checks, 'compose_volume_path', volume == VOLUME, 'Pinned Compose volume path required.')
    add(checks, 'encrypted_volume_attestation', encrypted, 'Operator attestation only.')
    if all(c['status'] == 'PASS' for c in checks):
        for name in ('data', 'scratch', 'keys', 'tls'):
            add(checks, 'private_dir_' + name, private_metadata(volume / name, SERVICE_UID, directory=True),
                'Canonical service-owned private directory.')
        for name, folder, size in (('archive.key', 'keys', 32), ('backup.key', 'keys', 32),
                                   ('server.pem', 'tls', None), ('server.key', 'tls', None), ('ca.pem', 'tls', None)):
            add(checks, 'private_file_' + name, private_metadata(volume / folder / name, SERVICE_UID, size=size),
                'Canonical, non-hardlinked, service-owned private file; contents not read.')
        add(checks, 'private_env_file', private_metadata(ENV_FILE, operator_uid),
            'External private environment file owned by the authorised Docker operator; contents not read.')
    return report(sha, 'prepared_layout', checks, [
        'Separate infrastructure check for this SHA', 'Verified encrypted volume and original key custody',
        'Key distinctness and certificate validity', 'Neon credentials, schema and application preflight'])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repo', type=Path, help='Clean authenticated Git clone (infrastructure mode)')
    p.add_argument('--candidate-sha', required=True, help='Independently approved full Git SHA')
    p.add_argument('--volume', type=Path, default=VOLUME)
    p.add_argument('--confirm-encrypted-volume', action='store_true', help='Attestation only; no encryption proof')
    p.add_argument('--check-prepared-layout', action='store_true', help='Administrator metadata-only mode; no Docker/Git calls')
    p.add_argument('--operator-uid', type=int, help='Non-root environment-file owner, layout mode only')
    a = p.parse_args()
    if a.check_prepared_layout:
        if a.repo is not None or a.operator_uid is None or a.operator_uid <= 0:
            p.error('Layout mode requires --operator-uid > 0 and no --repo')
    elif a.repo is None or a.operator_uid is not None:
        p.error('Infrastructure mode requires --repo and no --operator-uid')
    try:
        result = (inspect_layout(a.candidate_sha, a.volume, a.confirm_encrypted_volume, a.operator_uid)
                  if a.check_prepared_layout else inspect(a.repo.resolve(), a.candidate_sha, a.volume, a.confirm_encrypted_volume))
    except Exception:
        print(json.dumps({'status': 'blocked', 'reason': 'Host inspection failed; no deployment attempted',
                          'production_authorized': False, 'deployment_executed': False}))
        return 2
    print(json.dumps(result, indent=2))
    return 0 if result['status'] == 'ready_for_operator_review' else 1


if __name__ == '__main__':
    raise SystemExit(main())
