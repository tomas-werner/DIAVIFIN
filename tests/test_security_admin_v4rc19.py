"""RC19 account lifecycle, session invalidation, atomic audit, stale request refusal."""
import os,sys,tempfile,time
from pathlib import Path
from unittest.mock import patch
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select,insert,func,create_engine,inspect
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.server import app
from backend import collaboration as c

B='/api/collab'; H={'X-DIAVIFIN-Request':'workspace'}; PW='Synthetic-rc19-password!'

def check(r,status):
    assert r.status_code==status,(r.status_code,r.text[:400]);return r.json()

def login(name):
    t=TestClient(app);check(t.post(B+'/login',headers=H,json={'login':name,'password':PW}),200);return t

def main():
    with tempfile.TemporaryDirectory() as td:
        pg=os.getenv('DIAVIFIN_TEST_DATABASE_URL')
        if pg:
            from backend.pg_recipe_url import recipe_url
            url=recipe_url(pg)
            assert os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1' and url.host in {'127.0.0.1','localhost','::1'} and url.database=='diavifin_test_rc19_security'
            probe=create_engine(url)
            try:
                with probe.connect() as conn:assert not inspect(conn).get_table_names(schema='public'),'Empty synthetic DB required'
            finally:probe.dispose()
        os.environ.update(DIAVIFIN_DB_MODE='postgresql' if pg else 'sqlite',DIAVIFIN_DATABASE_URL=pg or 'sqlite:///'+str(Path(td)/'security.sqlite3'))
        aid=c.create_account('rc19-admin','Synthetic admin',PW,True)
        other=c.create_account('rc19-peer','Synthetic protected admin',PW,True)
        admin=login('rc19-admin'); admin2=login('rc19-admin')
        peer=login('rc19-peer')
        u=check(admin.post(B+'/admin/users',headers=H,json={'login':'rc19-editor','name':'Synthetic editor','password':PW}),200)['id']
        with patch.object(c,'admin_event',side_effect=HTTPException(503,'Synthetic audit failure')):
            check(admin.post(B+'/admin/users',headers=H,json={'login':'rc19-rollback','name':'Synthetic rollback','password':PW}),503)
        with c.engine().connect() as conn:
            assert conn.execute(select(c.users.c.id).where(c.users.c.login=='rc19-rollback')).first() is None
        editor=login('rc19-editor'); editor2=login('rc19-editor')
        w=check(admin.post(B+'/admin/workspaces',headers=H,json={'label':'Synthetic workspace'}),200)['id']
        check(admin.put(B+'/admin/workspaces/'+w+'/members',headers=H,json={'user_id':u,'role':'editor'}),200)
        with c.engine().begin() as conn:
            conn.execute(insert(c.sessions).values(digest='f'*64,user_id=u,expires=int(time.time())-1))
        summary=check(editor.get(B+'/me/sessions'),200);assert summary['active_sessions']==2 and summary['latest_expiry']>time.time()
        panel=check(admin.get(B+'/admin'),200);assert next(x for x in panel['users'] if x['id']==u)['active_sessions']==2
        for k in ['password','digest','ciphertext','nonce','f'*64]:assert k not in str(panel)
        url=B+'/admin/users/'+u+'/sessions/revoke'
        check(editor.post(url,headers=H,json={'confirm':True}),403)
        check(admin.post(url,json={'confirm':True}),403)
        check(admin.post(url,headers=H,json={'confirm':False}),422)
        check(admin.post(url,headers=H,json={'confirm':'true'}),422)
        check(admin.post(B+'/admin/users/'+other+'/sessions/revoke',headers=H,json={'confirm':True}),403)
        check(admin.post(B+'/admin/users/'+aid+'/sessions/revoke',headers=H,json={'confirm':True}),422)
        check(editor.get(B+'/admin/events'),403);check(TestClient(app).get(B+'/admin/events'),401)
        old_cookie=editor.cookies.get(c.COOKIE);saved_user=check(editor.get(B+'/me'),200)
        with patch.object(c,'admin_event',side_effect=HTTPException(503,'Synthetic audit failure')):
            check(admin.post(url,headers=H,json={'confirm':True}),503)
        assert check(editor.get(B+'/me/sessions'),200)['active_sessions']==2
        assert check(admin.post(url,headers=H,json={'confirm':True}),200)['revoked_sessions']==3
        for client in (editor,editor2):
            check(client.get(B+'/me'),401);check(client.get(B+'/workspaces/'+w),401)
        # Emulate request authenticated before revocation, then entering the sensitive transaction.
        app.dependency_overrides[c.require_user]=lambda:saved_user
        try:
            check(editor.post(B+'/me/password',headers=H,json={'current_password':PW,'new_password':'Synthetic-changed-password!'}),401)
        finally:app.dependency_overrides.clear()
        editor=login('rc19-editor')
        check(admin.put(B+'/admin/users/'+u+'/active',headers=H,json={'active':False}),200)
        check(editor.get(B+'/me'),401)
        # An inactive account can have its membership removed, but cannot receive a grant.
        check(admin.put(B+'/admin/workspaces/'+w+'/members',headers=H,json={'user_id':u,'role':'none'}),200)
        check(admin.put(B+'/admin/workspaces/'+w+'/members',headers=H,json={'user_id':u,'role':'editor'}),404)
        check(admin.put(B+'/admin/users/'+u+'/active',headers=H,json={'active':True}),200)
        editor=login('rc19-editor');check(editor.get(B+'/workspaces/'+w),404)
        assert check(admin.post(B+'/me/sessions/revoke',headers=H,json={'confirm':True}),200)['revoked_sessions']==2
        assert c.COOKIE not in admin.cookies
        check(admin2.get(B+'/me'),401);check(peer.get(B+'/me'),200)
        # Stale admin identity cannot create accounts or assign rights after revocation.
        app.dependency_overrides[c.require_admin]=lambda:{'id':aid,'admin':True}
        try:
            check(admin2.post(B+'/admin/users',headers=H,json={'login':'rc19-stale','name':'Synthetic stale','password':PW}),401)
            check(admin2.put(B+'/admin/workspaces/'+w+'/members',headers=H,json={'user_id':u,'role':'editor'}),401)
            check(admin2.put(B+'/admin/workspaces/'+w+'/members/'+u+'/write-policy',headers=H,json={'restricted':True}),401)
        finally:app.dependency_overrides.clear()
        admin=login('rc19-admin');all_events=[];offset=0
        while True:
            data=check(admin.get(B+'/admin/events',params={'offset':offset,'limit':2}),200);all_events+=data['events'];offset+=len(data['events'])
            if not data['has_more']:break
        assert len(set(e['id'] for e in all_events))==len(all_events)
        assert {e['action'] for e in all_events}>={'create_user','create_workspace','membership','revoke_user_sessions','revoke_own_sessions','activate_user','deactivate_user'}
        assert sum(e['action']=='create_user' for e in all_events)==1
        assert sum(e['action']=='revoke_user_sessions' for e in all_events)==1
        assert old_cookie not in str(all_events) and PW not in str(all_events)
        check(admin.get(B+'/admin/events?limit=101'),422)
        with c.engine().connect() as conn:assert conn.execute(select(func.count()).select_from(c.users).where(c.users.c.login=='rc19-stale')).scalar_one()==0
        # Two simultaneous self-revocations: the second sees that its cookie is already invalid.
        x,y=login('rc19-editor'),login('rc19-editor')
        with ThreadPoolExecutor(max_workers=2) as pool:
            codes=list(pool.map(lambda client:client.post(B+'/me/sessions/revoke',headers=H,json={'confirm':True}).status_code,(x,y)))
        assert sorted(codes)==[200,401],codes
        c._engine.dispose();c._engine=None
    print('PASS RC19 '+('PostgreSQL' if pg else 'SQLite')+': concurrent revocation, session counts, audit pagination, atomic rollback, revocation, stale sensitive requests, inactive ACL and protected administrators.')

if __name__=='__main__':main()
