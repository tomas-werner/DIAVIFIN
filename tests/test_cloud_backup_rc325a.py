"""Offline tests of cloud2 portable pilot backup; no real PostgreSQL claim."""
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from urllib.parse import quote
from unittest.mock import patch
import json

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from backend.server import app
from backend import collaboration as c
from backend.archive_key import init_key
from backend.encrypted_backup import provision, open_backup
from backend.cloud_backup import (snapshot_to_sqlite, publish_verified, parity, prepare_paths,
                                  restore_target, restore_engine, backup_engine, BackupError)
from backend.pilot_transfer import copy_into, verified_source
from tests.test_records import row
from tests.test_pilot_transfer_rc14 import sqlite_target

H={'X-DIAVIFIN-Request':'workspace'}
URL='postgresql+psycopg://user:secret@db.example/diavifin_test_cloud?sslmode=verify-full'
TARGET=URL.replace('diavifin_test_cloud','diavifin_test_restore_cloud')


class CloudBackupTest(unittest.TestCase):
    def test_target_guard(self):
        self.assertEqual(restore_target(URL,TARGET).database,'diavifin_test_restore_cloud')
        for bad in ['',URL,URL.replace('diavifin_test_cloud','production'),URL.replace('diavifin_test_cloud','diavifin_test_other'),TARGET.replace('verify-full','require')]:
            with self.assertRaises(ValueError):restore_target(URL,bad)
        with self.assertRaises(BackupError):restore_target(TARGET,TARGET.replace('db.example','other.example'))

    def test_complete_pilot_snapshot_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); source=root/'source.sqlite3'; scratch=root/'scratch'; repo=root/'repo'
            scratch.mkdir(mode=0o700);repo.mkdir(mode=0o700)
            keys={'DIAVIFIN_DATABASE_URL':'sqlite:///'+str(source),'DIAVIFIN_DB_MODE':'sqlite',
                  'DIAVIFIN_ARCHIVE_KEY_FILE':str(root/'archive.key'),'DIAVIFIN_BACKUP_KEY_FILE':str(root/'backup.key'),
                  'DIAVIFIN_CLOUD_MIRROR':'0'}
            with patch.dict(os.environ,keys,clear=True):
                try:
                    init_key();provision()
                    c.create_account('cloud-backup','Synthetic reviewer','Synthetic-cloud-backup1!',True)
                    t=TestClient(app);t.post('/api/collab/login',headers=H,json={'login':'cloud-backup','password':'Synthetic-cloud-backup1!'}).raise_for_status()
                    wid=t.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic backup'}).json()['id'];base='/api/collab/workspaces/'+wid
                    state=c.empty_state();state['rows']={'core.company':[row('co',dict(code='CO',legal_name='Synthetic',currency_code='MAD'))]}
                    t.put(base,headers=H,json={'revision':0,'state':state}).raise_for_status()
                    data=b'%PDF-1.7\nSynthetic backup document\n%%EOF'
                    r=t.post(base+'/vault',content=data,headers={**H,'Content-Type':'application/octet-stream','X-DIAVIFIN-Metadata':quote(json.dumps({'name':'synthetic.pdf'}))});r.raise_for_status();docid=r.json()['id']
                    archive=repo/'snapshot.dfb';prepare_paths(scratch,archive)
                    with self.assertRaises(BackupError):prepare_paths(repo,archive)
                    snap=scratch/'snapshot.sqlite3';candidate=scratch/'candidate.sqlite3'
                    with c.engine().connect() as conn:
                        self.assertGreater(conn.execute(text('SELECT count(*) FROM pilot_sessions')).scalar_one(),0)
                        report=snapshot_to_sqlite(conn,snap)
                    self.assertEqual(len(report['tables']),19)
                    self.assertEqual(report['tables']['pilot_sessions'],0)
                    self.assertEqual(report['integrity']['documents_verified'],1)
                    self.assertEqual(report['integrity']['records'],1)
                    stage=repo/'stage.dfb'
                    publish_verified(snap,stage,candidate,archive,report,scratch)
                    self.assertTrue(archive.is_file());self.assertNotIn(data,archive.read_bytes())
                    parity(snap,candidate)
                    # Restore authenticated bytes and compare all table values before commit.
                    target=sqlite_target(scratch/'target.sqlite3')
                    try:
                        with verified_source(candidate,scratch=scratch) as (src,_):
                            result=copy_into(src,target)
                            self.assertEqual(result['tables'],report['tables']);self.assertTrue(result['readback_match'])
                            with self.assertRaises(ValueError):copy_into(src,target)
                        parity(candidate,scratch/'target.sqlite3')
                    finally:target.dispose()
                    # Original login and original document remain valid.
                    self.assertEqual(t.get(base+'/vault/'+docid+'/download').content,data)
                    damaged=repo/'damaged.dfb';cipher=bytearray(archive.read_bytes());cipher[-1]^=1;damaged.write_bytes(cipher)
                    with self.assertRaises(ValueError):open_backup(damaged,scratch/'bad.sqlite3',scratch=scratch)
                    self.assertFalse((scratch/'bad.sqlite3').exists())
                    with self.assertRaises(FileExistsError):publish_verified(snap,repo/'newstage.dfb',scratch/'newcandidate.sqlite3',archive,report,scratch)
                    parity(snap,candidate)
                    # Actual PG-only commands cannot fall back to SQLite.
                    with self.assertRaises(BackupError):backup_engine(c.engine(),'diavifin_test_cloud',archive,scratch)
                    with self.assertRaises(BackupError):restore_engine(archive,scratch,c.engine(),'diavifin_test_restore_cloud')
                    # Extra columns cannot silently be dropped from a source snapshot.
                    with c.engine().begin() as conn:conn.exec_driver_sql('ALTER TABLE pilot_users ADD COLUMN drift TEXT')
                    with c.engine().connect() as conn:
                        with self.assertRaises(ValueError):snapshot_to_sqlite(conn,scratch/'drift.sqlite3')
                finally:
                    if c._engine is not None:c._engine.dispose();c._engine=None

if __name__=='__main__':unittest.main()
