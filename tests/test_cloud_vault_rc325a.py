"""Offline integration of mirror failure/retry with the real encrypted vault API."""
import os, sys, tempfile, json, unittest
from pathlib import Path
from urllib.parse import quote
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from sqlalchemy import select
from backend import collaboration as c
from backend.server import app
from backend.archive_key import init_key,load_key
from backend.document_vault import documents,decrypt
from backend.cloud_sync import sync, verify_mirror_copy
from backend.backup import backup
from backend.cloudinary_storage import MAGIC, MirrorError
from tests.test_records import row
from tests.test_vault_independent_recovery_v5 import IndependentVaultRecoveryTest

H={'X-DIAVIFIN-Request':'workspace'}
class VaultMirrorTest(unittest.TestCase):
    def test_deposit_and_retry(self):
        with tempfile.TemporaryDirectory() as td,patch.dict(os.environ,{'DIAVIFIN_DATABASE_URL':'sqlite:///'+str(Path(td)/'test.sqlite3'),'DIAVIFIN_ARCHIVE_KEY_FILE':str(Path(td)/'archive.key'),'DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_CLOUD_MIRROR':'0'}):
            try:
                init_key();c.create_account('cloud-reviewer','Synthetic reviewer','Synthetic-cloud-test1!',True)
                t=TestClient(app);t.post('/api/collab/login',headers=H,json={'login':'cloud-reviewer','password':'Synthetic-cloud-test1!'}).raise_for_status()
                wid=t.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic mirror'}).json()['id'];base='/api/collab/workspaces/'+wid
                state=c.empty_state();state['rows']={'core.company':[row('co',dict(code='CO',legal_name='Synthetic',currency_code='MAD'))]}
                t.put(base,headers=H,json={'revision':0,'state':state}).raise_for_status()
                data=b'%PDF-1.7\nsynthetic offline fixture\n%%EOF'
                with patch('backend.cloudinary_storage.mirror_document',return_value='pending') as fn:
                    r=t.post(base+'/vault',content=data,headers={**H,'Content-Type':'application/octet-stream','X-DIAVIFIN-Metadata':quote(json.dumps({'name':'synthetic.pdf'}))});r.raise_for_status();self.assertEqual(r.json()['cloud_mirror'],'pending')
                    nonce,ct=fn.call_args.args;self.assertEqual(len(nonce),12);self.assertNotIn(data,ct)
                docid=r.json()['id'];self.assertEqual(t.get(base+'/vault/'+docid+'/download').content,data)
                class OfflineMirror:
                    def put_verified(self,payload):raise MirrorError('offline')
                self.assertEqual(sync(c.engine(),OfflineMirror(),documents,load_key(),decrypt),{'verified':0,'failed':1})
                class WorkingMirror:
                    def put_verified(self,payload):
                        assert payload==MAGIC+nonce+ct and data not in payload
                        return 'verified'
                self.assertEqual(sync(c.engine(),WorkingMirror(),documents,load_key(),decrypt),{'verified':1,'failed':0})
                # Readback uses a private frozen copy, not the live SQL engine.
                frozen=Path(td)/'frozen.sqlite3';backup(Path(td)/'test.sqlite3',frozen)
                if os.name=='posix':frozen.chmod(0o600)
                before=frozen.read_bytes()
                class ReadMirror:
                    def put_verified(self,payload):raise AssertionError('Read-only audit uploaded data')
                    def read_verified(self,payload):
                        assert payload==MAGIC+nonce+ct and data not in payload
                        return payload
                q=verify_mirror_copy(frozen,ReadMirror(),load_key())
                self.assertEqual((q['documents_checked'],q['verified'],q['failed']),(1,1,0))
                self.assertTrue(q['all_source_documents_verified'] and q['source_unchanged'])
                self.assertFalse(q['remote_upload_performed'] or q['whole_database_restore_verified'] or q['production_authorized'])
                self.assertNotIn(docid,json.dumps(q))
                class Missing(ReadMirror):
                    def read_verified(self,payload):raise MirrorError('offline')
                q=verify_mirror_copy(frozen,Missing(),load_key())
                self.assertEqual((q['verified'],q['remote_read_failed']),(0,1))
                self.assertFalse(q['all_source_documents_verified'])
                class Corrupt(ReadMirror):
                    def read_verified(self,payload):return payload[:-1]+bytes([payload[-1]^1])
                q=verify_mirror_copy(frozen,Corrupt(),load_key())
                self.assertEqual((q['verified'],q['remote_integrity_failed']),(0,1))
                q=verify_mirror_copy(frozen,ReadMirror(),b'Z'*32)
                self.assertEqual((q['verified'],q['local_integrity_failed']),(0,1))
                self.assertEqual(frozen.read_bytes(),before)
                with self.assertRaises(MirrorError):verify_mirror_copy(Path(td)/'absent.sqlite3',ReadMirror(),load_key())
                with c.engine().connect() as conn:self.assertEqual(len(conn.execute(select(documents)).all()),1)
                self.assertEqual(t.get(base+'/vault/'+docid+'/download').content,data)
            finally:
                if c._engine is not None:c._engine.dispose();c._engine=None

if __name__=='__main__':unittest.main()
