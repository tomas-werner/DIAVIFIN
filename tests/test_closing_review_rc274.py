"""Synthetic API recipe: cutoff, independent balance, proof and stale dependencies."""
import sys,tempfile,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_integration_rc7 import setup,H,grant
from backend import collaboration as c, closing_review as cr, statement_builder as sb
from backend.restore_copy import restore_copy

def setup_closing(td):
    db,ids,clients,wid,url,adm,_=setup(td);a,e,v,o=[clients[n] for n in ('admin','editor','viewer','outside')];base=url+'/closing-review';ledger=url+'/accounting-ledger'
    def state():return a.get(url).json()
    def rev():return state()['revision']
    def post(t,p,b,status=200):
        r=t.post(p,headers=H,json=b);assert r.status_code==status,(p,r.status_code,r.text);return r.json()
    def update(fn):
        raw=state();fn(raw['state']);r=a.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']});r.raise_for_status()
    # Retire the uncontrolled synthetic fixture entries before entering controlled data.
    def cleanup(s):
        for k in ('accounting.journal_entry','accounting.journal_line'):
            for r in s['rows'][k]:r['deleted']=True
    update(cleanup)
    post(a,ledger+'/references',dict(revision=rev(),kind='starter'))
    d=a.get(ledger).json();acs={x['code']:x['id'] for x in d['accounts']};js={x['code']:x['id'] for x in d['journals']}
    def add(num,date,amount='1000'):
        body=dict(revision=rev(),year_id='fy',period_id='period',journal_id=js['VT'],accounting_date=date,piece_reference=num,entry_number=num,label='Vente fictive',lines=[dict(account_id=acs['5141'],label='Banque',debit=amount,credit='0'),dict(account_id=acs['7111'],label='Vente',debit='0',credit=amount)])
        return post(e,ledger+'/entries',body)['id']
    def approve(eid):
        for t,act in ((e,'submit'),(a,'review'),(a,'approve')):post(t,ledger+'/entries/'+eid+'/action',dict(revision=rev(),action=act))
    eid=add('VENTE1','2026-03-01');approve(eid)
    # Independent reference fixture: approver differs from author, using generic workflow.
    # Setup authored the balance as admin; return to editor to submit then admin review/approve.
    for t,status in ((e,'submitted'),(a,'reviewed'),(a,'approved')):
        raw=t.get(url).json();s=raw['state'];
        for k in ('accounting.balance_snapshot','accounting.balance_line'):
            for r in s['rows'][k]:r['status']=status
        r=t.put(url,headers=H,json={'revision':raw['revision'],'state':s});assert r.status_code==200,r.text
    return db,ids,clients,wid,url,adm,acs,add,approve,post,update,state,rev

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm,acs,add,approve,post,update,state,rev=setup_closing(td);a,e,v,o=[clients[n] for n in ('admin','editor','viewer','outside')];base=url+'/closing-review'
    def body(**kw):return dict(revision=rev(),year_id='fy',period_id='period',reference_id='bal',external_reference='Balance officielle fictive REF-1',confirm_independent=True,checklist={k:'Justificatif fictif '+k for k in cr.CHECKS},**kw)
    b=body();p=post(a,base+'/preview',b);assert p['eligible'],p;assert p['totals']['movement_debit']=='1000.0000' and p['annual'] and p['pending']==0 and p['legacy']==0
    assert all(x['state']=='match' for x in p['comparison'])
    assert o.get(base).status_code==404
    post(v,base+'/commit',{**b,'preview_id':p['preview_id']},403)
    post(e,base+'/commit',{**b,'preview_id':p['preview_id']},403)
    assert not post(a,base+'/preview',{**b,'checklist':{}})['eligible']
    assert not post(a,base+'/preview',{**b,'reference_id':None})['eligible']
    assert not post(a,base+'/preview',{**b,'confirm_independent':False})['eligible']
    post(a,base+'/commit',{**b,'preview_id':'0'*64},409)
    saved=post(a,base+'/commit',{**b,'preview_id':p['preview_id']});sid=saved['snapshot_id'];assert saved['rows']==2
    raw=state();r=next(x for x in raw['state']['rows']['accounting.balance_line'] if x['values']['snapshot_id']==sid);r['values']['movement_debit']='0'
    assert a.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).status_code==422
    raw=state();m=next(x for x in raw['state']['rows']['imports.batch'] if x['id']==saved['receipt_id']);m['values']['target_code']='other'
    assert a.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).status_code==422
    b=body();p=post(a,base+'/preview',b);assert p['eligible'];post(a,base+'/commit',{**b,'preview_id':p['preview_id']},409)
    post(a,base+'/preview',{**b,'reference_id':sid},422)
    # Real downstream mapping and statement generation, then stale rejection.
    mapped=post(a,url+'/statement-builder/mapping',dict(revision=rev(),snapshot_id=sid,assignments=[{'account_id':acs['5141'],'bucket':'CASH_A'},{'account_id':acs['7111'],'bucket':'MERCH_SALES'}]));
    def statement_body():return dict(revision=rev(),snapshot_id=sid,mapping_version=mapped['mapping_version'],confirm_complete=True,confirm_preclosing=True)
    ps=post(a,url+'/statement-builder/preview',statement_body());assert ps['eligible'] and len(ps['statements'])==43 and ps['summary']['net']=='1000.0000',ps
    st=post(a,url+'/statement-builder/commit',{**statement_body(),'preview_id':ps['preview_id']});assert st['lines']==43
    # New pending entry invalidates receipt even before approval. After approval, reference differs.
    e2=add('VENTE2','2026-06-01','50');b=body();p=post(a,base+'/preview',b);assert not p['eligible'] and p['pending']==1 and p['totals']['movement_debit']=='1000.0000'
    post(a,url+'/statement-builder/preview',statement_body(),409)
    approve(e2);p=post(a,base+'/preview',body());assert not p['eligible'] and any(x['state']=='gap' for x in p['comparison'])
    # New cumulative cutoff excludes later entries and checks reference period.
    from tests.test_records import row
    update(lambda s:s['rows']['core.period'].append(row('p3',{'fiscal_year_id':'fy','period_type':'quarter','label':'T1','start_date':'2026-01-01','end_date':'2026-03-31'},'co','fy')))
    p=post(a,base+'/preview',{**body(),'period_id':'p3','reference_id':None});assert not p['annual'] and p['posted']==1 and p['totals']['movement_debit']=='1000.0000'
    post(a,base+'/preview',{**body(),'period_id':'p3'},422)
    # Prior year with balanced closed balances; missing capital is not set to zero.
    def prior(s):
        rows=s['rows'];rows['core.fiscal_year'].append(row('fy25',{'label':'2025','start_date':'2025-01-01','end_date':'2025-12-31'},'co',''));rows['core.period'].append(row('p25',{'fiscal_year_id':'fy25','period_type':'year','label':'2025','start_date':'2025-01-01','end_date':'2025-12-31'},'co','fy25'));rows['accounting.balance_snapshot'].append(row('prior',{'period_id':'p25','label':'Balance N-1','revision':1},'co','fy25'))
        for aid,de,cr in ((acs['5141'],'100','0'),(acs['1111'],'0','100')):
            rows['accounting.balance_line'].append(row('prior-'+aid,{'snapshot_id':'prior','account_id':aid,'opening_debit':'0','opening_credit':'0','movement_debit':de,'movement_credit':cr,'closing_debit':de,'closing_credit':cr},'co','fy25'))
    update(prior)
    p=post(a,base+'/preview',{**body(),'previous_id':'prior'});ran={x['code']:x for x in p['ran']['rows']};assert ran['5141']['gap']=='-100.0000' and ran['1111']['state']=='missing' and ran['1111']['opening'] is None
    assert not p['ran']['reference_approved']
    post(a,base+'/preview',{**body(),'previous_id':'bal'},422)
    assert restore_copy(db,Path(td)/'closing-copy.sqlite3')['status']=='verified_isolated_candidate' 
    grant(a,adm,ids['editor']);assert e.get(base).status_code==403
    print('PASS RC27.4: cutoff, independent reference, pending and stale control, frozen balance, RC15 43 rubrics, RAN preparation, access and restore.')
if __name__=='__main__':main()
