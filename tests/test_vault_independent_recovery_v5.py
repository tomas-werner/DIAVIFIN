"""Offline cross-restore: pilot SQL archive and separate encrypted vault mirror."""
import json
import os
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import quote

from fastapi.testclient import TestClient
from sqlalchemy import select

from backend import collaboration as c
from backend.archive_key import init_key, load_key
from backend.cloud_backup import prepare_paths, publish_verified, snapshot_to_sqlite
from backend.cloud_sync import sync, verify_mirror_copy
from backend.cloudinary_storage import CloudinaryMirror, MirrorError
from backend.document_vault import decrypt, documents
from backend.encrypted_backup import open_backup, provision
from backend.pilot_transfer import copy_into, verified_source
from backend.server import app
from tests.test_pilot_transfer_rc14 import sqlite_target

HEADERS = {'X-DIAVIFIN-Request': 'workspace'}


class OfflineMirror(CloudinaryMirror):
    """Use production framing, manifest, and hash logic; replace only remote I/O."""
    def __init__(self):
        self.namespace = 'synthetic-recovery'
        self.transport = 'base64-parts-v1'
        self.objects = {}

    def _put_raw(self, pid, data, timeout):
        if pid in self.objects:
            raise MirrorError('Object already exists.')
        self.objects[pid] = data

    def _read_raw(self, pid, limit, timeout, version=None):
        data = self.objects[pid]
        if not 0 < len(data) <= limit:
            raise MirrorError('Invalid object length.')
        return data


class IndependentVaultRecoveryTest(unittest.TestCase):
    def test_authenticate_mirror_against_restored_metadata(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            scratch, archive_dir = root/'scratch', root/'archive'
            for directory in (scratch, archive_dir):
                directory.mkdir(mode=0o700)
            source = root/'source.sqlite3'
            archive = archive_dir/'pilot.dfb'
            opts = {
                'DIAVIFIN_DATABASE_URL': 'sqlite:///'+str(source),
                'DIAVIFIN_DB_MODE': 'sqlite', 'DIAVIFIN_CLOUD_MIRROR': '0',
                'DIAVIFIN_ARCHIVE_KEY_FILE': str(root/'archive.key'),
                'DIAVIFIN_BACKUP_KEY_FILE': str(root/'backup.key'),
            }
            with patch.dict(os.environ, opts, clear=True):
                try:
                    init_key()
                    provision()
                    c.create_account('synthetic-recovery-user', 'Synthetic Recovery',
                                     'Synthetic-restore-Password-1!', True)
                    client = TestClient(app)
                    client.post('/api/collab/login', headers=HEADERS, json={
                        'login': 'synthetic-recovery-user',
                        'password': 'Synthetic-restore-Password-1!',
                    }).raise_for_status()
                    workspace = client.post('/api/collab/admin/workspaces', headers=HEADERS,
                                            json={'label': 'Synthetic restoration'}).raise_for_status().json()['id']
                    base = '/api/collab/workspaces/'+workspace
                    client.put(base, headers=HEADERS,
                               json={'revision': 0, 'state': c.empty_state()}).raise_for_status()
                    payload = b'%PDF-1.7\nSynthetic vault recovery only.\n%%EOF'
                    meta = {'name': 'synthetic.pdf', 'reference': 'SYN-RESTORE-001'}
                    doc = client.post(base+'/vault', content=payload,
                                      headers={**HEADERS, 'Content-Type': 'application/octet-stream',
                                               'X-DIAVIFIN-Metadata': quote(json.dumps(meta))}).raise_for_status().json()
                    mirror = OfflineMirror()
                    key = load_key()
                    self.assertEqual(sync(c.engine(), mirror, documents, key, decrypt), {'verified': 1, 'failed': 0})
                    self.assertEqual(len(mirror.objects), 2)
                    self.assertTrue(all(payload not in blob for blob in mirror.objects.values()))
                    snapshot = scratch/'source-copy.sqlite3'
                    prepare_paths(scratch, archive)
                    with c.engine().connect() as conn:
                        report = snapshot_to_sqlite(conn, snapshot)
                    publish_verified(snapshot, archive_dir/'stage.dfb', scratch/'verification.sqlite3',
                                     archive, report, scratch)
                    self.assertNotIn(payload, archive.read_bytes())
                    c.engine().dispose()
                    c._engine = None
                    source.unlink()
                    # Remove intermediate SQL copies as well: restore starts from the encrypted archive.
                    for name in ('source-copy.sqlite3', 'verification.sqlite3'):
                        (scratch/name).unlink(missing_ok=True)
                    opened = scratch/'opened.sqlite3'
                    restored = scratch/'restored.sqlite3'
                    open_backup(archive, opened, scratch=scratch)
                    target = sqlite_target(restored)
                    try:
                        with verified_source(opened, scratch=scratch) as (conn, _):
                            copied = copy_into(conn, target)
                        self.assertTrue(copied['readback_match'])
                        self.assertEqual(len(copied['tables']), 19)
                        self.assertEqual(copied['tables']['pilot_sessions'], 0)
                        with target.connect() as conn:
                            row = conn.execute(select(documents)).mappings().one()
                            self.assertEqual((row['id'], row['workspace_id'], row['reference']),
                                             (doc['id'], workspace, meta['reference']))
                            self.assertEqual((row['size'], row['sha256']), (len(payload), sha256(payload).hexdigest()))
                            self.assertEqual(decrypt(row, key), payload)
                            with self.assertRaises(ValueError):
                                decrypt(dict(row, reference='WRONG-REFERENCE'), key)
                    finally:
                        target.dispose()
                    restored.chmod(0o600)
                    frozen_hash = sha256(restored.read_bytes()).digest()
                    verified = verify_mirror_copy(restored, mirror, key)
                    self.assertEqual((verified['documents_checked'], verified['verified'], verified['failed']), (1, 1, 0))
                    self.assertTrue(verified['source_unchanged'])
                    self.assertFalse(verified['remote_upload_performed'] or verified['production_authorized'])
                    wrong_key = verify_mirror_copy(restored, mirror, b'\x00'*32)
                    self.assertEqual(wrong_key['local_integrity_failed'], 1)
                    part = next(p for p in mirror.objects if p.endswith('part-0000.txt'))
                    saved = mirror.objects.pop(part)
                    self.assertEqual(verify_mirror_copy(restored, mirror, key)['remote_read_failed'], 1)
                    mirror.objects[part] = saved[:-2] + (b'B' if saved[-2:-1] == b'A' else b'A') + b'\n'
                    self.assertEqual(verify_mirror_copy(restored, mirror, key)['remote_read_failed'], 1)
                    mirror.objects[part] = saved
                    self.assertEqual(verify_mirror_copy(restored, mirror, key)['verified'], 1)
                    self.assertEqual(sha256(restored.read_bytes()).digest(), frozen_hash)
                    self.assertFalse(source.exists())
                finally:
                    if c._engine is not None:
                        c._engine.dispose()
                        c._engine = None


if __name__ == '__main__':
    unittest.main()
