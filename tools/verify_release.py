"""Verify a packaged release against its SHA-256 manifest, without executing it.
This detects damage and accidental omissions, not a maliciously re-signed release.
"""
from pathlib import Path, PurePosixPath
import argparse, hashlib, json, re, sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.package_release import ROOT, REGISTRY_PATH, safe_files, private_files


def verify_manifest(root, expected_paths):
    root=Path(root).resolve();manifest=root/'SHA256SUMS.txt'
    if not manifest.is_file() or manifest.is_symlink():raise ValueError('Manifest missing')
    expected=set(expected_paths);seen=set()
    for line in manifest.read_text(encoding='utf-8').splitlines():
        m=re.fullmatch(r'([0-9a-f]{64})  (.+)',line)
        if not m:raise ValueError('Invalid manifest line')
        digest,name=m.groups();rel=PurePosixPath(name)
        if name in seen or name not in expected or rel.is_absolute() or '..' in rel.parts or '\\' in name or rel.as_posix()!=name:
            raise ValueError('Unexpected or duplicate manifest entry')
        f=root.joinpath(*rel.parts)
        if not f.is_file() or any(p.is_symlink() for p in [f,*f.parents] if p!=root and root in p.parents):raise ValueError('Missing or linked release asset')
        with f.open('rb') as handle:actual=hashlib.file_digest(handle,'sha256').hexdigest()
        if actual!=digest:raise ValueError('Release asset checksum mismatch')
        seen.add(name)
    if seen!=expected:raise ValueError('Manifest does not cover the release')
    return {'verified_files':len(seen),'manifest_sha256':hashlib.sha256(manifest.read_bytes()).hexdigest(),'production_authorized':False}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--private',action='store_true',help='Verify exact confidential MPI release manifest');p.add_argument('--public-recipe',action='store_true',help='Verify neutral CI archive, not the full historical release');args=p.parse_args()
    try:
        if args.public_recipe and (args.private or (ROOT/REGISTRY_PATH).exists() or (ROOT/'private').exists()):raise ValueError('Private assets in public recipe')
        result=verify_manifest(ROOT,{f.as_posix() for f in safe_files(public_recipe=args.public_recipe)+(private_files() if args.private else [])})
        result['scope']='public_recipe' if args.public_recipe else 'full_release'
        print(json.dumps(result,indent=2));return 0
    except Exception as exc:print(json.dumps({'verified':False,'error_type':type(exc).__name__}));return 1

if __name__=='__main__':raise SystemExit(main())
