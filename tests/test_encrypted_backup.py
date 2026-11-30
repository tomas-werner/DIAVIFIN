"""Synthetic full database encryption and isolated recovery."""
import os,sys,tempfile,sqlite3,json
from urllib.parse import quote
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from backend.server import app
from backend import collaboration as c
from backend.archive_key import init_key
from backend.encrypted_backup import provision,seal,open_backup
from fastapi.testclient import TestClient
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'}
with tempfile.TemporaryDirectory() as td:
    d=Path(td);src=d/'src.sqlite3';enc=d/'full.dfb';dest=d/'candidate.sqlite3'
    os.environ.update(DIAVIFIN_DATABASE_URL='sqlite:///'+str(src),DIAVIFIN_ARCHIVE_KEY_FILE=str(d/'archive.key'),DIAVIFIN_BACKUP_KEY_FILE=str(d/'backup.key'))
    init_key();provision();wrong=provision(d/'wrong.key')
    c.create_account('backup-admin','Synthetic','Synthetic-test-1!',True)
    t=TestClient(app);t.post('/api/collab/login',headers=H,json={'login':'backup-admin','password':'Synthetic-test-1!'}).raise_for_status();wid=t.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic secret RC4'}).json()['id'];url='/api/collab/workspaces/'+wid
    s=c.empty_state();s['rows']={'core.company':[row('co',{'code':'C','legal_name':'Unique-fictitious-financial-marker','currency_code':'MAD'})]};t.put(url,headers=H,json={'revision':0,'state':s}).raise_for_status()
    r=t.post(url+'/vault',headers={**H,'Content-Type':'application/octet-stream','X-DIAVIFIN-Metadata':quote(json.dumps({'name':'fixture.pdf','category':'other','scope':'team','reference':'TEST'}))},content=b'%PDF-1.7\nSynthetic fixture\n%%EOF');assert r.status_code==201,r.text
    result=seal(src,enc);assert result['records']==1 and result['documents_verified']==1
    assert b'SQLite format' not in enc.read_bytes()[:64] and b'Unique-fictitious-financial-marker' not in enc.read_bytes()
    for key in [wrong,d/'archive.key']:
        try:open_backup(enc,d/'rejected.sqlite3',key);raise AssertionError('wrong key accepted')
        except ValueError:pass
    bad=d/'altered.dfb';raw=bytearray(enc.read_bytes());raw[60]^=1;bad.write_bytes(raw)
    for path in [bad]:
        try:open_backup(path,d/'rejected.sqlite3');raise AssertionError('tampering accepted')
        except ValueError:pass
    assert not (d/'rejected.sqlite3').exists()
    report=open_backup(enc,dest);assert report['records']==1 and report['documents_verified']==1 and report['revoked_sessions']==1
    with sqlite3.connect(src) as db:assert db.execute('SELECT count(*) FROM pilot_sessions').fetchone()[0]==1
    with sqlite3.connect(dest) as db:assert db.execute('SELECT count(*) FROM pilot_sessions').fetchone()[0]==0
    for f,args in [(seal,(src,enc)),(open_backup,(enc,dest)),(provision,())]:
        try:f(*args);raise AssertionError('overwrite accepted')
        except FileExistsError:pass
    print('PASS RC4 encrypted full backup: actual vault blob and metadata, independent keys, tag validation, tamper rejection, original intact, sessions revoked, no overwrite.')
