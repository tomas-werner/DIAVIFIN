"""Local algorithm test. No claim of PostgreSQL execution."""
import hashlib,json,os,sqlite3,sys,tempfile
from pathlib import Path
from urllib.parse import quote
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine,event
from fastapi.testclient import TestClient
from backend.server import app
from backend import collaboration as c
from backend.archive_key import init_key
from backend.pilot_transfer import verified_source,copy_into
from backend.pilot_reconciliation import reconcile,check
from backend.pg_recipe_url import supported_recipe_version
from backend.backup import backup
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'}

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def reject(fn):
    try:fn()
    except (ValueError,RuntimeError):return
    raise AssertionError('Expected refusal')

def main():
    for version in (160000,160012,169999,180000,180007,189999):
        assert supported_recipe_version(version)
    for version in (159999,170000,179999,190000,None,True,'180007',180007.0):
        assert not supported_recipe_version(version)
    with tempfile.TemporaryDirectory() as td:
        d=Path(td);source=d/'source.sqlite3';target=d/'candidate.sqlite3'
        os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(source)
        os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(d/'archive.key');init_key()
        c.create_account('parity-admin','Synthetic parity admin','Synthetic-parity-1!',True)
        client=TestClient(app);client.post('/api/collab/login',headers=H,json={'login':'parity-admin','password':'Synthetic-parity-1!'}).raise_for_status()
        wid=client.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic parity'}).json()['id'];url='/api/collab/workspaces/'+wid
        state=c.empty_state();state['rows']={'core.company':[row('co',{'code':'TEST','legal_name':'Synthetic company','currency_code':'MAD'})]}
        client.put(url,headers=H,json={'revision':0,'state':state}).raise_for_status()
        client.post(url+'/vault',headers={**H,'Content-Type':'application/octet-stream','X-DIAVIFIN-Metadata':quote(json.dumps({'name':'test.pdf','category':'other','scope':'team','reference':'TEST'}))},content=b'%PDF-1.7\nSynthetic fixture\n%%EOF').raise_for_status()
        c.engine().dispose();before=sha(source)
        db=create_engine('sqlite:///'+str(target))
        @event.listens_for(db,'connect')
        def fk(conn,_):conn.execute('PRAGMA foreign_keys=ON')
        with verified_source(source) as (src,_):copy_into(src,db)
        before_target=sha(target)
        report=reconcile(source,db)
        assert report['content_parity'] and report['tables_checked']==report['tables_matched']==19 and report['sessions_empty']
        assert report['source_sessions_revoked_in_copy']>0 and report['target_dialect']=='sqlite'
        assert not report['production_authorized'] and not report['normalized_migration_validated']
        assert 'Synthetic company' not in json.dumps(report) and str(source) not in json.dumps(report)
        assert sha(source)==before and sha(target)==before_target
        with db.connect() as conn:assert conn.exec_driver_sql('PRAGMA query_only').scalar_one()==0
        # Same row count, changed content: detected, no mutation by verifier.
        with db.begin() as conn:conn.exec_driver_sql("UPDATE pilot_users SET name='Altered'")
        altered=sha(target);report=reconcile(source,db)
        assert report['status']=='divergent' and report['source_rows']==report['target_rows']
        assert {r['table'] for r in report['tables'] if not r['content_match']}=={'pilot_users'}
        assert sha(target)==altered and sha(source)==before
        with db.begin() as conn:conn.exec_driver_sql("UPDATE pilot_users SET name='Synthetic parity admin'")
        assert reconcile(source,db)['content_parity']
        # Document tampering is detected even if all row counts agree.
        with db.begin() as conn:conn.exec_driver_sql("UPDATE pilot_vault_documents SET ciphertext=X'0102'")
        report=reconcile(source,db);assert not report['content_parity']
        assert {r['table'] for r in report['tables'] if not r['content_match']}=={'pilot_vault_documents'}
        # Copy a source session to target; never normalize it away on target.
        with sqlite3.connect(source) as s,sqlite3.connect(target) as t:
            vals=s.execute('SELECT * FROM pilot_sessions').fetchone();assert vals
            t.execute('INSERT INTO pilot_sessions VALUES ('+','.join('?'*len(vals))+')',vals)
        assert not reconcile(source,db)['sessions_empty']
        with db.begin() as conn:conn.exec_driver_sql('ALTER TABLE pilot_users ADD COLUMN extra TEXT')
        reject(lambda:reconcile(source,db))
        db.dispose()
        # Corrupt source is rejected, not treated as a baseline.
        bad=d/'bad.sqlite3';backup(source,bad)
        with sqlite3.connect(bad) as conn:conn.execute("UPDATE pilot_records SET payload='{}'")
        db2=create_engine('sqlite:///'+str(target));reject(lambda:reconcile(bad,db2));db2.dispose()
        os.environ.pop('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST',None)
        reject(lambda:check(source,'postgresql+psycopg://user:pw@localhost/diavifin_test_x'))
        os.environ['DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST']='1'
        reject(lambda:check(source,'postgresql+psycopg://user:pw@localhost/production'))
        print('PASS RC31.6: 19-table independent parity, session refusal, same-count divergence, vault corruption, schema drift, source integrity, read-only and no production.')

if __name__=='__main__':main()
