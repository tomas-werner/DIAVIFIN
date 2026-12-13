"""Synthetic DFB restore + in-memory S3 transport. Never calls Backblaze."""
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import io
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import b2_backup as b2, backup_job as job
from tests.test_cloud6_deployment import seed
from backend.encrypted_backup import read_key
from tools import v5_rc065_pg as native


class FakeS3:
    def __init__(self):
        self.objects = {}
        self.extra_versions = []
        self.puts = 0
        self.public = False
        self.lock_days = 7
        self.multipart = False
        self.corrupt = False

    def get_bucket_acl(self, **kw):
        g = [{'Permission': 'FULL_CONTROL', 'Grantee': {'Type': 'CanonicalUser', 'ID': 'owner'}}]
        if self.public:
            g.append({'Permission': 'READ', 'Grantee': {'Type': 'Group', 'URI': 'AllUsers'}})
        return {'Owner': {'ID': 'owner'}, 'Grants': g}

    def get_object_lock_configuration(self, **kw):
        return {'ObjectLockConfiguration': {'ObjectLockEnabled': 'Enabled', 'Rule': {'DefaultRetention': {'Mode': 'GOVERNANCE', 'Days': self.lock_days}}}}

    def get_paginator(self, operation):
        class Pages:
            def paginate(_, **kw):
                if operation == 'list_multipart_uploads':
                    return [{'Uploads': [{'Key': 'unfinished'}] if self.multipart else []}]
                assert operation == 'list_object_versions'
                return [{'Versions': self.extra_versions}, {'Versions': [{'Key': k, 'Size': len(v), 'VersionId': 'v1'} for k, v in self.objects.items()]}]
        return Pages()

    def put_object(self, **kw):
        raw = kw['Body'].read()
        assert kw['Key'].startswith(b2.PREFIX) and kw['ContentLength'] == len(raw)
        assert kw['ServerSideEncryption'] == 'AES256'
        assert kw['ContentMD5'] == base64.b64encode(hashlib.md5(raw, usedforsecurity=False).digest()).decode('ascii')
        assert kw['Metadata']['sha256'] == hashlib.sha256(raw).hexdigest()
        assert kw['Key'] not in self.objects
        self.objects[kw['Key']] = raw
        self.puts += 1
        return {'VersionId': 'v1'}

    def get_object_retention(self, **kw):
        assert kw['VersionId'] == 'v1'
        return {'Retention': {'Mode': 'GOVERNANCE', 'RetainUntilDate': datetime.now(timezone.utc) + timedelta(days=7)}}

    def get_object(self, **kw):
        assert kw['VersionId'] == 'v1'
        raw = self.objects[kw['Key']]
        if self.corrupt:
            raw = raw[:-1] + bytes([raw[-1] ^ 1])
        return {'ContentLength': len(raw), 'Body': io.BytesIO(raw)}


def rejects(fn, *args):
    try:
        fn(*args)
    except (ValueError, OSError):
        return
    raise AssertionError('Expected rejection')


def main():
    env = dict(DIAVIFIN_B2_ENABLED='1', DIAVIFIN_SYNTHETIC_PILOT='1', DIAVIFIN_B2_BUCKET='diavifin-backup-recette-test', DIAVIFIN_B2_REGION='us-east-005')
    bucket, region, cap = b2.settings(env)
    assert cap == 9_000_000_000 and region == 'us-east-005'
    for key, value in [('DIAVIFIN_B2_ENABLED', '0'), ('DIAVIFIN_SYNTHETIC_PILOT', '0'), ('DIAVIFIN_B2_BUCKET', 'production'), ('DIAVIFIN_B2_REGION', 'evil.example'), ('DIAVIFIN_B2_MAX_BYTES', '9000000001')]:
        rejects(b2.settings, {**env, key: value})
    s3 = FakeS3()
    for attr, bad, good in [('public', True, False), ('lock_days', 0, 7), ('multipart', True, False)]:
        setattr(s3, attr, bad); rejects(b2.inventory, s3, bucket, cap); setattr(s3, attr, good)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        repo, scratch = root / 'repo', root / 'scratch'
        repo.mkdir(mode=0o700); scratch.mkdir(mode=0o700)
        seed(root)
        receipt = job.create(root / 'recipe.sqlite3', repo, scratch)
        archive = repo / receipt['run_id'] / 'snapshot.dfb'
        raw = archive.read_bytes()
        # Old versions outside our prefix count toward the cap.
        s3.extra_versions = [{'Key': 'other/old', 'Size': cap - len(raw) + 1, 'VersionId': 'old'}]
        rejects(b2.upload, s3, bucket, cap, archive, scratch)
        assert s3.puts == 0
        s3.extra_versions = []
        archive.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        rejects(b2.upload, s3, bucket, cap, archive, scratch)
        assert s3.puts == 0
        archive.write_bytes(raw)
        archive.chmod(0o644)
        rejects(b2.upload, s3, bucket, cap, archive, scratch)
        archive.chmod(0o600)
        assert s3.puts == 0
        report = b2.upload(s3, bucket, cap, archive, scratch)
        assert report['remote_readback_verified'] and report['local_restore_verified']
        assert report['uploaded_new_version'] and not report['production_authorized'] and s3.puts == 1
        assert report['sha256'] == receipt['sha256'] and report['used_bytes'] == len(raw)
        again = b2.upload(s3, bucket, cap, archive, scratch)
        assert not again['uploaded_new_version'] and s3.puts == 1
        s3.corrupt = True
        rejects(b2.upload, s3, bucket, cap, archive, scratch)
        assert s3.puts == 1 and archive.read_bytes() == raw
        s3.corrupt = False
        # Real AES-GCM native dump authentication; pg_restore TOC is simulated.
        dump = scratch / 'synthetic.dump'; dump.write_bytes(b'PGDMPsynthetic-only')
        pg_archive = repo / 'synthetic.pgdfb'
        native.encrypt_dump(dump, pg_archive, read_key()); dump.unlink()
        def fake_toc(args, env=None):
            assert args[:2] == ['pg_restore', '--list']
            assert Path(args[2]).read_bytes() == b'PGDMPsynthetic-only'
            return b'synthetic TOC'
        with patch.object(native, 'run', side_effect=fake_toc):
            pg = b2.upload(s3, bucket, cap, pg_archive, scratch)
        assert pg['native_dump_toc_verified'] and not pg['local_restore_verified']
        assert pg['archive_kind'] == 'native_postgresql_dump' and s3.puts == 2
        assert not pg['full_normalized_database_covered']
        assert not list(scratch.glob('b2-recipe-*'))
    print('PASS B2 recipe: authenticated restore, private bucket and retention, cap across versions, corruption rejection, idempotent upload, version-specific readback; S3 simulated, no remote access')


if __name__ == '__main__':
    main()
