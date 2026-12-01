"""Calendar on saved synthetic records; dates are invented, not legal deadlines."""
import copy,csv,io,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_integration_rc7 import setup,H,grant
from tests.test_records import row
from backend import accounting_reference as ar,collaboration as c,tax_calendar as tc


def setup_calendar(td):
    db,ids,cl,wid,url,adm,_=setup(td);a,e=cl['admin'],cl['editor']
    raw=a.get(url).json();s=raw['state']
    def rr(rid,v,year='fy'):return row(rid,v,'co',year)
    def ob(rid,code,freq,**kw):return rr(rid,dict(tax_code=code,regime='Regime de recette',frequency=freq,valid_from='2025-01-01',responsible_user_id=ids['editor'],**kw))
    def ret(rid,ob,p,due,**kw):return rr(rid,dict(obligation_id=ob,period_id=p,filing_due_date=due,**kw))
    def pay(rid,ob,p,due,expected,**kw):return rr(rid,dict(obligation_id=ob,period_id=p,due_date=due,expected_amount=expected,**kw))
    added={
      'core.period':[rr('jan',dict(fiscal_year_id='fy',period_type='month',label='Janvier',start_date='2026-01-01',end_date='2026-01-31')),rr('feb',dict(fiscal_year_id='fy',period_type='month',label='Fevrier',start_date='2026-02-01',end_date='2026-02-28')),rr('mar',dict(fiscal_year_id='fy',period_type='month',label='Mars',start_date='2026-03-01',end_date='2026-03-31'))],
      tc.OB:[ob('ob-vat','TVA','monthly'),ob('ob-is','IS','annual'),ob('ob-ras','RAS','monthly'),ob('ob-ir','IR','annual'),ob('ob-expired','OTHER','annual',valid_until='2025-12-31')],
      tc.RET:[ret('vat-jan','ob-vat','jan','2026-02-20',status='filed',filed_on='2026-02-21',reference='=DEPOT-FICTIF',payment_due_date='2026-02-20'),ret('vat-feb','ob-vat','feb','2026-03-20',status='pending',payment_due_date='2026-03-20'),ret('is-year','ob-is','period','2027-03-31',status='pending'),ret('ras-jan','ob-ras','jan','2026-02-22',status='filed',filed_on='2026-02-20',reference='RAS fictive'),ret('ras-feb','ob-ras','feb','2026-03-21',status='filed',filed_on='2026-03-19',reference='RAS future')],
      tc.PAY:[pay('vat-p1','ob-vat','jan','2026-02-20','100',return_id='vat-jan',paid_amount='40',paid_on='2026-02-19',payment_reference='Paiement partiel fictif'),pay('is-p1','ob-is','period','2026-02-25','0',installment_no=1),pay('is-p2','ob-is','period','2026-02-25','50',installment_no=2,paid_amount='0'),pay('is-p3','ob-is','period','2026-04-01','100',installment_no=3,paid_amount='100',paid_on='2026-04-01',payment_reference='Paiement futur fictif'),pay('is-p4','ob-is','period','2026-02-24','70',installment_no=4,paid_amount='70',paid_on='2026-02-25',payment_reference='Paiement tardif fictif'),pay('ras-draft','ob-ras','jan','2026-02-22','20',return_id='ras-jan',paid_amount='20',paid_on='2026-02-20',payment_reference='Brouillon fictif')]
    }
    for form,rows in added.items():s['rows'].setdefault(form,[]).extend(rows)
    res=e.put(url,headers=H,json={'revision':raw['revision'],'state':s});assert res.is_success,res.text
    for client,status in ((e,'submitted'),(a,'reviewed'),(a,'approved')):
        raw=client.get(url).json();changes=[]
        for form,items in added.items():
            for x in items:
                if x['id']=='ras-draft':continue
                r=next(r for r in raw['state']['rows'][form] if r['id']==x['id']);r['status']=status
                changes.append(dict(form_code=form,record=r,expected_revision=raw['row_revisions'][r['id']]))
        client.patch(url+'/records',headers=H,json={'base_revision':raw['revision'],'changes':changes}).raise_for_status()
    def rev():return a.get(url).json()['revision']
    return db,ids,cl,wid,url,adm,rev


def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,rev=setup_calendar(td);a,v,e,o=[cl[k] for k in ('admin','viewer','editor','outside')];base=url+'/tax-calendar';q=dict(revision=rev(),year_id='fy',as_of='2026-02-25',horizon_days=30)
    def call(payload=q,expected=200,client=v,suffix=''):
        r=client.post(base+suffix,headers=H,json=payload);assert r.status_code==expected,(expected,r.status_code,r.text);return r
    r=call().json();assert r['digest']==ar.digest({k:x for k,x in r.items() if k!='digest'}) and rev()==q['revision'];assert not any(r[k] for k in ('legal_deadlines_verified','coverage_verified','published','tax_return_eligible'))
    def task(res,id,kind='payment'):return next(x for x in res['tasks'] if x['task_id']==id+':'+kind)
    assert len(r['tasks'])==12 and len(r['obligations'])==4,r
    assert task(r,'vat-jan','filing')['status']=='completed_late';assert task(r,'vat-p1')['status']=='overdue' and task(r,'vat-p1')['partial_payment'] and task(r,'vat-p1')['remaining_as_of']=='60.0000'
    assert task(r,'vat-feb','payment_to_document')['status']=='needs_review';assert task(r,'vat-feb','filing')['status']=='upcoming';assert task(r,'is-year','filing')['due_date']=='2027-03-31' and task(r,'is-year','filing')['status']=='later'
    assert task(r,'is-p1')['status']=='no_amount_due' and task(r,'is-p1')['paid_as_of'] is None
    assert task(r,'is-p2')['status']=='due_today' and task(r,'is-p2')['remaining_as_of']=='50.0000'
    assert task(r,'is-p3')['status']=='later' and task(r,'is-p3')['event_after_cutoff'] and task(r,'is-p3')['paid_as_of'] is None and task(r,'is-p3')['remaining_as_of'] is None
    assert task(r,'is-p4')['status']=='completed_late' and task(r,'is-p4')['remaining_as_of']=='0.0000'
    assert task(r,'ras-draft')['status']=='needs_review' and task(r,'ras-draft')['paid_as_of'] is None
    assert task(r,'ras-feb','filing')['status']=='upcoming' and task(r,'ras-feb','filing')['event_after_cutoff']
    assert r['unplanned_obligations']==1 and next(x for x in r['obligations'] if x['id']=='ob-vat')['periods_without_schedule']==['mar']
    assert {x['code'] for x in r['issues']}>={'NO_SCHEDULE','PERIOD_WITHOUT_SCHEDULE','UNAPPROVED','PAYMENT_SCHEDULE_MISSING'}
    later=call({**q,'as_of':'2026-04-01'}).json();assert task(later,'is-p3')['status']=='completed' and task(later,'ras-feb','filing')['status']=='completed'
    csvres=call({**q,'expected_digest':r['digest'],'dataset':'tasks'},suffix='/export');csvrows=list(csv.DictReader(io.StringIO(csvres.text.lstrip('\ufeff')),delimiter=';'));assert len(csvrows)==12 and next(x for x in csvrows if x['task_id']=='vat-jan:filing')['reference']=="'=DEPOT-FICTIF"
    assert call({**q,'expected_digest':r['digest'],'dataset':'json'},suffix='/export').json()==r
    assert 'PERIOD_WITHOUT_SCHEDULE' in call({**q,'expected_digest':r['digest'],'dataset':'issues'},suffix='/export').text
    assert 'mar' in call({**q,'expected_digest':r['digest'],'dataset':'obligations'},suffix='/export').text
    call({**q,'expected_digest':'0'*64},409,suffix='/export');call({**q,'revision':q['revision']-1},409);call({**q,'as_of':'2026-02-30'},422);call({**q,'horizon_days':366},422);call({**q,'year_id':'missing'},422);call(q,404,o)
    # Deliberate corruptions on copies; no change to source records.
    source=c.record_map(a.get(url).json()['state']);req=tc.Request(**q)
    scenarios=[('orphan', 'OBLIGATION_INVALID'),('out_of_scope','OBLIGATION_SCOPE'),('duplicate_return','DUPLICATE_RETURN'),('duplicate_payment','DUPLICATE_PAYMENT'),('duplicate_reference','PAYMENT_REFERENCE_INVALID'),('overpay','OVERPAYMENT'),('wrong_link','RETURN_LINK_INVALID'),('missing_filing_ref','FILING_EVIDENCE_INVALID'),('invalid_period','PERIOD_INVALID'),('foreign_document','DOCUMENT_INVALID')]
    for scenario,code in scenarios:
        rec=copy.deepcopy(source)
        if scenario=='orphan':rec['vat-p1'][1]['values']['obligation_id']='absent'
        if scenario=='out_of_scope':rec['ob-vat'][1]['values']['valid_until']='2026-01-15'
        if scenario in ('duplicate_return','duplicate_payment','duplicate_reference'):
            k,z=copy.deepcopy(rec['vat-jan' if scenario=='duplicate_return' else 'vat-p1']);z['id']='copy';rec['copy']=(k,z)
            if scenario=='duplicate_reference':z['values']['installment_no']=12
        if scenario=='overpay':rec['vat-p1'][1]['values']['paid_amount']='101'
        if scenario=='wrong_link':rec['vat-p1'][1]['values']['return_id']='vat-feb'
        if scenario=='missing_filing_ref':rec['vat-jan'][1]['values']['reference']=''
        if scenario=='invalid_period':rec['vat-jan'][1]['values']['period_id']='unknown'
        if scenario=='foreign_document':rec['vat-jan'][1]['values']['source_document_id']='absent'
        out=tc.report(rec,'co',req);assert code in {x['code'] for x in out['issues']},(scenario,out['issues'])
    # Quarterly coverage and an unreported paid amount: no legal schedule inferred.
    rec=copy.deepcopy(source)
    for pid,start,end in [('q1','2026-01-01','2026-03-31'),('q2','2026-04-01','2026-06-30')]:
        k,z=copy.deepcopy(rec['jan']);z['id']=pid;z['values'].update(period_type='quarter',start_date=start,end_date=end);rec[pid]=(k,z)
    k,z=copy.deepcopy(rec['ob-ras']);z['id']='ob-quarter';z['values'].update(frequency='quarterly',tax_code='TVA-Q');rec['ob-quarter']=(k,z)
    k,z=copy.deepcopy(rec['vat-feb']);z['id']='quarter-return';z['values'].update(period_id='q1',obligation_id='ob-quarter',filing_due_date='2026-04-20',payment_due_date=None);rec['quarter-return']=(k,z)
    rec['is-p2'][1]['values']['paid_amount']=None
    out=tc.report(rec,'co',req);quarter=next(x for x in out['obligations'] if x['id']=='ob-quarter');assert quarter['matching_period_count']==2 and quarter['periods_without_schedule']==['q2']
    assert task(out,'quarter-return','filing')['status']=='later' and task(out,'is-p2')['remaining_as_of'] is None
    # A foreign-company row and a deleted record are never included.
    rec=copy.deepcopy(source);k,z=copy.deepcopy(rec['vat-jan']);z.update(id='foreign',company='other');rec['foreign']=(k,z);rec['vat-jan'][1]['deleted']='2026-02-25';out=tc.report(rec,'co',req);assert not any(x['record_id'] in ('foreign','vat-jan') for x in out['tasks'])
    s=a.get(url).json();s['state']['rows']['accounting.journal'][0]['values']['name']='Modifie';a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();call({**q,'expected_digest':r['digest']},409,suffix='/export');grant(a,adm,ids['editor']);call({**q,'revision':rev()},403,e)
    print('PASS RC32.3E: filed/late, partial, future, missing vs zero, header payment, period coverage, next-year dates, 10 corruptions, scope, ACL, CSV/JSON, stale exports, read-only.')
if __name__=='__main__':main()
