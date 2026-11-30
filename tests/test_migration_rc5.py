"""Recreate the RC4 pilot schema (empty new tables removed) on a synthetic copy."""
import os,sys,tempfile,sqlite3
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from backend.server import app
from backend import collaboration as c
from fastapi.testclient import TestClient
from tests.test_records import row
from sqlalchemy import inspect
H={'X-DIAVIFIN-Request':'workspace'}
with tempfile.TemporaryDirectory() as td:
    path=Path(td)/'old.sqlite3';os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(path)
    uid=c.create_account('migration-admin','Synthetic','Synthetic-rc5-1!',True)
    t=TestClient(app);t.post('/api/collab/login',headers=H,json={'login':'migration-admin','password':'Synthetic-rc5-1!'}).raise_for_status()
    wid=t.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic RC4 schema'}).json()['id'];url='/api/collab/workspaces/'+wid
    s=c.empty_state();s['rows']['core.company']=[row('company',{'code':'TEST','legal_name':'Synthetic company'})]
    t.put(url,headers=H,json={'revision':0,'state':s}).raise_for_status();before=t.get(url).json()
    c._engine.dispose();c._engine=None
    # The RC4 package has exactly these same pilot tables except the two additions.
    with sqlite3.connect(path) as old:
        old.execute('DROP TABLE pilot_mfa_credentials');old.execute('DROP TABLE pilot_write_policies')
    assert t.get(url).json()==before
    names=set(inspect(c.engine()).get_table_names());assert {'pilot_mfa_credentials','pilot_write_policies'}<=names
    assert t.get(url+'/write-policy').json()['policy'] is None
    assert t.get('/api/collab/me').json()['mfa_enabled'] is False
    assert t.get(url+'/history').json()[0]['revision']==1
    print('PASS RC5 migration: additive create_all on RC4-shaped synthetic schema, identical data, revision, session, legacy permissions and history.')
