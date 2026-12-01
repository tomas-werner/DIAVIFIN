"""RC17 calendar, source freshness and dependency register; synthetic only."""
import copy,sys,tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_cycle_rc16 import fixture
from tests.test_business_integration_rc7 import H,grant
from tests.test_records import row
from backend import collaboration as c
from backend.financial_automation import calendar

def group(d,dr='sale',cur='MAD'):return next(x for x in d['summary'] if (x['direction'],x['currency'])==(dr,cur))
def main():
  with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,transition=fixture(td);a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];base=url+'/financial-automation';cut='2026-03-20'
    def latest():return a.get(url).json()
    def read(client=v,**params):
        r=client.get(base+'/calendar',params={'as_of':cut,**params});r.raise_for_status();return r.json()
    def dep(client=v,**params):
        r=client.get(base+'/dependencies',params=params);r.raise_for_status();return r.json()
    def post(client,path,body):
        r=client.post(url+path,headers=H,json=body);assert r.status_code==200,(r.status_code,r.text);return r.json()
    initial=read();g=group(initial);assert g['open']=='1700.0000' and g['overdue']=='1100.0000' and g['within']=='600.0000' and g['weeks'][1]=='600.0000';assert g['unallocated_payments']=='900.0000' and g['unallocated_credits']=='100.0000' and g['pending_payments']==1
    assert group(initial,'purchase')['overdue']=='700.0000' and initial['start']=='2026-03-21' and initial['end']=='2026-06-19' and len(initial['weeks'])==13
    assert initial['detail_total']==4 and len(read(limit=1,offset=1)['detail'])==1
    assert read(previous_digest=initial['source_digest'])['source_changed'] is False
    assert latest()['revision']==initial['revision'] # no persisted calculations
    assert o.get(base+'/calendar',params={'as_of':cut}).status_code==404 and o.get(base+'/dependencies').status_code==404
    for bad in ['2026-02-30','9999-12-01']:assert v.get(base+'/calendar',params={'as_of':bad}).status_code==422
    assert v.get(base+'/calendar',params={'as_of':cut,'limit':101}).status_code==422
    # Unrelated data edit does not alter source hash. Dates and approved data do.
    cur=latest();state=cur['state'];state['rows']['core.establishment']=[row('site',{'code':'SITE','name':'Fictif'},'co','')];e.put(url,headers=H,json={'revision':cur['revision'],'state':state}).raise_for_status()
    assert read(previous_digest=initial['source_digest'])['source_changed'] is False
    first=post(e,'/business-cycle/allocations',dict(revision=latest()['revision'],kind='payment',invoice_id='inv-a',source_id='pay-a',due_id='due1',year_id='fy',allocated_on='2026-02-20',amount='400'))
    draft=read(previous_digest=initial['source_digest']);assert draft['source_changed'] and group(draft)['open']=='1700.0000' and group(draft)['draft_reserved']=='400.0000'
    for client,status in [(e,'submitted'),(a,'reviewed'),(a,'approved')]:transition(client,status,{first['id']})
    actual=read(previous_digest=draft['source_digest']);g=group(actual);assert actual['source_changed'] and g['open']=='1300.0000' and g['overdue']=='700.0000' and g['within']=='600.0000' and g['unallocated_payments']=='500.0000';assert read(as_of='2026-02-19')['summary'][1]['open'] is not None
    # Boundary dates, unknown due, different currencies, excluded rows (pure fixture).
    state=latest()['state'];bad=copy.deepcopy(state);inv=bad['rows']['operations.invoice'];inv[1]['values']['due_date']=cut;g=group(calendar(c.record_map(bad),date.fromisoformat(cut)));assert g['today']=='500.0000' and g['overdue']=='200.0000'
    inv[1]['values']['due_date']='2026-06-19';g=group(calendar(c.record_map(bad),date.fromisoformat(cut)));assert g['weeks'][12]=='500.0000'
    inv[1]['values']['due_date']='2026-06-20';g=group(calendar(c.record_map(bad),date.fromisoformat(cut)));assert g['beyond']=='500.0000'
    inv[1]['values']['due_date']=None;g=group(calendar(c.record_map(bad),date.fromisoformat(cut)));assert g['undated']=='500.0000'
    inv[1]['values']['currency_code']='EUR';assert group(calendar(c.record_map(bad),date.fromisoformat(cut)),'sale','EUR')['open']=='500.0000'
    bad['rows']['operations.invoice_line'][1]['values']['tax_rate']='';r=calendar(c.record_map(bad),date.fromisoformat(cut));g=group(r,'sale','EUR');assert g['open'] is None and all(x is None for x in g['weeks']) and g['excluded']==1 and r['issue_counts']['INVOICE_LINE']
    # All open exposure is conserved by partition, not summed across currencies.
    for g in actual['summary']:
        assert Decimal(g['open'])==sum(Decimal(g[k]) for k in ('overdue','today','within','undated','beyond'))
    # A generated balance and a frozen financial report are both checked.
    assignments=[dict(account_id=aid,bucket=key) for aid,key in [('cash','CASH_A'),('sales','PROD_SALES')]]
    m=post(a,'/statement-builder/mapping',dict(revision=latest()['revision'],snapshot_id='bal',assignments=assignments))
    p=dict(revision=latest()['revision'],snapshot_id='bal',mapping_version=m['mapping_version'],confirm_complete=True,confirm_preclosing=True)
    preview=post(v,'/statement-builder/preview',p);assert preview['eligible'],preview['issues']
    generated=post(e,'/statement-builder/commit',{**p,'preview_id':preview['preview_id']})
    rid=post(e,'/financial-reports',dict(revision=latest()['revision'],selections=[{'snapshot_id':generated['snapshot_id'],'mapping':{}}],currency='MAD',config={'metrics':['SALES'],'custom':[]},title='Rapport fictif RC17',notes='Analyse provisoire',anchor_year='fy'))['report_id']
    current=dep();assert current['total']==2 and {r['id']:r['state'] for r in current['rows']}=={generated['batch_id']:'current',rid:'current'};assert len(dep(limit=1,offset=1)['rows'])==1
    cur=latest();state=cur['state'];frozen=copy.deepcopy(state['rows']['reporting.report_snapshot']);state['rows']['accounting.mapping_rule'][0]['values']['valid_until']='2026-06-30';a.put(url,headers=H,json={'revision':cur['revision'],'state':state}).raise_for_status()
    stale=dep();assert {r['id']:r['state'] for r in stale['rows']}=={generated['batch_id']:'stale',rid:'stale'};assert latest()['state']['rows']['reporting.report_snapshot']==frozen
    # Report receipt alteration is distinct from a genuinely old client capture.
    from sqlalchemy import update
    from backend.financial_server import proofs
    with c.engine().begin() as conn:conn.execute(update(proofs).where(proofs.c.report_id==rid).values(payload_sha256='0'*64))
    assert next(x for x in dep()['rows'] if x['id']==rid)['state']=='invalid'
    grant(a,adm,ids['editor']);assert e.get(base+'/calendar',params={'as_of':cut}).status_code==403 and e.get(base+'/dependencies').status_code==403
    print('PASS RC17: exact 13-week partition, due date boundaries, draft vs approved, no FX, missing vs zero, pagination, source change, generated statement + report dependency propagation, tampered proof, read isolation and no recalculation writes.')
if __name__=='__main__':main()
