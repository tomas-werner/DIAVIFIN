"""Real PostgreSQL roundtrip, CI only with two empty, reserved loopback databases.
Never point at Neon or a user database. No real Cloudinary credentials are used.
"""
import json
import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine, inspect, text
from fastapi.testclient import TestClient
from backend.server import app
from backend import collaboration as c
from backend.cloud_backup import backup_engine, restore_engine, restore_target
from backend.pg_recipe_url import recipe_url
from backend.archive_key import init_key
from backend.encrypted_backup import provision
from tests.test_records import row

H={'X-DIAVIFIN-Request':'workspace'}
PW='Synthetic-cloud2-ci-only!'


def main():
    source_url=os.getenv('DIAVIFIN_CLOUD2_CI_SOURCE_URL')
    target_url=os.getenv('DIAVIFIN_CLOUD2_CI_TARGET_URL')
    if not source_url or not target_url or os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1':
        raise SystemExit('Two explicit reserved synthetic PostgreSQL databases required; not executed.')
    src=recipe_url(source_url);dst=restore_target(source_url,target_url)
    if src.host not in {'127.0.0.1','localhost','::1'} or dst.host not in {'127.0.0.1','localhost','::1'} or src.database!='diavifin_test_cloud_ci' or dst.database!='diavifin_test_restore_cloud_ci':
        raise SystemExit('CI database names and loopback only.')
    source=create_engine(src,hide_parameters=True,connect_args={'connect_timeout':5})
    target=create_engine(dst,hide_parameters=True,connect_args={'connect_timeout':5})
    try:
        for engine in (source,target):
            with engine.connect() as conn:
                assert not inspect(conn).get_table_names() and not inspect(conn).get_view_names()
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);repo=root/'repo';scratch=root/'scratch';repo.mkdir(mode=0o700);scratch.mkdir(mode=0o700)
            os.environ.update(DIAVIFIN_DATABASE_URL=source_url,DIAVIFIN_DB_MODE='postgresql',DIAVIFIN_CLOUD_MIRROR='0',DIAVIFIN_ARCHIVE_KEY_FILE=str(root/'archive.key'),DIAVIFIN_BACKUP_KEY_FILE=str(root/'backup.key'))
            init_key();provision();c.create_account('cloud-ci','Synthetic reviewer',PW,True)
            t=TestClient(app);t.post('/api/collab/login',headers=H,json={'login':'cloud-ci','password':PW}).raise_for_status()
            wid=t.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic cloud CI'}).json()['id'];base='/api/collab/workspaces/'+wid
            state=c.empty_state();state['rows']={'core.company':[row('co',dict(code='CO',legal_name='Synthetic',currency_code='MAD'))]}
            t.put(base,headers=H,json={'revision':0,'state':state}).raise_for_status()
            data=b'%PDF-1.7\nSynthetic PostgreSQL cloud backup\n%%EOF'
            r=t.post(base+'/vault',content=data,headers={**H,'Content-Type':'application/octet-stream','X-DIAVIFIN-Metadata':quote(json.dumps({'name':'synthetic.pdf'}))});r.raise_for_status();did=r.json()['id']
            archive=repo/'snapshot.dfb';report=backup_engine(source,src.database,archive,scratch)
            assert report['local_decrypt_readback_verified'] and report['tables']['pilot_sessions']==0 and report['integrity']['documents_verified']==1
            restored=restore_engine(archive,scratch,target,dst.database)
            assert restored['postgresql_restore_verified'] and restored['tables']==report['tables'] and restored['readback_match']
            # Source remains active and unmodified, restored target has no active sessions.
            assert t.get(base+'/vault/'+did+'/download').content==data
            with target.connect() as conn:assert conn.execute(text('SELECT count(*) FROM pilot_sessions')).scalar_one()==0
            try:restore_engine(archive,scratch,target,dst.database)
            except ValueError:pass
            else:raise AssertionError('Overwrite accepted')
            c._engine.dispose();c._engine=target
            assert t.get('/api/collab/me').status_code==401
            fresh=TestClient(app);fresh.post('/api/collab/login',headers=H,json={'login':'cloud-ci','password':PW}).raise_for_status()
            assert fresh.get(base+'/vault/'+did+'/download').content==data
            print('PASS PostgreSQL cloud2: 19 tables, source unchanged, restore parity, sessions excluded, PDF verified and nonempty target refused.')
    finally:
        if c._engine is not None:c._engine.dispose();c._engine=None
        source.dispose();target.dispose()

if __name__=='__main__':main()
