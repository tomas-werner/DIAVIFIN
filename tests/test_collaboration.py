"""Isolated synthetic SQLite integration tests; no MPI data, no default accounts."""
import os, tempfile, sys, copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from backend import collaboration as c
from backend.server import app
from sqlalchemy import select

def main():
    with tempfile.TemporaryDirectory() as temp:
        os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(temp)/'test.sqlite3')
        admin=c.create_account('admin-test','Admin de recette','Synthetic-only-1!',True)
        editor=c.create_account('editor-test','Analyste de recette','Synthetic-only-2!')
        viewer=c.create_account('viewer-test','Lecteur de recette','Synthetic-only-3!')
        outsider=c.create_account('other-test','Autre utilisateur','Synthetic-only-4!')
        H={'X-DIAVIFIN-Request':'workspace'}; base='/api/collab'
        def client(login,pwd):
            t=TestClient(app);r=t.post(base+'/login',headers=H,json={'login':login,'password':pwd});assert r.status_code==200,r.text;assert 'httponly' in r.headers['set-cookie'].lower();return t
        a=client('admin-test','Synthetic-only-1!'); e=client('editor-test','Synthetic-only-2!');v=client('viewer-test','Synthetic-only-3!');o=client('other-test','Synthetic-only-4!')
        anon=TestClient(app);assert anon.get(base+'/workspaces').status_code==401
        assert a.post(base+'/admin/workspaces',json={'label':'Sans CSRF'}).status_code==403
        r=a.post(base+'/admin/workspaces',headers=H,json={'label':'Dossier fictif A'});assert r.status_code==200,r.text;wid=r.json()['id'];url=base+'/workspaces/'+wid
        for uid,role in [(editor,'editor'),(viewer,'viewer')]:
            r=a.put(base+'/admin/workspaces/'+wid+'/members',headers=H,json={'user_id':uid,'role':role});assert r.status_code==200,r.text
        assert o.get(url).status_code==404 and o.get(url+'/history').status_code==404 and o.get(url+'/history/0').status_code==404
        assert e.get(base+'/admin').status_code==403
        assert not o.get(base+'/workspaces').json()
        assert v.put(url,headers=H,json={'revision':0,'state':c.empty_state()}).status_code==403
        row=lambda rid,values,company='',year='':dict(id=rid,company=company,year=year,values=values,status='draft',version=1,created='2026-01-01',updated='2026-01-01')
        s=c.empty_state();s['rows']={'core.company':[row('comp-a',{'code':'A','legal_name':'Société fictive A'})],'core.fiscal_year':[row('year-a',{'label':'2026'},'comp-a')],'workflow.task':[row('task-a',{'label':'Tâche fictive'},'comp-a','year-a')]}
        def save(t,state,rev,expected=200):
            r=t.put(url,headers=H,json={'revision':rev,'state':state});assert r.status_code==expected,(expected,r.status_code,r.text);return r
        assert save(e,s,0).json()['revision']==1
        assert v.get(url).json()['state']['rows']['workflow.task'][0]['values']['label']=='Tâche fictive'
        save(a,s,0,409)
        wrong=copy.deepcopy(s);wrong['rows']['workflow.task'][0]['company']='comp-b';save(e,wrong,1,422)
        wrong=copy.deepcopy(s);wrong['rows']['core.company'].append(row('comp-b',{'code':'B'}));save(e,wrong,1,422)
        wrong=copy.deepcopy(s);wrong['rows']['workflow.task']=[];save(e,wrong,1,422)
        submitted=copy.deepcopy(s);submitted['rows']['workflow.task'][0]['status']='submitted';submitted['rows']['workflow.task'][0]['version']=2
        save(e,submitted,1)
        reviewed=copy.deepcopy(submitted);reviewed['rows']['workflow.task'][0]['status']='reviewed';reviewed['rows']['workflow.task'][0]['version']=3
        save(e,reviewed,2,403)
        wrong=copy.deepcopy(reviewed);wrong['rows']['workflow.task'][0]['values']['label']='Modification pendant contrôle';save(a,wrong,2,422)
        save(a,reviewed,2)
        approved=copy.deepcopy(reviewed);approved['rows']['workflow.task'][0]['status']='approved';approved['rows']['workflow.task'][0]['version']=4
        save(a,approved,3)
        wrong=copy.deepcopy(approved);wrong['rows']['workflow.task'][0]['values']['label']='Tentative';save(a,wrong,4,422)
        hist=v.get(url+'/history').json();assert [r['revision'] for r in hist]==[4,3,2,1,0];assert hist[3]['actor']=='Analyste de recette';assert v.get(url+'/history/1').json()['state']['rows']['workflow.task'][0]['status']=='draft'
        # Same author cannot approve own work even with reviewer role.
        self_review=copy.deepcopy(approved);self_review['rows']['workflow.task'].append(row('task-b',{'label':'Autre tâche'},'comp-a','year-a'));save(a,self_review,4)
        self_review['rows']['workflow.task'][-1]['status']='submitted';save(a,self_review,5)
        self_review['rows']['workflow.task'][-1]['status']='reviewed';save(a,self_review,6,403)
        # Revocation takes effect on next request, existing session cannot read or write.
        a.put(base+'/admin/workspaces/'+wid+'/members',headers=H,json={'user_id':editor,'role':'none'}).raise_for_status();assert e.get(url).status_code==404
        a.post(base+'/logout',headers=H).raise_for_status();assert a.get(url).status_code==401
        # Persisted history after new engine instance (server restart simulation).
        c._engine.dispose();c._engine=None
        assert v.get(url).json()['revision']==6
        print('PASS: authentication, CSRF header, membership, reader rights, stale revisions, company boundaries, no hard deletion, approval separation, history, revocation, persistent restart')
        # Password change revokes all sessions; disabled accounts cannot authenticate.
        r=v.post(base+'/me/password',headers=H,json={'current_password':'Synthetic-only-3!','new_password':'Synthetic-new-3!'});assert r.status_code==200,r.text;assert v.get(url).status_code==401
        v=client('viewer-test','Synthetic-new-3!');a=client('admin-test','Synthetic-only-1!')
        assert a.put(base+'/admin/users/'+viewer+'/active',headers=H,json={'active':False}).status_code==200;assert v.get(url).status_code==401
        # Verify an independent backup contains the saved workspace.
        from backend.backup import backup
        import sqlite3
        saved=backup(Path(temp)/'test.sqlite3',Path(temp)/'copy.sqlite3')
        with sqlite3.connect(saved) as restored:assert restored.execute('select revision from pilot_workspaces where id=?',(wid,)).fetchone()[0]==6
        print('PASS: password rotation, account deactivation, independent SQLite backup')
        # Passwords/tokens are stored hashed, not plaintext.
        with c.engine().connect() as conn:
            assert all('Synthetic-only' not in r[0] for r in conn.execute(select(c.users.c.password)))
        c._engine.dispose();c._engine=None
if __name__=='__main__':main()
