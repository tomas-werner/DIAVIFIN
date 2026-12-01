"""Reference transitions and controlled draft carryover, synthetic API recipe."""
import copy,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_statement_builder_rc15 import fixture
from tests.test_records import row
from tests.test_business_integration_rc7 import H,grant
from backend import collaboration as c,accounting_reference as ar
from backend.framework_readiness import report,mapping_report
from fastapi import HTTPException


def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm=fixture(td);a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];base=url+'/accounting-reference';ledger=url+'/accounting-ledger'
    def rev():return a.get(url).json()['revision']
    def opts(client=a):
        r=client.get(base);r.raise_for_status();return r.json()
    def post(path,body,who=a,status=200):
        r=who.post(path,headers=H,json=body);assert r.status_code==status,(path,r.status_code,r.text);return r.json()
    def update(fn):
        r=a.get(url).json();fn(r['state']['rows']);a.put(url,headers=H,json={'revision':r['revision'],'state':r['state']}).raise_for_status()
    def fyrows(rows):
        for r in rows['accounting.account']:r['values']['account_class']=r['values']['code'][0]
        rows['core.fiscal_year'].append(row('fy27',{'label':'2027','start_date':'2027-01-01','end_date':'2027-12-31'},'co',''))
        rows['core.period'].append(row('p27',{'fiscal_year_id':'fy27','period_type':'year','label':'2027','start_date':'2027-01-01','end_date':'2027-12-31'},'co','fy27'))
    update(fyrows)
    post(ledger+'/references',{'revision':rev(),'kind':'starter'})
    accounts={r['code']:r['id'] for r in opts()['accounts']};journals={x['code']:x['id'] for x in a.get(ledger).json()['journals']}
    def year(y):return next(x for x in opts()['framework_readiness']['years'] if x['year_id']==y)
    def profile(standard='CGNC',year='fy',start='2026-01-01',end='2026-12-31',**kw):
        return post(base+'/profiles',dict(revision=rev(),year_id=year,standard=standard,valid_from=start,valid_until=end,source_reference='Document fictif pour recette',confirm_documented=True,**kw))['id']
    def entry():return dict(revision=rev(),year_id='fy27',period_id='p27',journal_id=journals['OD'],accounting_date='2027-02-01',piece_reference='TEST',entry_number='TEST27',label='Operation fictive',lines=[dict(account_id=accounts['5141'],label='Banque',debit='25',credit='0'),dict(account_id=accounts['7111'],label='Produit',debit='0',credit='25')])
    assert year('fy27')['control']=='IMPLICIT_DEFAULT'
    sector=profile('PCEC');assert year('fy')['control']=='DOCUMENTARY_ONLY' and year('fy27')['control']=='UNCOVERED'
    post(ledger+'/entries',entry(),e,422)
    def request(pid,target='fy27'):return dict(revision=rev(),source_profile_id=pid,target_year_id=target)
    r0=rev();doc=post(base+'/carryover-preview',request(sector));assert doc['standard']=='PCEC' and doc['mappings']==[] and rev()==r0
    for who,code in [(e,403),(v,403),(o,404)]:post(base+'/carryover-preview',request(sector),who,code)
    post(base+'/carryover-preview',{**request(sector),'revision':rev()-1},status=409)
    post(base+'/carryover-preview',request(sector,'fy'),status=422)
    # An explicit full CGNC-family profile can supersede a prior documentary sector profile.
    maps=[dict(account_id=accounts[k],bucket=b,justification='Fictif') for k,b in [('5141','CASH_A'),('7111','PROD_SALES'),('1111','EQUITY_BASE')]]
    rule=dict(code='FICTIVE',direction='both',category='taxable',rate='0.2',valid_from='2026-01-01',valid_until='2026-12-31',scope='Fixture only',legal_reference='Fictive')
    gen=profile('CGNC',mappings=maps,rules=[rule]);assert year('fy27')['control']=='IMPLICIT_DEFAULT'
    post(base+'/carryover-preview',request(sector),status=409)
    # Change a previously frozen mapping; it cannot be silently reused.
    def rename(rows):next(x for x in rows['accounting.account'] if x['id']==accounts['1111'])['values']['name']='Capital modifie'
    update(rename)
    r0=rev();d=post(base+'/carryover-preview',request(gen));assert rev()==r0 and d['rules']==[] and d['omitted_tax_rules']==1 and not d['confirm_documented'] and d['source_reference']==''
    assert {x['account_id'] for x in d['mappings']}=={accounts['5141'],accounts['7111']},d
    assert d['excluded_mappings']==[{'account_id':accounts['1111'],'code':'1111','control':'REFERENCE_CHANGED'}],d
    assert year('fy')['mapping_counts']['REFERENCE_CHANGED']==1
    partial=profile('CGNC_SIMPLIFIED','fy27','2027-07-01','2027-12-31')
    assert year('fy27')['control']=='UNCOVERED';assert [x['control'] for x in year('fy27')['segments']]==['UNCOVERED','COMMON_ENGINE']
    post(ledger+'/entries',entry(),e,422);post(base+'/carryover-preview',request(gen),status=409)
    full=profile('CGNC','fy27','2027-01-01','2027-12-31')
    assert year('fy27')['control']=='COMMON_ENGINE' and len(year('fy27')['segments'])==1
    newer=profile('PCA','fy27','2027-10-01','2027-12-31')
    assert year('fy27')['control']=='MULTI_VERSION' and [x['control'] for x in year('fy27')['segments']]==['COMMON_ENGINE','DOCUMENTARY_ONLY']
    post(ledger+'/entries',{**entry(),'accounting_date':'2027-10-01'},e,422)
    post(ledger+'/entries',entry(),e)
    # Scope is company-local, not determined by any other company's profile.
    rec=c.record_map(a.get(url).json()['state']);assert ar.effective_profile(rec,'another','fy27','2027-10-01','2027-10-01') is None
    assert o.get(base).status_code==404
    grant(a,adm,ids['editor']);assert e.get(base).status_code==403
    print('PASS RC32.2F: sector transition, explicit supersession, uncovered dates, overlapping versions, stale revisions, carryover draft without tax rules, drift, scoped permissions and journal gates.')
if __name__=='__main__':main()
