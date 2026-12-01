"""Synthetic fiscal-documentation recipe; no statutory rate assumptions."""
import copy,os,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_statement_builder_rc15 import fixture
from tests.test_records import row
from tests.test_business_integration_rc7 import H,grant
from backend import collaboration as c, accounting_reference as ar
from backend.restore_copy import restore_copy


def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm=fixture(td);a,e,v,o=[cl[k] for k in ('admin','editor','viewer','outside')];base=url+'/accounting-reference'
    def rev():return a.get(url).json()['revision']
    def post(path,body,who=a,status=200):
        r=who.post(base+path,headers=H,json=body);assert r.status_code==status,(path,r.status_code,r.text);return r.json()
    def update(fn):
        r=a.get(url).json();fn(r['state']['rows']);a.put(url,headers=H,json={'revision':r['revision'],'state':r['state']}).raise_for_status()
    def extra_year(rows):
        rows['core.fiscal_year'].append(row('fy27',{'label':'2027','start_date':'2027-01-01','end_date':'2027-12-31'},'co',''))
    update(extra_year)
    def rule(tax='IS',code='FICTIF',mode='rate',rate='0.1234',start='2026-01-01',end='2026-12-31'):
        return dict(tax_type=tax,code=code,mode=mode,rate=rate,valid_from=start,valid_until=end,scope='Situation de recette fictive',basis='Base a documenter, exemple uniquement',legal_reference='Source fictive, non legale')
    vat=dict(code='FICTIF',direction='sale',category='taxable',rate='0.1',valid_from='2026-01-01',valid_until='2026-12-31',scope='Fixture',legal_reference='Fictif')
    def profile(**kw):return dict(revision=rev(),year_id='fy',standard='CGNC',valid_from='2026-01-01',valid_until='2026-12-31',source_reference='Document fictif',confirm_documented=True,**kw)
    def lookup(tax='IS',code='FICTIF',day='2026-02-01',year='fy',direction=None,who=a,status=200,**kw):
        body=dict(revision=rev(),year_id=year,date=day,tax_type=tax,code=code,direction=direction);body.update(kw)
        return post('/fiscal-lookup',body,who,status)
    lookup(status=409)
    for bad in ([rule(),rule()], [rule(mode='documentary')], [rule(rate=None)], [rule(rate='1.01')], [rule(tax='TVA')], [rule(start='2025-12-31')], [rule(end='2027-01-01')], [{**rule(),'basis':' '}], [rule(rate='0.00001')]):
        post('/profiles',profile(fiscal_rules=bad),status=422)
    p=profile(rules=[vat],fiscal_rules=[rule(),rule('RAS',mode='documentary',rate=None),rule('IR',code='ZERO',rate='0'),rule('OTHER',code='SHORT',start='2026-03-01',end='2026-04-30')])
    for who,status in [(e,403),(v,403),(o,404)]:post('/profiles',p,who,status)
    saved=post('/profiles',p);pid=saved['id'];r0=rev()
    x=lookup();assert x['rule']['rate']=='0.1234' and x['profile_id']==pid and x['profile_version']==1 and not x['legal_applicability_verified'] and not x['tax_return_eligible']
    assert x['sha256']==ar.digest({k:v for k,v in x.items() if k!='sha256'}) and x['rule_sha256']==ar.digest(x['rule'])
    assert lookup('RAS',who=v)['rule']['rate'] is None and lookup('IR','ZERO')['rule']['rate']=='0'
    assert lookup('TVA',direction='sale')['rule']['rate']=='0.1'
    lookup('TVA',direction='purchase',status=409);lookup('TVA',status=422);lookup(direction='sale',status=422)
    lookup('OTHER','SHORT','2026-02-28',status=409);assert lookup('OTHER','SHORT','2026-03-01')['rule']['rate']=='0.1234';lookup('OTHER','SHORT','2026-05-01',status=409)
    lookup(day='2026-02-30',status=422);lookup(day='2027-01-01',status=422);lookup(year='fy27',day='2027-01-01',status=409);lookup(revision=r0-1,status=409);lookup(who=o,status=404);assert rev()==r0
    carry=post('/carryover-preview',dict(revision=rev(),source_profile_id=pid,target_year_id='fy27'));assert carry['omitted_tax_rules']==5 and carry['fiscal_rules']==[] and carry['rules']==[] and rev()==r0
    # Newest partial version wins on its dates, without fallback to old rules.
    p2=profile(fiscal_rules=[rule(rate='0.4321',start='2026-07-01')]);p2['valid_from']='2026-07-01';s2=post('/profiles',p2)
    assert lookup(day='2026-06-30')['profile_id']==pid and lookup(day='2026-07-01')['rule']['rate']=='0.4321'
    lookup('RAS',day='2026-07-01',status=409);lookup('TVA',day='2026-07-01',direction='sale',status=409)
    raw=a.get(url).json();state=raw['state']
    # Immutable protected receipt cannot be edited through generic write API.
    bad=copy.deepcopy(state);r=next(r for r in bad['rows']['imports.batch'] if r['id']==s2['id']);r['values']['mapping']='{}'
    assert a.put(url,headers=H,json={'revision':raw['revision'],'state':bad}).status_code in (403,422)
    # Historical receipt without the new field: verify raw legacy shape and lookup TVA.
    rec=c.record_map(copy.deepcopy(state));legacy=rec[pid][1];m=ar.receipt(legacy);m['profile'].pop('fiscal_rules');m['sha256']=ar.digest({k:v for k,v in m.items() if k!='sha256'});legacy['values']['mapping']=c.dumps(m);ar.verify_profiles(rec)
    from backend.fiscal_reference import resolve
    assert resolve(rec,'co','fy','2026-02-01','TVA','FICTIF','sale')['profile_id']==pid
    # Reject overlapping exercise dates even if a caller names one explicitly.
    from fastapi import HTTPException
    rec['overlap']=('core.fiscal_year',row('overlap',{'label':'Overlap','start_date':'2026-01-01','end_date':'2026-12-31'},'co',''))
    try:resolve(rec,'co','fy','2026-02-01','TVA','FICTIF','sale');raise AssertionError('overlap accepted')
    except HTTPException as ex:assert ex.status_code==409
    # Backup restore validates stored new receipts with no changes to old fields.
    if not os.environ.get('DIAVIFIN_TEST_DATABASE_URL'):restore_copy(db,Path(td)/'fiscal-restore.sqlite3')
    grant(a,adm,ids['editor']);lookup(who=e,status=403)
    print('PASS RC32.3A: explicit tax types and codes, zero versus unknown, dates, direction, supersession without fallback, legacy receipt, no carryover, roles, stale revision, immutable receipt, restore and read-only.')
if __name__=='__main__':main()
