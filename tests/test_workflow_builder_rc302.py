"""Synthetic RC30.2: configured routing on common write path, no native Sage writes."""
import os,sys,tempfile,copy,sqlite3
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_cycle_rc16 import fixture
from tests.test_business_integration_rc7 import H,B,PW
from tests.test_records import row
from fastapi.testclient import TestClient
from backend.server import app
from backend import collaboration as c
from backend.restore_copy import restore_copy
from backend.write_access import catalog
from sqlalchemy import select

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm,_=fixture(td)
    a,e,r,v,o=[clients[n] for n in ('admin','editor','other','viewer','outside')]
    senior_id=c.create_account('rc302-senior','Synthetic senior',PW);senior=TestClient(app);senior.post(B+'/login',headers=H,json={'login':'rc302-senior','password':PW}).raise_for_status()
    for uid in (ids['other'],senior_id):a.put(adm+'/members',headers=H,json={'user_id':uid,'role':'reviewer'}).raise_for_status()
    policy=adm+'/workflow-policy';ledger=url+'/accounting-ledger'
    rule={'reviewers':[ids['other']], 'approvers':[ids['admin'],ids['other']], 'distinct':True,'threshold_mad':'1000','senior_approvers':[senior_id]}
    rules={'accounting.journal_entry':rule,'treasury.payment':rule,'operations.invoice':{**rule,'threshold_mad':None,'senior_approvers':[]}}
    def setp(expected,ruleset,status=200):
        x=a.put(policy,headers=H,json={'expected_version':expected,'rules':ruleset,'reason':'Recette fictive documentee'});assert x.status_code==status,(x.status_code,x.text);return x.json()
    assert o.get(url+'/workflow-policy').status_code==404 and e.get(policy).status_code==403
    assert a.get(policy).json()['policy']['version']==0
    invalid=copy.deepcopy(rules);invalid['accounting.journal_entry']['reviewers']=[ids['viewer']];setp(0,invalid,422)
    invalid=copy.deepcopy(rules);invalid['operations.invoice']['threshold_mad']='1000';invalid['operations.invoice']['senior_approvers']=[senior_id];setp(0,invalid,422)
    invalid=copy.deepcopy(rules);invalid['accounting.journal_entry']['senior_approvers']=[ids['other']];setp(0,invalid,422)
    assert setp(0,rules)['version']==1;setp(0,rules,409)
    p=r.get(url+'/workflow-policy').json();assert p['rules']['accounting.journal_entry']['can_review'] and not p['rules']['accounting.journal_entry']['can_approve_senior']
    def rev():return a.get(url).json()['revision']
    a.post(ledger+'/references',headers=H,json={'revision':rev(),'kind':'starter'}).raise_for_status()
    d=a.get(ledger).json();ac={x['code']:x['id'] for x in d['accounts']};j={x['code']:x['id'] for x in d['journals']}
    def make(n,amt,client=e):
        body=dict(revision=rev(),year_id='fy',period_id='period',journal_id=j['VT'],accounting_date='2026-03-01',piece_reference='P'+n,entry_number=n,label='Fictive',lines=[dict(account_id=ac['3421'],label='Fictive',debit=amt,credit='0'),dict(account_id=ac['7111'],label='Fictive',debit='0',credit=amt)])
        x=client.post(ledger+'/entries',headers=H,json=body);x.raise_for_status();return x.json()['id']
    def act(t,eid,action,status=200):
        x=t.post(ledger+'/entries/'+eid+'/action',headers=H,json={'revision':rev(),'action':action});assert x.status_code==status,(action,x.status_code,x.text)
    eid=make('RC302-1','1000');act(e,eid,'submit');setp(1,{},409);act(a,eid,'review',403);act(r,eid,'review');act(a,eid,'approve',403);act(r,eid,'approve',403)
    # Revocation of the previous reviewer prevents approval; return and re-review needed.
    a.put(adm+'/members/'+ids['other']+'/write-policy',headers=H,json={'restricted':True,'families':{},'special':[]}).raise_for_status();act(senior,eid,'approve',409)
    a.put(adm+'/members/'+ids['other']+'/write-policy',headers=H,json={'restricted':False}).raise_for_status();act(senior,eid,'approve')
    eid=make('RC302-2','999.99');act(e,eid,'submit');act(r,eid,'review');act(r,eid,'approve',403);act(senior,eid,'approve',403);act(a,eid,'approve')
    # A prior preparer cannot launder authorship via another submitter.
    eid=make('RC302-3','500',r);act(e,eid,'submit');act(r,eid,'review',403);act(a,eid,'return')
    # Generic snapshot and record batch paths must use the exact same policy.
    cur=e.get(url).json();st=cur['state'];p=copy.deepcopy(st['rows']['treasury.payment'][0]);p.update(id='wf-payment',status='draft');p['values'].update(payment_reference='WF-PAY',amount='1500');st['rows']['treasury.payment'].append(p)
    e.put(url,headers=H,json={'revision':cur['revision'],'state':st}).raise_for_status()
    def stage(t,form,rid,s,status=200,full=False):
        cur=t.get(url).json();p=next(x for x in cur['state']['rows'][form] if x['id']==rid);p['status']=s
        if full:x=t.put(url,headers=H,json={'revision':cur['revision'],'state':cur['state']})
        else:x=t.patch(url+'/records',headers=H,json={'base_revision':cur['revision'],'changes':[{'form_code':form,'record':p,'expected_revision':cur['row_revisions'][rid]}]})
        assert x.status_code==status,(form,s,x.status_code,x.text)
    stage(e,'treasury.payment','wf-payment','submitted');stage(a,'treasury.payment','wf-payment','reviewed',403,True);stage(r,'treasury.payment','wf-payment','reviewed');stage(a,'treasury.payment','wf-payment','approved',403);stage(senior,'treasury.payment','wf-payment','approved')
    cur=e.get(url).json();st=cur['state'];iv=copy.deepcopy(st['rows']['operations.invoice'][0]);iv.update(id='wf-invoice',status='draft');iv['values']['invoice_number']='WF-INV';st['rows']['operations.invoice'].append(iv)
    # New line, no cloned status. Header routing is not a full invoice certification.
    li=copy.deepcopy(st['rows']['operations.invoice_line'][0]);li.update(id='wf-line',status='draft');li['values']['invoice_id']='wf-invoice';st['rows']['operations.invoice_line'].append(li)
    e.put(url,headers=H,json={'revision':cur['revision'],'state':st}).raise_for_status()
    stage(e,'operations.invoice','wf-invoice','submitted');stage(a,'operations.invoice','wf-invoice','reviewed',403);stage(r,'operations.invoice','wf-invoice','reviewed');stage(a,'operations.invoice','wf-invoice','approved')
    assert setp(1,{})['version']==2
    assert len(a.get(policy).json()['history'])==2
    if not os.getenv('DIAVIFIN_TEST_DATABASE_URL'):
        candidate=Path(td)/'copy.sqlite3';assert restore_copy(db,candidate)['workflow_versions_verified']==2
        with sqlite3.connect(candidate) as raw:raw.execute('DELETE FROM pilot_workflow_policies WHERE version=2');raw.commit()
        try:restore_copy(candidate,Path(td)/'bad.sqlite3');raise AssertionError('Missing policy version accepted')
        except ValueError:pass
        with c.engine().begin() as conn:conn.execute(c.workflow_policies.delete().where(c.workflow_policies.c.workspace_id==wid,c.workflow_policies.c.version==2))
        assert a.get(policy).status_code==503
    print('PASS RC30.2: versioned routing, threshold inclusive, three independent actors, revocation, snapshot/record/ledger guard, history and restore.')
if __name__=='__main__':main()
