"""RC31.4: synthetic time-bounded routing, ACL, segregation and historic restore."""
import copy,json,os,sqlite3,sys,tempfile,time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_cycle_rc16 import fixture
from tests.test_business_integration_rc7 import B,H,PW
from fastapi.testclient import TestClient
from backend.server import app
from backend import collaboration as c,workflow_builder as w
from backend.restore_copy import restore_copy

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,_=fixture(td)
    a,e,r,v,o=[cl[n] for n in ('admin','editor','other','viewer','outside')]
    a.put(adm+'/members',headers=H,json={'user_id':ids['other'],'role':'reviewer'}).raise_for_status()
    def person(name):
        uid=c.create_account('rc314-'+name,'Synthetic '+name,PW);t=TestClient(app);t.post(B+'/login',headers=H,json={'login':'rc314-'+name,'password':PW}).raise_for_status();a.put(adm+'/members',headers=H,json={'user_id':uid,'role':'reviewer'}).raise_for_status();return uid,t
    did,delegate=person('delegate');aid,approval=person('approval');sid,senior=person('senior')
    now=int(time.time());clock=[now];fake=SimpleNamespace(time=lambda:clock[0])
    policy=adm+'/workflow-policy';ledger=url+'/accounting-ledger';code='accounting.journal_entry'
    rule=dict(reviewers=[ids['other']],approvers=[ids['admin'],ids['other']],distinct=True,threshold_mad='1000',senior_approvers=[sid])
    def grant(slot,principal,actor,start=now+10,end=now+50):return dict(slot=slot,principal_id=principal,delegate_id=actor,starts_at=start,ends_at=end,reason='Remplacement documente de recette')
    rg=grant('reviewers',ids['other'],did);ag=grant('approvers',ids['other'],aid);sg=grant('senior_approvers',sid,aid)
    def setp(expected,r,status=200):
        x=a.put(policy,headers=H,json={'expected_version':expected,'rules':{code:r},'reason':'Recette delegation temporaire'});assert x.status_code==status,(x.status_code,x.text);return x.json()
    def rev():return a.get(url).json()['revision']
    def make(n,amt='500',client=e):
        body=dict(revision=rev(),year_id='fy',period_id='period',journal_id=j['VT'],accounting_date='2026-03-01',piece_reference='P'+n,entry_number=n,label='Fictive',lines=[dict(account_id=ac['3421'],label='Fictive',debit=amt,credit='0'),dict(account_id=ac['7111'],label='Fictive',debit='0',credit=amt)])
        x=client.post(ledger+'/entries',headers=H,json=body);x.raise_for_status();return x.json()['id']
    def act(t,eid,action,status=200):
        x=t.post(ledger+'/entries/'+eid+'/action',headers=H,json={'revision':rev(),'action':action});assert x.status_code==status,(action,x.status_code,x.text)
    def rights(t):return t.get(url+'/workflow-policy').json()['rules'][code]
    with patch.object(w,'time',fake),patch.object(c,'time',fake):
        assert setp(0,rule)['version']==1 # pre-delegation historical shape
        for g in [dict(rg,delegate_id=ids['viewer']),dict(rg,delegate_id=ids['outside']),dict(rg,delegate_id=ids['other']),dict(rg,principal_id=did),dict(rg,ends_at=now+100*86400),dict(rg,starts_at=now-400),dict(rg,ends_at=now-1,starts_at=now-2)]:setp(1,dict(rule,delegations=[g]),422)
        setp(1,dict(rule,delegations=[rg,dict(rg,starts_at=now+60,ends_at=now+90)]),422)
        rule2=dict(rule,delegations=[rg,ag,sg]);assert setp(1,rule2)['version']==2
        assert not rights(delegate)['can_review'] and rights(delegate)['delegations'][0]['active'] is False
        assert o.get(url+'/workflow-policy').status_code==404 and delegate.get(policy).status_code==403
        a.post(ledger+'/references',headers=H,json={'revision':rev(),'kind':'starter'}).raise_for_status()
        d=a.get(ledger).json();ac={x['code']:x['id'] for x in d['accounts']};j={x['code']:x['id'] for x in d['journals']}
        eid=make('RC314-1');act(e,eid,'submit');act(delegate,eid,'review',403)
        clock[0]=now+10 # inclusive start
        assert rights(delegate)['can_review'] and rights(delegate)['delegations'][0]['active']
        assert rights(approval)['can_approve'] and rights(approval)['can_approve_senior']
        act(delegate,eid,'review');act(approval,eid,'approve',403) # same underlying principal
        act(a,eid,'approve')
        eid=make('RC314-2','1000');act(e,eid,'submit');act(delegate,eid,'review');act(a,eid,'approve',403);act(approval,eid,'approve')
        # A principal who prepared cannot route around separation via a delegate.
        eid=make('RC314-3',client=r);act(e,eid,'submit');act(delegate,eid,'review',403);act(a,eid,'return')
        # Revocation of the delegate or principal is checked at action time.
        eid=make('RC314-4');act(e,eid,'submit');
        a.put(adm+'/members/'+ids['other']+'/write-policy',headers=H,json={'restricted':True,'families':{},'special':[]}).raise_for_status();act(delegate,eid,'review',403)
        a.put(adm+'/members/'+ids['other']+'/write-policy',headers=H,json={'restricted':False}).raise_for_status();act(delegate,eid,'review')
        a.put(adm+'/members/'+did+'/write-policy',headers=H,json={'restricted':True,'families':{},'special':[]}).raise_for_status();act(a,eid,'approve',409)
        a.put(adm+'/members/'+did+'/write-policy',headers=H,json={'restricted':False}).raise_for_status();act(a,eid,'approve')
        # During pending work: additions blocked, pure withdrawal immediately effective.
        eid=make('RC314-5');act(e,eid,'submit');act(delegate,eid,'review');setp(2,dict(rule2,delegations=[rg,ag,sg,grant('reviewers',ids['other'],aid)]),409)
        rule3=dict(rule,delegations=[ag,sg]);assert setp(2,rule3)['version']==3;act(a,eid,'approve',409);setp(3,rule2,409)
        act(a,eid,'return');act(e,eid,'submit');act(r,eid,'review');act(a,eid,'approve')
        # Re-enable for a fresh operation. Expiry is exclusive and blocks old review.
        assert setp(3,rule2)['version']==4
        eid=make('RC314-6');act(e,eid,'submit');act(delegate,eid,'review');clock[0]=now+50;assert not rights(delegate)['can_review'];act(a,eid,'approve',409);act(a,eid,'return');act(e,eid,'submit');act(delegate,eid,'review',403);act(r,eid,'review');act(a,eid,'approve')
        assert len(a.get(policy).json()['history'])==4
    if not os.getenv('DIAVIFIN_TEST_DATABASE_URL'):
        candidate=Path(td)/'copy.sqlite3';assert restore_copy(db,candidate)['workflow_versions_verified']==4
        with sqlite3.connect(candidate) as raw:
            data=json.loads(raw.execute('SELECT rules FROM pilot_workflow_policies WHERE version=2').fetchone()[0]);data[code]['delegations'][0]['ends_at']+=1;raw.execute('UPDATE pilot_workflow_policies SET rules=? WHERE version=2',(c.dumps(data),));raw.commit()
        try:restore_copy(candidate,Path(td)/'bad.sqlite3');raise AssertionError('Altered delegation accepted')
        except ValueError:pass
    print('PASS RC31.4: historic compatibility, bounded delegation, ACL, principal segregation, threshold, future/expiry, pure withdrawal, restore integrity.')
if __name__=='__main__':main()
