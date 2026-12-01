"""Synthetic end-to-end multi-workspace cockpit, budget, calendar, export and access."""
import csv,io,json,sys,tempfile,zipfile,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_group_review_rc293 import fixture as group_fixture
from tests.test_business_integration_rc7 import B,H,grant
from tests.test_records import row
from backend.direction_cockpit import SCHEMA
from backend.statement_builder import digest
BASE=B+'/direction-cockpit'

def fixture(td):
    db,ids,cl,(w1,w2),(u1,u2),req=group_fixture(td);a,e=cl['admin'],cl['editor'];ledger=u1+'/accounting-ledger'
    # Controlled approved expense (separate from imported RC15 balance).
    q=dict(revision=a.get(u1).json()['revision'],year_id='fy',period_id='period',journal_id='journal',accounting_date='2026-03-01',entry_number='CK-001',piece_reference='CK-001',label='Charge cockpit fictive',lines=[dict(account_id='personnel',label='Charge',debit='125',credit='0'),dict(account_id='cash',label='Banque',debit='0',credit='125')])
    r=e.post(ledger+'/entries',headers=H,json=q);r.raise_for_status();eid=r.json()['id']
    for who,action in [(e,'submit'),(a,'review'),(a,'approve')]:
        who.post(ledger+'/entries/'+eid+'/action',headers=H,json={'revision':a.get(u1).json()['revision'],'action':action}).raise_for_status()
    raw=a.get(u1).json();rows=raw['state']['rows']
    def rr(i,v):return row(i,v,'co','fy')
    def budget(i,account,amount):return rr(i,dict(scenario_id='budget26',period_id='period',account_id=account,plan_type='budget',amount=amount,currency_code='MAD',fx_rate_to_base='1'))
    added={
      'planning.scenario':[rr('budget26',dict(code='B26',label='=Budget fictif',revision=1,scenario_type='base',start_date='2026-01-01',end_date='2026-12-31')),rr('draft26',dict(code='D26',label='Brouillon',revision=1,scenario_type='base',start_date='2026-01-01',end_date='2026-12-31'))],
      'planning.budget_line':[budget('bcharge','personnel','100'),budget('bsale','sales','-1000')],
      'tax.obligation':[rr('ob-is',dict(tax_code='IS',regime='Regime fictif',frequency='annual',valid_from='2026-01-01',responsible_user_id=ids['editor']))],
      'tax.tax_payment':[rr('p-is',dict(obligation_id='ob-is',period_id='period',installment_no=1,due_date='2027-03-31',expected_amount='100',paid_amount='40',paid_on='2027-03-20',payment_reference='Fictif'))],
    }
    for f,items in added.items():rows.setdefault(f,[]).extend(items)
    a.put(u1,headers=H,json={'revision':raw['revision'],'state':raw['state']}).raise_for_status()
    for who,stage in [(e,'submitted'),(a,'reviewed'),(a,'approved')]:
        raw=who.get(u1).json();changes=[]
        for f,items in added.items():
            for x in items:
                if x['id']=='draft26':continue
                r=next(r for r in raw['state']['rows'][f] if r['id']==x['id']);r['status']=stage;changes.append(dict(form_code=f,record=r,expected_revision=raw['row_revisions'][r['id']]))
        who.patch(u1+'/records',headers=H,json={'base_revision':raw['revision'],'changes':changes}).raise_for_status()
    sels=[{**{k:s[k] for k in ('workspace_id','receipt_id')},'revision':a.get(u).json()['revision'],'scenario_id':'budget26' if u==u1 else None} for s,u in zip(req['members'],(u1,u2))]
    return db,ids,cl,(w1,w2),(u1,u2),dict(as_of='2027-04-01',horizon_days=30,selections=sels)

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,(w1,w2),(u1,u2),q=fixture(td);a,v,o=[cl[k] for k in ('admin','viewer','outside')]
    def post(body=q,status=200,client=v,path='/report'):
        r=client.post(BASE+path,headers=H,json=body);assert r.status_code==status,(r.status_code,r.text[:1200],status);return r
    assert {x['id'] for x in v.get(BASE+'/workspaces').json()}=={w1,w2};assert o.get(BASE+'/workspaces').json()==[]
    assert [x['id'] for x in v.get(u1+'/direction-cockpit').json()['scenarios']]==['budget26']
    before=[a.get(u).json()['revision'] for u in (u1,u2)];d=post().json();assert [a.get(u).json()['revision'] for u in (u1,u2)]==before
    assert d['digest']==digest({k:x for k,x in d.items() if k!='digest'}) and not d['production_authorized'];assert d['summary']['workspaces']==2 and d['summary']['budget_selected']==1
    tables=d['tables'];assert len(tables['Indicateurs'])==22 and {r['value_4dp'] for r in tables['Indicateurs'] if r['code']=='CA'}=={'1000.0000','1100.0000'}
    s=next(r for r in tables['Sources'] if r['workspace_id']==w1);assert s['budget_state']=='documentary_partial' and s['budget_comparable']==1 and s['budget_only']==1 and s['actual_only']==0
    assert s['budget_approved_entries']==1 and s['budget_actual_lines']==1 and s['budget_exclusions']['legacy_entries']>=1
    b={r['budget_id']:r for r in tables['Budget']};assert b['bcharge']['actual']=='125.0000' and b['bcharge']['delta']=='25.0000' and b['bsale']['actual'] is None
    assert {r['basis'] for r in tables['Budget']}=={'approved_budget_vs_controlled_journal'}
    assert len(tables['Echeances'])==1 and tables['Echeances'][0]['remaining_as_of']=='60.0000' and tables['Echeances'][0]['status']=='overdue'
    alerts={(r['domain'],r['code']) for r in tables['Alertes']};assert {('budget','UNFAVORABLE_VARIANCE'),('budget','MISSING_SIDE'),('budget','NOT_SELECTED'),('fiscal','DUE_OVERDUE'),('fiscal','EMPTY_OBLIGATIONS'),('finance','KPI_UNAVAILABLE')}<=alerts
    assert post({**q,'selections':q['selections'][::-1]}).json()['digest']==d['digest']
    ex={**q,'expected_digest':d['digest']};r=post(ex,path='/export')
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        m=json.loads(z.read('manifest.json'));assert set(z.namelist())=={x+'.csv' for x in SCHEMA}|{'manifest.json'} and m['digest']==d['digest']
        for name,fields in SCHEMA.items():
            rd=csv.DictReader(io.StringIO(z.read(name+'.csv').decode('utf-8-sig')),delimiter=';');assert rd.fieldnames==['dataset_digest',*fields];rows=list(rd);assert len(rows)==len(tables[name]) and all(x['dataset_digest']==d['digest'] for x in rows)
            if name=='Sources':assert any(x['workspace_label'].startswith("'=") for x in rows)
            if name=='Budget':assert next(x for x in rows if x['budget_id']=='bsale')['actual']==''
    post(q,404,o);post({**q,'selections':[q['selections'][0]]*2},422);post({**q,'as_of':'2027-02-30'},422);post({**q,'horizon_days':366},422);post({**ex,'expected_digest':'0'*64},409,path='/export');assert v.post(BASE+'/report',json=q).status_code==403
    for k,val,expected in [('scenario_id','draft26',422),('revision',q['selections'][0]['revision']-1,409),('receipt_id','absent',404)]:
        bad=copy.deepcopy(q);bad['selections'][0][k]=val;post(bad,expected)
    raw=a.get(u1).json();raw['state']['rows']['accounting.journal'][0]['values']['name']='Journal modifie';a.put(u1,headers=H,json={'revision':raw['revision'],'state':raw['state']}).raise_for_status();post(ex,409,path='/export')
    a.put(B+'/admin/workspaces/'+w2+'/members/'+ids['viewer']+'/read-policy',headers=H,json={'mode':'filtered','approved_only':True,'forms':{'accounting.statement_line':['amount']}}).raise_for_status();assert v.get(u2+'/direction-cockpit').status_code==403;post(q,403)
    print('PASS RC32.4F: two dossiers, 22 KPIs, approved budget + actual controlled journal, 25 variance, missing side, overdue 60, coverage, five relational CSVs, stable digest, stale and access gates, no financial write.')
if __name__=='__main__':main()
