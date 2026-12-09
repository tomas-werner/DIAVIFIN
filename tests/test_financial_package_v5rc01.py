"""Synthetic annual package: exact engine replay and explicit no-publication gates."""
from copy import deepcopy
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend import normalized_financial_package as p
from test_normalized_etic_v5alpha import make_fixture
from test_normalized_funding_v5alpha import fixture


def main():
    scope,annual=fixture();eq,raw=make_fixture();request={'funding':{'current':scope},'etic':eq};sources={'current':raw}
    bundle=p.build(request,sources);assert bundle['revision']==1 and bundle['previous_package_sha256'] is None
    assert bundle['published'] is False and bundle['production_authorized'] is False
    assert bundle['reports']['statements']['source_sha256']==bundle['reports']['etic']['source_sha256']==bundle['reports']['caf']['source_sha256']
    assert bundle['reports']['caf']['net_result']==bundle['reports']['statements']['cpc']['net_result']
    assert p.verify(bundle,request,sources)['replayed']
    assert p.build(request,sources)==bundle
    second=p.build(request,sources,bundle);assert second['revision']==2 and second['previous_package_sha256']==bundle['package_sha256']
    assert p.verify(second,request,sources,bundle)['replayed']
    codes={b['code'] for b in bundle['blockers']};assert {'ETIC_PARTIAL','FUNDING_COMPARATIVE_MISSING','ETIC_NOTE_MISSING','APPROVAL_REQUIRED'}<=codes
    # Replay refuses a forged digest, inconsistent sources and cross-company revisions.
    count=0
    def reject(f):
        nonlocal count
        try:f()
        except (ValueError,TypeError,KeyError,ArithmeticError):count+=1;return
        raise AssertionError('Invalid package accepted')
    bad=deepcopy(bundle);bad['reports']['caf']['caf']='999.00';reject(lambda:p.verify(bad,request,sources))
    bad['package_sha256']=p.seal(bad);reject(lambda:p.verify(bad,request,sources))
    bad=deepcopy(bundle);bad['published']=True;bad['package_sha256']=p.seal(bad);reject(lambda:p.build(request,sources,bad))
    bad=deepcopy(bundle);bad['company_id']=2;bad['package_sha256']=p.seal(bad);reject(lambda:p.build(request,sources,bad))
    bad=deepcopy(request);bad['etic']['company_id']=2;reject(lambda:p.build(bad,sources))
    bad=deepcopy(sources);bad['current']['annual']['fiscal_year_id']=2024;reject(lambda:p.build(request,bad))
    reject(lambda:p.verify(second,request,sources))
    reject(lambda:p.build(request,{**sources,'previous':annual}))
    # Compare consecutive years with documented flow lines from the current source.
    prior,prior_raw=fixture(2024)
    cap=next(z for z in raw['annual']['result']['plan']['source']['ledger']['ledger'] if z['account_code'].startswith('111') and z['credit']!='0.00')
    asset=next(z for z in raw['annual']['result']['plan']['source']['ledger']['ledger'] if z['account_code'].startswith('23') and z['debit']!='0.00')
    req=deepcopy(request);req['funding'].update(previous=prior,funding={'comparability_evidence':'Synthetic comparative','completeness_evidence':'Synthetic review','flows':[{'line_id':cap['line_id'],'category':'capital_contribution','evidence_ref':'Synthetic capital'},{'line_id':asset['line_id'],'category':'fixed_acquisition','evidence_ref':'Synthetic asset'}]})
    src={**sources,'previous':prior_raw};result=p.build(req,src)
    assert result['reports']['funding']['unexplained_difference']!='0.00'
    assert 'FUNDING_RESIDUAL' in {x['code'] for x in result['blockers']}
    assert p.verify(result,req,src)['replayed'] and not result['published']
    print(f'PASS annual draft: same-source reports, exact replay, revision lineage, comparative residual and {count} invalid packages rejected; no database or publication')

if __name__=='__main__':main()
