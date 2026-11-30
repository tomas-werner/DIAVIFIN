"""V0.4 transaction, migration and concurrency recipe using synthetic data only.
Default SQLite. Optional fresh PostgreSQL database named diavifin_test_*.
"""
import os,sys,tempfile,copy,concurrent.futures,threading,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from sqlalchemy import select,delete,func
from sqlalchemy.engine import make_url
from backend import collaboration as c
from backend.server import app

H={'X-DIAVIFIN-Request':'workspace'};BASE='/api/collab'

def row(rid,values,company='',year=''):
    return dict(id=rid,values=values,company=company,year=year,status='draft',version=1,created='2026-01-01',updated='2026-01-01')

def main():
    with tempfile.TemporaryDirectory() as td:
        pg=os.environ.get('DIAVIFIN_TEST_DATABASE_URL')
        if pg:
            u=make_url(pg)
            assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1' and u.drivername=='postgresql+psycopg' and (u.database or '').startswith('diavifin_test_'), 'PostgreSQL: fresh dedicated test database and explicit opt-in required'
        os.environ['DIAVIFIN_DATABASE_URL']=pg or 'sqlite:///'+str(Path(td)/'records.sqlite3')
        engine=c.engine()
        with engine.connect() as conn:assert conn.execute(select(func.count()).select_from(c.users)).scalar_one()==0,'Base de recette non vide'
        admin=c.create_account('admin-rec','Admin de recette','Synthetic-test-1!',True)
        uid1=c.create_account('edit-one','Analyste A','Synthetic-test-2!')
        uid2=c.create_account('edit-two','Analyste B','Synthetic-test-3!')
        uid3=c.create_account('reader-rec','Lecteur','Synthetic-test-4!')
        uid4=c.create_account('outside-rec','Hors dossier','Synthetic-test-5!')
        def login(name,password):
            t=TestClient(app);t.post(BASE+'/login',headers=H,json={'login':name,'password':password}).raise_for_status();return t
        a=login('admin-rec','Synthetic-test-1!');e=login('edit-one','Synthetic-test-2!');f=login('edit-two','Synthetic-test-3!');v=login('reader-rec','Synthetic-test-4!');o=login('outside-rec','Synthetic-test-5!')
        wid=a.post(BASE+'/admin/workspaces',headers=H,json={'label':'Recette V0.4'}).json()['id'];url=BASE+'/workspaces/'+wid
        for uid,role in [(uid1,'editor'),(uid2,'editor'),(uid3,'viewer')]:a.put(BASE+'/admin/workspaces/'+wid+'/members',headers=H,json={'user_id':uid,'role':role}).raise_for_status()
        s=c.empty_state();s['rows']={'core.company':[row('co',{'code':'C','legal_name':'Société fictive'})],'core.fiscal_year':[row('fy',{'label':'2026','start_date':'2026-01-01','end_date':'2026-12-31'},'co')],'core.establishment':[row('r1',{'code':'E1','name':'Agence 1'},'co'),row('r2',{'code':'E2','name':'Agence 2'},'co')]}
        e.put(url,headers=H,json={'revision':0,'state':s}).raise_for_status()
        # Simulate exact V0.3b layout: original snapshots exist, V0.4 tables empty.
        # No deletion or update of the source workspace or historical versions.
        with engine.begin() as conn:
            for table in (c.record_events,c.record_index,c.index_checkpoints):conn.execute(delete(table).where(table.c.workspace_id==wid))
        migrated=v.get(url);migrated.raise_for_status();assert migrated.json()['state']==s
        assert migrated.json()['row_revisions']=={'co':1,'fy':1,'r1':1,'r2':1}
        history=v.get(url+'/records/r1/history').json();assert len(history)==1 and history[0]['action']=='baseline'
        assert v.get(url).json()==migrated.json() # idempotent
        assert o.get(url+'/records').status_code==404 and o.get(url+'/records/r1/history').status_code==404
        assert v.get(url+'/records?form_code=core.establishment&limit=1').json()['total']==2
        assert len(v.get(url+'/records?form_code=core.establishment&limit=1&offset=1').json()['records'])==1
        def change(r,expected,form='core.establishment'):
            return {'form_code':form,'record':r,'expected_revision':expected}
        def patch(t,base,changes,expected=200):
            resp=t.patch(url+'/records',headers=H,json={'base_revision':base,'changes':changes});assert resp.status_code==expected,(expected,resp.status_code,resp.text);return resp.json()
        r1,r2=copy.deepcopy(s['rows']['core.establishment']);r1['values']['name']='Agence 1 A';r2['values']['name']='Agence 2 B'
        patch(v,1,[change(r1,1)],403);patch(o,1,[change(r1,1)],404)
        # Two real concurrent requests at the same base revision. Disjoint rows merge.
        barrier=threading.Barrier(2)
        def parallel(t,r):barrier.wait();return patch(t,1,[change(r,1)])
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            x=pool.submit(parallel,e,r1);y=pool.submit(parallel,f,r2);out=[x.result(),y.result()]
        assert sorted(d['revision'] for d in out)==[2,3]
        live=e.get(url).json();assert [r['values']['name'] for r in live['state']['rows']['core.establishment']]==['Agence 1 A','Agence 2 B']
        rev=live['row_revisions'];print('PASS: baseline migration, pagination, permission checks, concurrent disjoint row saves')
        # A conflicting row makes an entire batch fail (including new rows).
        r3=row('r3',{'code':'E3','name':'Ne pas créer'},'co')
        rejected=patch(f,1,[change(r1,1),change(r3,None)],409);assert rejected['detail']['record_ids']==['r1'];assert e.get(url).json()['revision']==3
        assert v.get(url+'/records/r3/history').status_code==404
        invalid=copy.deepcopy(r2);invalid['company']='elsewhere';patch(e,3,[change(r3,None),change(invalid,rev['r2'])],422);assert e.get(url).json()['revision']==3
        invalid=copy.deepcopy(r3);invalid['company']='';patch(e,3,[change(invalid,None)],422)
        # Same-row concurrent conflict: exactly one succeeds, the other is 409.
        barrier=threading.Barrier(2)
        def same(t,name):
            z=copy.deepcopy(r1);z['values']['name']=name;barrier.wait();return t.patch(url+'/records',headers=H,json={'base_revision':3,'changes':[change(z,rev['r1'])]}).status_code
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            x=pool.submit(same,e,'A');y=pool.submit(same,f,'B');assert sorted([x.result(),y.result()])==[200,409]
        live=e.get(url).json();assert live['revision']==4
        # Archive, filter, restore and audit attribution.
        r2=next(r for r in live['state']['rows']['core.establishment'] if r['id']=='r2');r2['deleted']='2026-01-01T00:00:00Z'
        z=patch(e,4,[change(r2,live['row_revisions']['r2'])]);assert z['revision']==5
        assert v.get(url+'/records?form_code=core.establishment').json()['total']==1
        assert v.get(url+'/records?form_code=core.establishment&include_deleted=true').json()['total']==2
        del r2['deleted'];z=patch(f,5,[change(r2,5)]);assert z['revision']==6
        h=v.get(url+'/records/r2/history').json();assert [x['action'] for x in h[:2]]==['restore','archive'];assert h[0]['actor']=='Analyste B'
        # Draft -> submitted -> reviewed -> approved, actor separation and lock.
        r2['status']='submitted';patch(e,6,[change(r2,6)]);r2['status']='reviewed';patch(e,7,[change(r2,7)],403);patch(a,7,[change(r2,7)]);r2['status']='approved';patch(a,8,[change(r2,8)]);r2['values']['name']='Interdit';patch(e,9,[change(r2,9)],422)
        print('PASS: atomic rollback, same-row conflict, archive/restore, audit authors, approval and immutable approved rows')
        # Stale patch across changes of the fiscal context must fail, even when the record is disjoint.
        before=e.get(url).json();fresh=copy.deepcopy(before['state']);fresh['rows']['core.fiscal_year'].append(row('fy2',{'label':'2027'},'co'));e.put(url,headers=H,json={'revision':9,'state':fresh}).raise_for_status()
        patch(e,9,[change(r3,None)],409)
        # All record index contents must match compatibility snapshot.
        from backend.migrate_records import verify_all
        result=verify_all();assert result['workspaces']==1 and result['records']==5,result
        c._engine.dispose();c._engine=None
        assert e.get(url).json()['revision']==10
        print('PASS: stale context guard, persisted index, full index verification after mixed snapshot/delta writes')
        c._engine.dispose();c._engine=None
if __name__=='__main__':main()
