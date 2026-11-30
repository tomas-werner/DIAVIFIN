"""Synthetic RC8 API and restoration recipe."""
import sys,tempfile,sqlite3,os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone,timedelta
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from tests.test_business_integration_rc7 import setup,grant,H
from backend.restore_copy import restore_copy
from backend.backup import backup
from backend.team_work import FAMILY

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm,_=setup(td);a,e,f,v,o=[clients[n] for n in ('admin','editor','other','viewer','outside')];base=url+'/team';day=datetime.now(timezone.utc).date();yesterday=(day-timedelta(days=1)).isoformat()
    payload={'title':'Rapprocher les extraits','mission':'Clôture mensuelle','description':'Contrôle fictif','assignee':ids['editor'],'due_on':yesterday,'priority':'high'}
    assert o.get(base).status_code==404 and e.post(base,headers=H,json=payload).status_code==403 and v.post(base,headers=H,json=payload).status_code==403
    for override in [{'assignee':ids['outside']},{'assignee':ids['viewer']},{'due_on':'2026-02-30'},{'status':'approved'}]:assert a.post(base,headers=H,json=dict(payload,**override)).status_code==422
    assert a.post(base,json=payload).status_code==403
    r=a.post(base,headers=H,json=payload);r.raise_for_status();tid=r.json()['id'];task=base+'/'+tid
    def act(client,rev,action,**kwargs):return client.post(task+'/actions',headers=H,json=dict(revision=rev,action=action,**kwargs))
    board=e.get(base+'?view=mine').json();assert board['total']==1 and board['late']==1 and board['items'][0]['assignee']==ids['editor'];assert v.get(base).json()['items'][0]['actions']==[]
    assert f.get(base+'?view=mine').json()['total']==0 and act(f,1,'start').status_code==403 and act(v,1,'comment',note='refuse').status_code==403
    act(e,1,'start').raise_for_status();assert act(e,1,'submit').status_code==409
    assert act(e,2,'log',minutes=15,work_date=(day+timedelta(days=1)).isoformat(),note='future').status_code==422
    act(e,2,'log',minutes=45,work_date=day.isoformat(),note='Vérifications fictives').raise_for_status()
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(lambda t:act(e,3,'comment',note=t).status_code,['Note A','Note B']))
    assert sorted(results)==[200,409],results
    assert act(e,4,'approve').status_code==403
    act(e,4,'submit',note='Travail terminé').raise_for_status();assert a.get(base+'?view=review').json()['total']==1
    assert act(a,5,'return').status_code==422;act(a,5,'return',note='Compléter les preuves').raise_for_status();act(e,6,'start').raise_for_status();act(e,7,'submit').raise_for_status();act(a,8,'approve').raise_for_status()
    assert act(a,9,'comment',note='immutable').status_code==403 and e.get(base).json()['counts']['approved']==1
    hist=e.get(task+'/history').json();assert len(hist)==9 and hist[0]['action']=='approve' and sum(h['minutes'] for h in hist)==45 and hist[0]['actor_name']=='Synthetic admin'
    # Self-approval forbidden for a reviewer assigned to own task.
    self_task=a.post(base,headers=H,json=dict(payload,assignee=ids['admin'])).json()['id'];sp=base+'/'+self_task+'/actions'
    for rev,action in [(1,'start'),(2,'submit')]:a.post(sp,headers=H,json={'revision':rev,'action':action}).raise_for_status()
    assert a.post(sp,headers=H,json={'revision':3,'action':'approve'}).status_code==403
    # Reassignment preserves authorship of time entries; permissions and filtered access.
    t2=a.post(base,headers=H,json=payload).json()['id'];task=base+'/'+t2
    act(e,1,'start').raise_for_status();act(e,2,'log',minutes=20,work_date=day.isoformat(),note='Préparation').raise_for_status();act(a,3,'reassign',assignee=ids['other'],note='Redistribution').raise_for_status()
    assert act(e,4,'start').status_code==403
    team={x['name']:x for x in a.get(base).json()['team']};assert team['Synthetic editor']['minutes']==65 and team['Synthetic other']['minutes']==0
    a.put(adm+'/members/'+ids['other']+'/write-policy',headers=H,json={'restricted':True,'families':{}}).raise_for_status();assert act(f,4,'start').status_code==403
    grant(a,adm,ids['other']);assert f.get(base).status_code==403 and f.get(task+'/history').status_code==403 and act(f,4,'start').status_code==403
    act(a,4,'cancel',note='Responsable retiré').raise_for_status();assert a.get(base).json()['counts']['cancelled']==1
    if not os.environ.get('DIAVIFIN_TEST_DATABASE_URL'):
        assert restore_copy(db,Path(td)/'copy.sqlite3')['team_tasks_verified']==3
        bad=Path(td)/'bad.sqlite3';backup(db,bad)
        with sqlite3.connect(bad) as conn:conn.execute('UPDATE pilot_team_tasks SET minutes=999');conn.commit()
        try:restore_copy(bad,Path(td)/'reject.sqlite3');raise AssertionError('Tampered task accepted')
        except ValueError:pass
        assert not (Path(td)/'reject.sqlite3').exists()
    print('PASS RC8: real account assignment, roles, filtered access, permissions, deadlines, log attribution, concurrency, independent approval, return/reassign/cancel, restore tampering.')
if __name__=='__main__':main()
