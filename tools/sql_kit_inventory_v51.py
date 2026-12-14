"""Read-only Git audit of the historical RC06.5 SQL kit; never runs SQL."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess

KIT = 'KIT_NEON_CLOUDINARY/01_SQL_NEON/'
ORIGINALS = KIT + 'sources_originales/'
SETUP = 'integrations/neutral/v5_rc065_setup/'
REPORT = 'RAPPORT_VERIFICATIONS.json'
CUMULATIVE = '01_INSTALLATION_CUMULATIVE_RECETTE.sql'
DISTRIBUTION = ('00_DIAGNOSTIC_NEON.sql', CUMULATIVE,
                '02_CONTROLE_STRUCTURE_162_TABLES.sql', '03_CONTROLE_DROITS_RLS.sql', REPORT)
# Preserve the old distribution. This exact, reviewed difference must not be
# silently accepted for a different blob or for a new production installer.
KNOWN_DRIFT = {'database/migrations/021_business_relations_RC262.sql': (
    '8853ac16530cf55c399408724e9d8ae642718a5d', 'e9f0dc1cf64ec7b24c11d1fba8df7cdc628045ea')}


def git(root, *args):
    p = subprocess.run(['git', '-C', str(root), *args], capture_output=True, check=False)
    if p.returncode:
        raise ValueError('Git command failed: ' + args[0])
    return p.stdout


def audit(root, sha, *, expected_count=33, known_drift=KNOWN_DRIFT):
    if not re.fullmatch(r'[0-9a-f]{40}', sha):
        raise ValueError('Exact 40-character commit SHA required')
    if git(root, 'rev-parse', '--verify', sha + '^{commit}').decode().strip() != sha:
        raise ValueError('Not an exact commit SHA')
    blobs = {}
    for row in git(root, 'ls-tree', '-r', '-z', sha).split(b'\0'):
        if row:
            head, path = row.split(b'\t', 1)
            mode, kind, oid = head.decode('ascii').split()
            if kind == 'blob' and mode in ('100644', '100755'):
                blobs[path.decode('utf-8')] = oid

    def read(path):
        if path not in blobs:
            raise ValueError('Missing regular tracked file: ' + path)
        return git(root, 'cat-file', 'blob', blobs[path])

    for name in DISTRIBUTION:
        if KIT + name not in blobs or SETUP + name not in blobs or blobs[KIT + name] != blobs[SETUP + name]:
            raise ValueError('Historical distribution mismatch: ' + name)
    report = json.loads(read(KIT + REPORT))
    rows = report['installation_sources']
    if not isinstance(rows, list) or len(rows) != expected_count:
        raise ValueError('Unexpected historical source count')
    results = []
    seen = set()
    drift = {}
    for order, row in enumerate(rows, 1):
        path = row['file']
        p = PurePosixPath(path)
        if (row['order'] != order or path in seen or p.as_posix() != path or p.is_absolute()
                or '..' in p.parts or '\\' in path or p.suffix != '.sql'
                or not (path.startswith('database/') or path.startswith('integrations/neutral/'))):
            raise ValueError('Unsafe, duplicate or out-of-order historical source')
        seen.add(path)
        archived = ORIGINALS + path
        digest = hashlib.sha256(read(archived)).hexdigest()
        if digest != row['sha256']:
            raise ValueError('Historical source checksum mismatch: ' + path)
        if path not in blobs:
            raise ValueError('Current source missing: ' + path)
        pair = (blobs[archived], blobs[path])
        if pair[0] != pair[1]:
            drift[path] = pair
        results.append({'order': order, 'source': path, 'archive_blob': pair[0],
                        'current_blob': pair[1], 'archive_sha256': digest, 'identical': pair[0] == pair[1]})
    if {p[len(ORIGINALS):] for p in blobs if p.startswith(ORIGINALS) and p.endswith('.sql')} != seen:
        raise ValueError('Historical SQL inventory differs from manifest')
    cumulative = read(KIT + CUMULATIVE).decode('utf-8')
    markers = re.findall(r'(?m)^-- =+ (\d+)/(\d+) (\S+) =+\r?$', cumulative)
    expected = [(str(i).zfill(2), str(expected_count), row['file']) for i, row in enumerate(rows, 1)]
    if markers != expected:
        raise ValueError('Cumulative SQL section order differs from manifest')
    if drift != known_drift:
        raise ValueError('SQL source divergence changed: explicit review required')
    return {'commit': sha, 'scope': 'historical_sql_kit_static_inventory', 'sources': results,
            'source_count': len(results), 'identical_count': len(results)-len(drift),
            'known_divergence_count': len(drift), 'distribution_pairs_verified': len(DISTRIBUTION),
            'historical_checksums_verified': True, 'cumulative_section_order_verified': True,
            'current_installation_verified': False, 'production_authorized': False,
            'sql_executed': False, 'historical_kit_only': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--sha', required=True)
    args = parser.parse_args()
    print(json.dumps(audit(args.root, args.sha), indent=2, ensure_ascii=True))


if __name__ == '__main__':
    main()
