"""RC32.1 lot 2: corruption detection, rollback, and stable pagination.
SQLite by default; PostgreSQL only in a dedicated disposable recipe database.
"""
import copy, json, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from sqlalchemy import select, update, delete, insert, func
from sqlalchemy.engine import make_url
from backend import collaboration as c
from backend.server import app
from tests.test_records import row

H={'X-DIAVIFIN-Request':'workspace'}
B='/api/collab'
PW='Synthetic-lot2-only-123!'


def main():
    with tempfile.TemporaryDirectory() as td:
        pg=os.environ.get('DIAVIFIN_TEST_DATABASE_URL')
        if pg:
            u=make_url(pg)
            assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1' and u.drivername=='postgresql+psycopg' and (u.database or '').startswith('diavifin_test_')
        os.environ['DIAVIFIN_DATABASE_URL']=pg or 'sqlite:///'+str(Path(td)/'repo.sqlite3')
        db=c.engine()
        with db.connect() as conn:
            assert conn.execute(select(func.count()).select_from(c.users)).scalar_one()==0
        admin=c.create_account('repo-admin','Synthetic admin',PW,True)
        uid=c.create_account('repo-view','Synthetic viewer',PW)
        def login(name):
            t=TestClient(app);t.post(B+'/login',headers=H,json={'login':name,'password':PW}).raise_for_status();return t
        a,v=login('repo-admin'),login('repo-view')
        wid=a.post(B+'/admin/workspaces',headers=H,json={'label':'Synthetic repository'}).json()['id'];url=B+'/workspaces/'+wid
        a.put(B+'/admin/workspaces/'+wid+'/members',headers=H,json={'user_id':uid,'role':'viewer'}).raise_for_status()
        a.put(B+'/admin/workspaces/'+wid+'/members/'+uid+'/read-policy',headers=H,json={'mode':'filtered','forms':{'core.establishment':['name']},'approved_only':True}).raise_for_status()
        s=c.empty_state();s['rows']={'core.company':[row('co',{'code':'CO','legal_name':'Synthetic'})],'core.establishment':[row('one',{'code':'E1','name':'CONFIDENTIAL-DRAFT'},'co'),row('two',{'code':'E2','name':'Other draft'},'co')]}
        a.put(url,headers=H,json={'revision':0,'state':s}).raise_for_status()
        orig=a.get(url).json();assert orig['revision']==1
        q=a.get(url+'/records',params={'limit':1,'expected_workspace_revision':1});q.raise_for_status();assert q.json()['workspace_revision']==1
        # A new revision invalidates a subsequent page, not the first-page refresh.
        changed=copy.deepcopy(orig['state']);changed['rows']['core.establishment'][0]['values']['name']='CONFIDENTIAL-DRAFT-2'
        a.put(url,headers=H,json={'revision':1,'state':changed}).raise_for_status()
        assert a.get(url+'/records',params={'limit':1,'offset':1,'expected_workspace_revision':1}).status_code==409
        assert a.get(url+'/records',params={'limit':1,'expected_workspace_revision':2}).status_code==200
        orig=a.get(url).json(); assert orig['revision']==2
        def save_attempt():
            candidate=copy.deepcopy(orig['state']);candidate['rows']['core.establishment'][1]['values']['name']='Not saved'
            return a.put(url,headers=H,json={'revision':2,'state':candidate})
        def reject_all():
            for response in (a.get(url),a.get(url+'/records'),a.get(url+'/records/one/history'),a.get(url+'/history'),a.get(url+'/history/1'),v.get(url+'/filtered/records',params={'form_code':'core.establishment'}),save_attempt()):
                assert response.status_code==503,(response.status_code,response.text)
                assert 'CONFIDENTIAL' not in response.text
            with db.connect() as conn:
                assert conn.execute(select(c.spaces.c.revision).where(c.spaces.c.id==wid)).scalar_one()==2
        idx=c.record_index;ev=c.record_events;cp=c.index_checkpoints;vs=c.versions
        def corrupt(table,cond,values):
            with db.begin() as conn:
                old=dict(conn.execute(select(table).where(*cond)).mappings().one());conn.execute(update(table).where(*cond).values(**values))
            try:reject_all()
            finally:
                with db.begin() as conn:conn.execute(update(table).where(*cond).values(**old))
        ri=(idx.c.workspace_id==wid,idx.c.record_id=='one'); re=(ev.c.workspace_id==wid,ev.c.record_id=='one',ev.c.revision==2)
        corrupt(idx,ri,{'status':'approved'}) # would expose a draft through filtered API
        corrupt(idx,ri,{'payload':'{}'})
        corrupt(idx,ri,{'revision':1}) # old event still exists
        corrupt(ev,re,{'payload':'{}'})
        corrupt(cp,(cp.c.workspace_id==wid,),{'revision':1})
        corrupt(vs,(vs.c.workspace_id==wid,vs.c.revision==2),{'state':'{}'})
        # A valid account can still be the wrong author, even for an old event.
        corrupt(ev,re,{'actor_id':uid})
        older=(ev.c.workspace_id==wid,ev.c.record_id=='one',ev.c.revision==1)
        corrupt(ev,older,{'actor_id':uid})
        # The current row is sound, but a superseded payload cannot be returned.
        with db.begin() as conn:
            saved_payload=conn.execute(select(ev.c.payload).where(*older)).scalar_one()
            conn.execute(update(ev).where(*older).values(payload='{}'))
        try:
            for path in ('/records/one/history','/history/1'):
                assert a.get(url+path).status_code==503
            assert a.get(url+'/history/2').status_code==200
            assert a.get(url+'/history/999').status_code==404
        finally:
            with db.begin() as conn:
                conn.execute(update(ev).where(*older).values(payload=saved_payload))
        print('PASS: historical payload checked at its originating revision')
        cond=(vs.c.workspace_id==wid,vs.c.revision==1)
        with db.begin() as conn:
            saved=dict(conn.execute(select(vs).where(*cond)).mappings().one())
            conn.execute(delete(vs).where(*cond))
        try:reject_all()
        finally:
            with db.begin() as conn:conn.execute(insert(vs).values(**saved))
        # Missing current index row.
        with db.begin() as conn:
            old=dict(conn.execute(select(idx).where(*ri)).mappings().one());conn.execute(delete(idx).where(*ri))
        try:reject_all()
        finally:
            with db.begin() as conn:conn.execute(insert(idx).values(**old))
        # Unexpected newer event, even though current index is intact.
        with db.begin() as conn:
            data=dict(conn.execute(select(ev).where(*re)).mappings().one());conn.execute(insert(ev).values(**(data|{'revision':3})))
        try:reject_all()
        finally:
            with db.begin() as conn:conn.execute(delete(ev).where(ev.c.workspace_id==wid,ev.c.record_id=='one',ev.c.revision==3))
        # Missing checkpoint must not recreate the index over existing history.
        with db.begin() as conn:conn.execute(delete(cp).where(cp.c.workspace_id==wid))
        try:reject_all()
        finally:
            with db.begin() as conn:conn.execute(insert(cp).values(workspace_id=wid,revision=2))
        # Inject divergence during a valid transaction; post-write check rolls back
        # the snapshot, revision, event, index and checkpoint together.
        original=c.index_changes
        def faulty(conn,*args,**kwargs):
            original(conn,*args,**kwargs);conn.execute(update(idx).where(idx.c.workspace_id==wid,idx.c.record_id=='two').values(payload='{}'))
        c.index_changes=faulty
        try:assert save_attempt().status_code==503
        finally:c.index_changes=original
        assert a.get(url).json()==orig
        def faulty_actor(conn,*args,**kwargs):
            original(conn,*args,**kwargs)
            conn.execute(update(ev).where(ev.c.workspace_id==wid,ev.c.revision==3).values(actor_id=uid))
        c.index_changes=faulty_actor
        try:assert save_attempt().status_code==503
        finally:c.index_changes=original
        assert a.get(url).json()==orig
        history=a.get(url+'/records/one/history').json()
        assert [(h['revision'],h['actor']) for h in history]==[(2,'Synthetic admin'),(1,'Synthetic admin')]
        with db.connect() as conn:
            assert conn.execute(select(func.count()).select_from(vs).where(vs.c.workspace_id==wid,vs.c.revision==3)).scalar_one()==0
            assert conn.execute(select(func.count()).select_from(ev).where(ev.c.workspace_id==wid,ev.c.revision==3)).scalar_one()==0
        assert v.get(url+'/filtered/records',params={'form_code':'core.establishment'}).json()['rows']==[]
        from unittest.mock import patch
        record=copy.deepcopy(orig['state']['rows']['core.establishment'][1])
        record['values']['name']='Rejected edit'
        change=dict(form_code='core.establishment',record=record,expected_revision=1)
        batch=dict(base_revision=2,changes=[change])
        for bad in (dict(batch,base_revision='2'),dict(batch,actor_id=uid),
                    dict(batch,changes=[dict(change,expected_revision=True)]),
                    dict(batch,changes=[dict(change,actor_id=uid)])):
            assert a.patch(url+'/records',headers=H,json=bad).status_code==422
        for bad in (dict(revision=2,state=orig['state'],actor_id=uid),
                    dict(revision='2',state=orig['state'])):
            assert a.put(url,headers=H,json=bad).status_code==422
        # Simulate session expiry between dependency authentication and lock acquisition.
        original_lock=c.lock_accounts
        def expire(conn,*ids):
            original_lock(conn,*ids)
            conn.execute(update(c.sessions).where(c.sessions.c.user_id==admin).values(expires=0))
        with patch.object(c,'lock_accounts',side_effect=expire):
            assert save_attempt().status_code==401
            assert a.patch(url+'/records',headers=H,json=batch).status_code==401
        assert a.get(url).json()==orig
        print('PASS authenticated PUT and PATCH: expiry after lock, strict revisions and author override rejection')
        save_attempt().raise_for_status();assert a.get(url).json()['revision']==3
        from backend.migrate_records import verify_all
        assert verify_all()['records']==3
        # The current index is unaffected by losing revision zero or a
        # superseded event. The operator audit must still reject either gap.
        for table, cond in ((vs, (vs.c.workspace_id == wid, vs.c.revision == 0)), (ev, older)):
            with db.begin() as conn:
                original = dict(conn.execute(select(table).where(*cond)).mappings().one())
                assert conn.execute(delete(table).where(*cond)).rowcount == 1
            try:
                verify_all()
            except RuntimeError as exc:
                assert isinstance(exc.__cause__, ValueError) and 'Historique incomplet' in str(exc.__cause__)
            else:
                raise AssertionError('Operator audit accepted a missing revision or event')
            finally:
                with db.begin() as conn:
                    conn.execute(insert(table).values(**original))
        assert verify_all()['records'] == 3
        print('PASS operator audit: missing origin and superseded change rejected')
        print('PASS: twelve preexisting corruptions rejected, two post-write faults rolled back, filtered draft protection, revision-bound pagination, clean recovery; '+db.dialect.name)
        db.dispose();c._engine=None
if __name__=='__main__':main()
