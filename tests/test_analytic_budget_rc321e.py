"""Synthetic end-to-end budget controls on actual journal and scenario APIs."""
import copy,csv,io,json,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi import HTTPException
from backend import analytic_budget as b
from tests.test_unified_projection_rc312 import setup
from tests.test_records import H,row


def fixture(a,e,url):
    ledger=url+'/accounting-ledger';refs=a.get(ledger).json();ac={r['code']:r['id'] for r in refs['accounts']};j={r['code']:r['id'] for r in refs['journals']}
    def rev():return a.get(url).json()['revision']
    def act(eid):
        for who,action in [(e,'submit'),(a,'review'),(a,'approve')]:who.post(ledger+'/entries/'+eid+'/action',headers=H,json={'revision':rev(),'action':action}).raise_for_status()
    def charge(i,amount,axes,dt='2026-03-01',approve=True,code='6111'):
        q=dict(revision=rev(),year_id='fy',period_id='period',journal_id=j['OD'],accounting_date=dt,entry_number=i,piece_reference=i,label='Charge fictive',lines=[dict(account_id=ac[code],label='Charge',debit=amount,credit='0',**axes),dict(account_id=ac['5141'],label='Banque',debit='0',credit=amount)])
        r=e.post(ledger+'/entries',headers=H,json=q);r.raise_for_status();eid=r.json()['id']
        if approve:act(eid)
        return eid
    axes=dict(project_id='project',cost_center_id='child');first=charge('ANA-B1','125.50',{**axes,'establishment_id':'branch'});charge('ANA-B2','74.50',axes)
    charge('ANA-B3','30',dict(cost_center_id='parent'),code='6131');charge('ANA-B4','10',{},approve=False)
    raw=a.get(url).json();rows=raw['state']['rows'];rows['core.period'].append(row('march',dict(fiscal_year_id='fy',label='Mars',period_type='month',start_date='2026-03-01',end_date='2026-03-31'),'co','fy'))
    rows['planning.scenario']=[row('budget26',dict(code='B26',label='Budget fictif',revision=1,scenario_type='base',start_date='2026-01-01',end_date='2026-12-31'),'co','fy')]
    def budget(rid,account,amount,period='period',typ='budget',**axes):return row(rid,dict(scenario_id='budget26',period_id=period,account_id=ac[account],plan_type=typ,amount=amount,currency_code='MAD',fx_rate_to_base='1',**axes),'co','fy')
    rows['planning.budget_line']=[budget('ba','6111','150',**axes),budget('bs','7111','-900'),budget('bz','6131','0',cost_center_id='parent'),budget('missing','6171','500'),budget('balance','5141','50'),budget('marchbudget','6111','180',period='march',**axes),budget('forecast','6111','250',typ='forecast',**axes)]
    a.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).raise_for_status()
    return dict(revision=rev(),scenario_id='budget26',period_id='period',budget_scope='working'),first,j['OD'],act


def main():
 with tempfile.TemporaryDirectory() as td:
    a,e,o,wid,url,_=setup(td,analytic=True);q,first,journal,act=fixture(a,e,url);base=url+'/analytic-budget'
    def post(body,status=200,client=a,suffix='/report'):
        r=client.post(base+suffix,headers=H,json=body);assert r.status_code==status,(r.status_code,r.text[:1500]);return r
    assert o.get(base).status_code==404 and a.get(base).json()['scenarios'][0]['id']=='budget26'
    post(q,404,o);post({**q,'budget_scope':'approved'},422);post({**q,'period_id':'missing'},422)
    d=post(q).json();r={x['budget_id']:x for x in d['rows']};assert r['ba']['actual']=='200.0000' and r['ba']['delta']=='50.0000' and r['ba']['assessment']=='unfavorable' and r['ba']['actual_line_count']==2
    assert r['bs']['actual']=='-1000.0000' and r['bs']['delta']=='-100.0000' and r['bs']['assessment']=='favorable'
    assert r['bz']['actual']=='30.0000' and r['bz']['delta_pct'] is None and r['missing']['actual'] is None and r['missing']['state']=='budget_only'
    assert d['excluded']['budget_outside_classes']==1 and d['excluded']['unapproved_entries']==2 and d['counts']=={'comparable':3,'budget_only':1,'actual_only':0}
    m=post({**q,'period_id':'march'}).json();assert m['actual_line_count']==3 and m['counts']=={'comparable':1,'budget_only':0,'actual_only':1};assert next(x for x in m['rows'] if x['budget_id']=='marchbudget')['delta']=='20.0000'
    f=post({**q,'plan_type':'forecast'}).json();assert next(x for x in f['rows'] if x['budget_id']=='forecast')['delta']=='-50.0000'
    x=post({**q,'digest':d['digest']},suffix='/export');rows=list(csv.DictReader(io.StringIO(x.text.lstrip('\ufeff')),delimiter=';'));assert len(rows)==4 and all(x['digest']==d['digest'] and x['workspace_id']==wid and x['actual_completeness_confirmed']=='false' for x in rows);assert next(x for x in rows if x['budget_id']=='bs')['actual']=='-1000.0000';assert len(json.loads(next(x for x in rows if x['budget_id']=='ba')['actual_line_ids']))==2
    post({**q,'digest':'0'*64},409,suffix='/export');assert a.get(url).json()['revision']==q['revision']
    state=a.get(url).json()['state']
    for field,val in [('cost_center_id','project'),('project_id','missing'),('currency_code','EUR'),('amount','NaN')]:
        bad=copy.deepcopy(state);bad['rows']['planning.budget_line'][0]['values'][field]=val
        try:b.report(bad,'co',b.Request(**q));assert False,field
        except HTTPException as ex:assert ex.status_code==422,(field,ex.detail)
    bad=copy.deepcopy(state);dupe=copy.deepcopy(bad['rows']['planning.budget_line'][0]);dupe['id']='duplicate';bad['rows']['planning.budget_line'].append(dupe)
    try:b.report(bad,'co',b.Request(**q));assert False
    except HTTPException as ex:assert ex.status_code==422
    # Budget and scenario workflow, with one budget remaining draft.
    for who,stage in [(e,'submitted'),(a,'reviewed'),(a,'approved')]:
        raw=who.get(url).json();changes=[]
        for form in ('planning.budget_line','planning.scenario'):
            for r in raw['state']['rows'][form]:
                if r['id']=='missing':continue
                r['status']=stage;changes.append({'form_code':form,'record':r,'expected_revision':raw['row_revisions'][r['id']]})
        r=who.patch(url+'/records',headers=H,json={'base_revision':raw['revision'],'changes':changes});assert r.status_code==200,r.text
    post(q,409);post({**q,'digest':d['digest']},409,suffix='/export')
    q.update(revision=a.get(url).json()['revision'],budget_scope='approved');d=post(q).json();assert d['counts']['budget_only']==0 and d['excluded']['budget_status']==1
    r=e.post(url+'/accounting-ledger/entries/'+first+'/reverse',headers=H,json=dict(revision=q['revision'],year_id='fy',period_id='period',journal_id=journal,accounting_date='2026-03-03',entry_number='ANA-BR',piece_reference='ANA-BR',label='Contrepassation'));r.raise_for_status();act(r.json()['id']);q['revision']=a.get(url).json()['revision'];r=next(x for x in post(q).json()['rows'] if x['budget_id']=='ba');assert r['actual']=='74.5000' and r['delta']=='-75.5000' and r['actual_line_count']==3
    print('PASS RC32.1E actual ledger, exact axes, period dates, budget/forecast, approved/work scope, zero/null, signed variance, exclusions, invalid data, stale revisions, exports, outsider, reversal')
if __name__=='__main__':main()
