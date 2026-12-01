"""Actual private seed smoke in disposable SQLite, no production access."""
import json,tempfile,os,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from fastapi.testclient import TestClient
from backend.server import app
from backend import collaboration as c
from tools.load_mpi_workspace_rc23 import load
with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'private_test.sqlite3')
    login='mpi-rc23-test';password='Synthetic-RC23-test-only!';c.create_account(login,'Test isolated',password,True)
    t=TestClient(app);headers={'X-DIAVIFIN-Request':'workspace'};t.post('/api/collab/login',json={'login':login,'password':password},headers=headers).raise_for_status()
    def call(path,method='GET',body=None):
        r=t.request(method,'/api/collab'+path,json=body,headers=headers);assert r.status_code<400,(r.status_code,r.text[:300]);return r.json()
    s=json.loads((ROOT/'private'/'mpi_workspace.json').read_text());wid,rev=load(call,s);d=call('/workspaces/'+wid);assert rev==1 and len(d['state']['imports'])==4 and sum(len(b['lines']) for b in d['state']['imports'])==10380
    ledger=call('/workspaces/'+wid+'/accounting-ledger');assert ledger['posted_count']==0 and len(ledger['accounts'])==109
    print('PASS RC23 private seed in NEW isolated SQLite dossier, 10380 source lines, 109 accounts, zero posted Sage entries')
