"""Opt-in offsite transport for authenticated synthetic pilot DFB and native PGDFB backups.
Never writes SQL, creates buckets, deletes objects, or loads a project .env.
A bucket cap is not an account billing cap. One exclusive uploader is required.
"""
import argparse
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

from backend.backup_job import exclusive, validate_paths
from tools.v5_rc065_pg import verify_dump
from backend.commissioning import inspect_sqlite
from backend.encrypted_backup import open_backup

PREFIX = 'diavifin-recipe/v1/'
MAX_BYTES = 9_000_000_000
MAX_ARCHIVE = 128 * 1024 * 1024
CHUNK = 1024 * 1024


class TransportError(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise TransportError(reason)


def settings(env):
    require(env.get('DIAVIFIN_B2_ENABLED') == '1' and env.get('DIAVIFIN_SYNTHETIC_PILOT') == '1', 'Explicit synthetic B2 opt-in required')
    bucket = env.get('DIAVIFIN_B2_BUCKET', '')
    region = env.get('DIAVIFIN_B2_REGION', '')
    require(re.fullmatch(r'[a-z0-9][a-z0-9-]{4,61}[a-z0-9]', bucket) and re.search(r'(?:^|-)(?:recipe|recette|test)(?:-|$)', bucket), 'Dedicated recipe bucket required')
    require(re.fullmatch(r'[a-z]{2}-[a-z]+-[0-9]{3}', region), 'Backblaze region required')
    cap = int(env.get('DIAVIFIN_B2_MAX_BYTES', str(MAX_BYTES)))
    require(0 < cap <= MAX_BYTES, 'Storage cap outside recipe limit')
    return bucket, region, cap


def client(env):
    _, region, _ = settings(env)
    key, secret = env.get('DIAVIFIN_B2_KEY_ID'), env.get('DIAVIFIN_B2_APPLICATION_KEY')
    require(key and secret and not any(c.isspace() for c in key + secret), 'Private scoped application key required')
    import boto3
    from botocore.config import Config
    return boto3.client('s3', region_name=region, endpoint_url='https://s3.' + region + '.backblazeb2.com',
                        aws_access_key_id=key, aws_secret_access_key=secret, verify=True,
                        config=Config(signature_version='s3v4', s3={'addressing_style': 'path'},
                                      connect_timeout=10, read_timeout=60, retries={'total_max_attempts': 1},
                                      request_checksum_calculation='when_required', response_checksum_validation='when_required'))


def inventory(s3, bucket, cap, key=None):
    acl = s3.get_bucket_acl(Bucket=bucket)
    owner = acl['Owner']['ID']
    grants = acl.get('Grants', [])
    require(owner and len(grants) == 1 and grants[0]['Permission'] == 'FULL_CONTROL' and grants[0]['Grantee'].get('Type') == 'CanonicalUser' and grants[0]['Grantee'].get('ID') == owner, 'Bucket must be private')
    cfg = s3.get_object_lock_configuration(Bucket=bucket)['ObjectLockConfiguration']
    retention = cfg.get('Rule', {}).get('DefaultRetention', {})
    require(cfg.get('ObjectLockEnabled') == 'Enabled' and retention.get('Mode') in ('GOVERNANCE', 'COMPLIANCE') and 1 <= retention.get('Days', 0) <= 30, 'Set default Object Lock retention between 1 and 30 days')
    # Count ALL object versions, not just latest versions or the DIAVIFIN prefix.
    used, found, markers = 0, [], 0
    for page in s3.get_paginator('list_object_versions').paginate(Bucket=bucket):
        for item in page.get('Versions', []):
            size = item['Size']
            require(type(size) is int and size >= 0, 'Invalid object size')
            used += size
            if item['Key'] == key:
                found.append(item)
        markers += sum(m['Key'] == key for m in page.get('DeleteMarkers', []))
    for page in s3.get_paginator('list_multipart_uploads').paginate(Bucket=bucket):
        require(not page.get('Uploads'), 'Unfinished multipart uploads: inspect bucket before continuing')
    require(len(found) <= 1 and markers == 0, 'Ambiguous backup versions: inspect manually')
    return {'used_bytes': used, 'cap_bytes': cap, 'within_cap': used <= cap,
            'warning_75_percent': used * 4 >= cap * 3, 'warning_90_percent': used * 10 >= cap * 9,
            'default_retention_days': retention['Days'], 'default_retention_mode': retention['Mode']}, found


def readback(s3, bucket, key, version, size, digest):
    require(isinstance(version, str) and version and version != 'null', 'Missing immutable version identifier')
    args = dict(Bucket=bucket, Key=key, VersionId=version)
    retention = s3.get_object_retention(**args)['Retention']
    require(retention.get('Mode') in ('GOVERNANCE', 'COMPLIANCE') and retention['RetainUntilDate'] > datetime.now(timezone.utc), 'Uploaded version is not protected by active retention')
    response = s3.get_object(**args)
    body = response['Body']
    total, check = 0, hashlib.sha256()
    try:
        require(response.get('ContentLength') == size, 'Remote length differs')
        for block in iter(lambda: body.read(CHUNK), b''):
            total += len(block)
            require(total <= size, 'Remote length exceeds expected size')
            check.update(block)
        require(total == size and check.hexdigest() == digest, 'Remote SHA-256 differs')
    finally:
        body.close()


def upload(s3, bucket, cap, archive, scratch):
    archive = Path(archive)
    require(archive.is_absolute() and not archive.is_symlink() and archive.is_file() and archive.suffix in ('.dfb', '.pgdfb'), 'Private encrypted backup file required')
    repo, scratch, _ = validate_paths(archive.parent, scratch)
    archive = repo / archive.name
    native = archive.suffix == '.pgdfb'
    # All writers to this dedicated bucket must share this lock and scratch root.
    with exclusive(scratch), tempfile.TemporaryDirectory(prefix='b2-recipe-', dir=scratch) as td:
        work = Path(td)
        staged = work / ('snapshot.pgdfb' if native else 'snapshot.dfb')
        size = 0
        sha, md5 = hashlib.sha256(), hashlib.md5(usedforsecurity=False)
        fd = os.open(archive, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
        with os.fdopen(fd, 'rb') as src, staged.open('xb') as dst:
            staged.chmod(0o600)
            st = os.fstat(src.fileno())
            require(stat.S_ISREG(st.st_mode) and not st.st_mode & 0o077 and st.st_uid == os.geteuid(), 'Private owned archive required')
            require(0 < st.st_size <= min(MAX_ARCHIVE, cap), 'Archive exceeds single-upload recipe limit')
            for block in iter(lambda: src.read(CHUNK), b''):
                size += len(block)
                require(size <= min(MAX_ARCHIVE, cap), 'Archive exceeds single-upload recipe limit')
                sha.update(block); md5.update(block); dst.write(block)
        require(size == st.st_size, 'Archive changed during staging')
        # Authenticate the exact bytes that will be sent. A native dump TOC check
        # is deliberately not called a physical restoration or business validation.
        if native:
            checked = verify_dump(staged, work)
            require(checked.get('authenticated') and checked.get('toc_readable'), 'Invalid native PostgreSQL dump')
        else:
            candidate = work / 'restored.sqlite3'
            open_backup(staged, candidate, scratch=work)
            require(inspect_sqlite(candidate)['schema']['tables_checked'] == 19, 'Canonical pilot schema required')
        digest = sha.hexdigest()
        key = PREFIX + digest + archive.suffix
        before, found = inventory(s3, bucket, cap, key)
        if found:
            require(found[0]['Size'] == size, 'Existing content-addressed object differs')
            version = found[0]['VersionId']
            uploaded = False
        else:
            require(before['used_bytes'] + size <= cap, 'Bucket capacity cap reached: keep local backup and alert')
            with staged.open('rb') as body:
                result = s3.put_object(Bucket=bucket, Key=key, Body=body, ContentLength=size,
                                       ContentMD5=base64.b64encode(md5.digest()).decode('ascii'),
                                       ContentType='application/octet-stream', ServerSideEncryption='AES256',
                                       Metadata={'sha256': digest})
            version = result.get('VersionId')
            uploaded = True
        readback(s3, bucket, key, version, size, digest)
        after, final = inventory(s3, bucket, cap, key)
        require(len(final) == 1 and final[0]['VersionId'] == version and after['within_cap'], 'Final bucket inventory differs or exceeds cap')
        return {'status': 'verified_offsite_recipe', 'uploaded_new_version': uploaded, 'key': key,
                'version_id': version, 'sha256': digest, 'bytes': size, **after,
                'archive_kind': 'native_postgresql_dump' if native else 'pilot_19_tables',
                'local_restore_verified': not native, 'native_dump_toc_verified': native,
                'remote_readback_verified': True, 'production_authorized': False,
                'full_normalized_database_covered': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['check', 'upload'])
    parser.add_argument('--recipe-only', action='store_true', required=True)
    parser.add_argument('--archive', type=Path)
    parser.add_argument('--scratch', type=Path)
    args = parser.parse_args()
    try:
        require(os.name == 'posix', 'Private POSIX host required')
        bucket, _, cap = settings(os.environ)
        s3 = client(os.environ)
        if args.action == 'check':
            result, _ = inventory(s3, bucket, cap)
            result.update(status='bucket_checked', production_authorized=False)
        else:
            require(args.archive is not None and args.scratch is not None, 'Archive and encrypted private scratch required')
            result = upload(s3, bucket, cap, args.archive, args.scratch)
        print(json.dumps(result, indent=2))
        return 0 if result.get('within_cap') else 1
    except Exception as exc:
        # Never log credentials, driver details or private paths.
        print(json.dumps({'status': 'failed', 'error_type': type(exc).__name__,
                          'reason': str(exc) if type(exc) is TransportError else 'Check private configuration, access, archive and bucket',
                          'production_authorized': False}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
