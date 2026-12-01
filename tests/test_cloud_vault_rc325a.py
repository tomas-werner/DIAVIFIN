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
from backend.cloud_sync import sync
from backend.cloudinary_storage import MAGIC, MirrorError
from tests.test_records import row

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
                with c.engine().connect() as conn:self.assertEqual(len(conn.execute(select(documents)).all()),1)
                self.assertEqual(t.get(base+'/vault/'+docid+'/download').content,data)
            finally:
                if c._engine is not None:c._engine.dispose();c._engine=None

if __name__=='__main__':unittest.main()
