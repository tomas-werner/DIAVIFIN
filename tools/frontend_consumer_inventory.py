"""Read-only inventory of literal frontend mirror references at an exact Git SHA.

This is a conservative aid to review, not proof that a mirror can be removed.
No database, network, working-tree contents, or source lines in the report.
"""
import argparse
import ast
import json
from pathlib import Path, PurePosixPath
import re
import subprocess

REGISTRY = 'tools/frontend_sources.py'
TEXT_EXT = {'.py', '.js', '.cjs', '.mjs', '.ts', '.tsx', '.html', '.css', '.sh',
            '.bat', '.cmd', '.ps1', '.yml', '.yaml', '.json', '.md', '.toml', '.sql', '.pq'}
EXCLUDED = {'private', 'secrets', 'data', 'uploads', 'backups', 'node_modules',
            '.git', '.venv', 'venv', '__pycache__', '.neon'}


def git(root, *args, no_matches=False):
    p = subprocess.run(['git', '-C', str(root), '--literal-pathspecs', *args],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if p.returncode and not (no_matches and p.returncode == 1):
        raise RuntimeError('Git inventory command failed: ' + args[0])
    return p.stdout


def source_registry(root, sha):
    module = ast.parse(git(root, 'show', sha + ':' + REGISTRY).decode('utf-8'))
    assignments = [node for node in module.body if isinstance(node, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == 'FEATURE_SOURCES' for t in node.targets)]
    if len(assignments) != 1:
        raise ValueError('Expected one literal frontend source registry')
    pairs = ast.literal_eval(assignments[0].value)
    if not isinstance(pairs, dict) or not pairs:
        raise ValueError('Invalid frontend source registry')
    for legacy, canonical in pairs.items():
        if not isinstance(legacy, str) or not isinstance(canonical, str):
            raise ValueError('Invalid registry entry')
        if not re.fullmatch(r'[A-Za-z0-9_.-]+\.js', legacy):
            raise ValueError('Unsafe legacy source name')
        path = PurePosixPath(canonical)
        if (path.is_absolute() or len(path.parts) < 2 or '..' in path.parts
                or path.as_posix() != canonical or '\\' in canonical or path.suffix != '.js'):
            raise ValueError('Unsafe canonical source path')
    if len(set(pairs.values())) != len(pairs):
        raise ValueError('Duplicate canonical source')
    return pairs


def tree_blobs(root, sha):
    result = {}
    for entry in git(root, 'ls-tree', '-r', '-z', sha).split(b'\0'):
        if not entry:
            continue
        header, name = entry.split(b'\t', 1)
        mode, kind, oid = header.decode('ascii').split()
        if kind == 'blob' and mode in {'100644', '100755'}:
            result[name.decode('utf-8', errors='strict')] = oid
    return result


def eligible(name):
    p = PurePosixPath(name)
    if any(ord(c) < 32 or ord(c) == 127 for c in name):
        return False
    if {x.lower() for x in p.parts} & EXCLUDED or p.name.lower() == 'diavifin_mpi.html':
        return False
    return p.suffix.lower() in TEXT_EXT or p.name in {'.gitignore', '.dockerignore', 'Makefile'} or p.name.startswith('Dockerfile')


def inventory(root, sha):
    if not re.fullmatch(r'[0-9a-f]{40}', sha):
        raise ValueError('Use the exact 40-character Git commit SHA')
    if git(root, 'rev-parse', '--verify', sha + '^{commit}').decode().strip() != sha:
        raise ValueError('Not an exact commit SHA')
    blobs = tree_blobs(root, sha)
    pairs = source_registry(root, sha)
    reports = {}
    origins = {REGISTRY: 'registry'}
    patterns = {}
    for legacy, canonical in sorted(pairs.items()):
        old, new = 'frontend/' + legacy, 'frontend/' + canonical
        reports[legacy] = {'legacy': old, 'canonical': new, 'legacy_blob': blobs.get(old),
                           'canonical_blob': blobs.get(new), 'identical': old in blobs and blobs.get(old) == blobs.get(new),
                           'references': []}
        origins[old] = 'mirror'
        origins[new] = 'canonical'
        patterns[legacy] = (re.compile(r'(?<![\w.-])' + re.escape(legacy) + r'(?![\w.-])'),
                            re.compile(r'(?<![\w.-])frontend/' + re.escape(legacy) + r'(?![\w.-])'))
    paths = sorted(p for p in blobs if eligible(p))
    options = [opt for legacy in reports for opt in ('-e', legacy)]
    for offset in range(0, len(paths), 100):
        payload = git(root, 'grep', '-I', '-n', '-z', '-F', '--no-color', '--no-textconv', *options,
                      sha, '--', *paths[offset:offset+100], no_matches=True)
        for entry in payload.split(b'\n'):
            if not entry:
                continue
            location, number, line = entry.split(b'\0', 2)
            if not location.startswith(sha.encode('ascii') + b':'):
                raise ValueError('Unexpected Git grep location')
            name = location[41:].decode('utf-8')
            if name not in blobs or not eligible(name):
                raise ValueError('Unexpected Git grep path')
            source = line.decode('utf-8', errors='replace').replace('\\', '/')
            origin = origins.get(name, 'documentation' if name.endswith('.md') or name.startswith('docs/') else
                                 'generated' if name == 'DIAVIFIN.html' else 'consumer_candidate')
            for legacy, (bare, explicit) in patterns.items():
                if bare.search(source):
                    reports[legacy]['references'].append({'path': name, 'line': int(number), 'origin': origin,
                        'kind': 'explicit_legacy_path' if explicit.search(source) else 'name_candidate'})
    return {'commit': sha, 'regular_tracked_files': len(blobs), 'eligible_text_paths': len(paths),
            'excluded_regular_paths': len(blobs) - len(paths), 'mirrors': list(reports.values()),
            'all_mirrors_identical': all(r['identical'] for r in reports.values()),
            'safe_to_remove_mirrors': False,
            'limitations': ['Literal references only; dynamic paths and external consumers require manual review.',
                            'Binary files, excluded paths, symlinks and untracked files are not searched.',
                            'Name candidates may be false positives; source lines are never exported.']}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    p.add_argument('--sha', required=True)
    args = p.parse_args()
    result = inventory(args.root, args.sha)
    print(json.dumps(result, indent=2, ensure_ascii=True))
    return 0 if result['all_mirrors_identical'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
