"""Measured synthetic pilot batching, rollback, contention and bounded resources.
Optional PostgreSQL: use an EMPTY isolated disposable recipe database only.
"""
import copy
import json
import math
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select, update
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import DBAPIError, TimeoutError
from backend import collaboration as c
from backend.cloud_config import ConfigError
from backend.db_runtime import failure_status, runtime_limits
from backend.pg_recipe_url import recipe_url
from backend.server import app
from tests.test_records import row

H={'X-DIAVIFIN-Request':'workspace'}
BASE='/api/collab'
PW='Synthetic-test-rc10-only!'


def config_checks():
    defaults=runtime_limits({})
    assert (defaults.pool_size,defaults.max_overflow,defaults.pool_timeout)==(5,3,5)
    for override in ({'DIAVIFIN_DB_POOL_SIZE':'0'},{'DIAVIFIN_DB_MAX_OVERFLOW':'999'},
                     {'DIAVIFIN_DB_POOL_TIMEOUT_SECONDS':'NaN'},{'DIAVIFIN_DB_LOCK_TIMEOUT_MS':'10000000'},
                     {'DIAVIFIN_DB_STATEMENT_TIMEOUT_MS':'1000'},{'DIAVIFIN_DB_POOL_SIZE':'3; DROP'}):
        try:runtime_limits(override)
        except ConfigError:pass
        else:raise AssertionError('Invalid limits accepted')
    options=defaults.engine_options('postgresql+psycopg://synthetic:fixture@localhost/diavifin_test_fixture')
    assert options['connect_args']['options']=='-c lock_timeout=10000 -c statement_timeout=60000'
    assert 'FOR NO KEY UPDATE' in str(select(c.spaces.c.id).with_for_update(key_share=True).compile(dialect=postgresql.dialect()))
    for state in ('40001','40P01','55P03','57014','08006'):
        assert failure_status(DBAPIError('private SQL',{},SimpleNamespace(sqlstate=state)))==503
    assert failure_status(DBAPIError('private SQL',{},SimpleNamespace(sqlstate='23505')))==500
    assert failure_status(TimeoutError('private sentinel'))==503


def main():
    config_checks()
    pg=os.getenv('DIAVIFIN_TEST_DATABASE_URL')
    if pg:
        assert os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1'
        recipe_url(pg)
    with tempfile.TemporaryDirectory() as td:
        os.environ.update(DIAVIFIN_DB_MODE='postgresql' if pg else 'sqlite',
                          DIAVIFIN_DATABASE_URL=pg or 'sqlite:///'+str(Path(td)/'runtime.sqlite3'),
                          DIAVIFIN_DB_POOL_SIZE='2', DIAVIFIN_DB_MAX_OVERFLOW='0',
                          DIAVIFIN_DB_POOL_TIMEOUT_SECONDS='1', DIAVIFIN_DB_LOCK_TIMEOUT_MS='250',
                          DIAVIFIN_DB_STATEMENT_TIMEOUT_MS='10000')
        db=c.engine()
        try:
            with db.connect() as conn:
                assert conn.execute(select(func.count()).select_from(c.users)).scalar_one()==0,'Fresh synthetic database required'
                if pg:
                    assert conn.exec_driver_sql('SHOW lock_timeout').scalar_one()=='250ms'
                    assert conn.exec_driver_sql('SHOW statement_timeout').scalar_one()=='10s'
                else:assert conn.exec_driver_sql('PRAGMA busy_timeout').scalar_one()==250
            uid=c.create_account('rc10-admin','Synthetic',PW,True)
            client=TestClient(app)
            client.post(BASE+'/login',headers=H,json={'login':'rc10-admin','password':PW}).raise_for_status()
            wid=client.post(BASE+'/admin/workspaces',headers=H,json={'label':'Synthetic RC10'}).json()['id']
            url=BASE+'/workspaces/'+wid
            state=c.empty_state()
            state['rows']={'core.company':[row('co',{'code':'RC10','legal_name':'Synthetic'})],
                           'core.establishment':[row(f'e{i}',{'code':f'E{i}','name':f'Synthetic {i}'},'co') for i in range(1000)]}
            calls={'records':0,'events':0}
            def observe(conn,cursor,statement,params,context,executemany):
                if statement.startswith('INSERT INTO pilot_records '):calls['records']+=1
                if statement.startswith('INSERT INTO pilot_record_events '):calls['events']+=1
            event.listen(db,'before_cursor_execute',observe)
            try:client.put(url,headers=H,json={'revision':0,'state':state}).raise_for_status()
            finally:event.remove(db,'before_cursor_execute',observe)
            expected=math.ceil(1001/c.RECORD_BATCH_SIZE)
            assert calls=={'records':expected,'events':expected},calls
            before=client.get(url).json()
            assert before['revision']==1 and len(before['row_revisions'])==1001
            # Equivalent legacy whitespace/key ordering remains valid.
            first=before['state']['rows']['core.establishment'][0]
            with db.begin() as conn:
                conn.execute(update(c.record_index).where(c.record_index.c.workspace_id==wid,c.record_index.c.record_id=='e0').values(payload=json.dumps(first,sort_keys=True,indent=2)))
            assert client.get(url).json()==before
            # Real PK violation in the second batch; no first-batch residue.
            candidate=copy.deepcopy(before['state'])
            candidate['rows']['core.establishment']+= [row(f'n{i}',{'code':f'N{i}','name':f'New {i}'},'co') for i in range(260)]
            original=c.flush_record_batch; batches=[0]
            def faulty(conn,records,events):
                if events:
                    batches[0]+=1
                    if batches[0]==2:events.append(dict(events[0]))
                return original(conn,records,events)
            c.flush_record_batch=faulty
            try:
                rejected=client.put(url,headers=H,json={'revision':1,'state':candidate})
                assert rejected.status_code==500,(rejected.status_code,rejected.text)
                assert 'pilot_record_events' not in rejected.text and 'INSERT' not in rejected.text
            finally:c.flush_record_batch=original
            assert batches[0]==2 and client.get(url).json()==before
            with db.connect() as conn:
                for table in (c.record_index,c.record_events):
                    assert conn.execute(select(func.count()).select_from(table).where(table.c.workspace_id==wid)).scalar_one()==1001
                assert conn.execute(select(c.index_checkpoints.c.revision).where(c.index_checkpoints.c.workspace_id==wid)).scalar_one()==1
            # Actual database lock wait: a second API request must fail safely.
            with db.begin() as held:
                c.serialize_workspace(held,wid)
                res=client.get(url)
                assert res.status_code==503,(res.status_code,res.text)
                assert 'verifier le resultat' in res.text
            assert client.get(url).json()==before
            # Real pool exhaustion (2 checked-out connections, no overflow).
            with db.connect(),db.connect():
                res=client.get(url)
                assert res.status_code==503,(res.status_code,res.text)
            assert client.get(url).json()==before
            client.put(url,headers=H,json={'revision':1,'state':candidate}).raise_for_status()
            after=client.get(url).json()
            assert after['revision']==2 and len(after['row_revisions'])==1261
            from backend.migrate_records import verify_all
            assert verify_all()['records']==1261
            print('PASS RC10 '+json.dumps({'backend':db.dialect.name,'initial_records':1001,
                'insert_dbapi_calls':sum(calls.values()),'record_insert_calls':calls['records'],
                'event_insert_calls':calls['events'],'previous_algorithm_calls':2002,
                'rollback_after_second_batch':True,'lock_503':True,'pool_503':True,
                'final_records':1261,'legacy_payload_accepted':True,'production_authorized':False},sort_keys=True))
        finally:
            db.dispose();c._engine=None


if __name__=='__main__':main()
