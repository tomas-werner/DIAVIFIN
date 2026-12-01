"""Synthetic declaration control, including real FastAPI authorization and stale exports."""
import tempfile,sys,csv,io,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_vat_timing_rc319 import prepare
from tests.test_business_cycle_rc16 import H,grant


def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,ac,j,p,timing,post,rev,allocs=prepare(td)
    a,e,v,o=[cl[k] for k in ('admin','editor','viewer','outside')]
    base=url+'/accounting-reference';path=base+'/vat-declaration-review';export=base+'/vat-declaration-export'
    initial=rev();t=timing();source=post(base+'/vat-timing',t,v)
    dec={'reference':'=DECLARATION-FICTIVE','sales_vat':'150','purchase_vat':'25','prior_credit':'30','credit_as_of':'2026-01-31','credit_reference':'Credit N-1 fictif','net_adjustments':'-5','adjustment_reference':'Correction fictive','payable':'90','closing_credit':'0'}
    q={'timing':t,'timing_digest':source['sha256'],'declaration':dec}
    def run(change=None,status=200,client=v,**kw):
        return post(path,{**q,'declaration':{**dec,**(change or {})},**kw},client,status)
    r=run();assert r['revision']==initial==rev()
    assert r['declared_arithmetic']=={'calculated_net':'90.0000','reported_net':'90.0000','difference':'0.0000','control':'MATCH'}
    assert [x['control'] for x in r['comparison']]==['MATCH_PARTIAL','MATCH_PARTIAL','MATCH']
    assert r['timing_issue_count']>0 and r['timing_event_count']==3 and not r['workpaper_complete'] and not r['tax_return_eligible'] and not r['legal_applicability_verified']
    assert sum(x['scope']=='timing' for x in r['issues'])==len(source['issues'])
    assert run()['sha256']==r['sha256']
    mismatch=run({'sales_vat':'155','payable':'90'});assert mismatch['comparison'][0]['difference']=='5.0000' and mismatch['declared_arithmetic']['difference']=='-5.0000'
    assert {'CANDIDATE_GAP','BALANCE_GAP'}<={x['code'] for x in mismatch['issues']}
    credit=run({'prior_credit':'150','payable':'0','closing_credit':'30'});assert credit['declared_arithmetic']['calculated_net']=='-30.0000' and credit['declared_arithmetic']['control']=='MATCH'
    conflict=run({'payable':'100','closing_credit':'10'});assert conflict['declared_arithmetic']['control']=='INCONSISTENT' and any(x['code']=='CONFLICTING_BALANCES' for x in conflict['issues'])
    missing=run({'purchase_vat':None,'payable':None});assert missing['comparison'][1]['control']=='DECLARED_MISSING' and missing['declared_arithmetic']['calculated_net'] is None and missing['declared_arithmetic']['control']=='INCOMPLETE'
    zero=run({'prior_credit':'0','net_adjustments':'0','payable':'125','adjustment_reference':None});assert zero['declared_arithmetic']['control']=='MATCH'
    for invalid in [{'prior_credit':'0','credit_reference':None},{'credit_as_of':'2026-01-30'},{'prior_credit':None},{'net_adjustments':'-1','adjustment_reference':None},{'sales_vat':'-1'},{'sales_vat':'1e3'},{'sales_vat':'999999999999'},{'sales_vat':'0.00001'},{'reference':'   '}]:run(invalid,422)
    run(status=409,timing_digest='0'*64);run(status=409,timing={**t,'revision':initial-1});run(status=404,client=o)
    empty_t=timing(evidence=[]);empty_src=post(base+'/vat-timing',empty_t,v)
    empty=run({'sales_vat':'0','purchase_vat':'0'},timing=empty_t,timing_digest=empty_src['sha256']);assert empty['comparison'][0]['candidate'] is None and empty['comparison'][0]['difference'] is None and empty['comparison'][0]['control']=='CANDIDATE_MISSING'
    for ds in ('comparison','issues'):
        x=v.post(export,headers=H,json={**q,'expected_digest':r['sha256'],'dataset':ds});x.raise_for_status();rows=list(csv.DictReader(io.StringIO(x.text.lstrip('\ufeff')),delimiter=';'));assert len(rows)==len(r[ds]);assert rows[0]['document_reference']=="'=DECLARATION-FICTIVE" and rows[0]['sha256']==r['sha256']
    post(export,{**q,'expected_digest':'0'*64},v,409);post(export,{**q,'declaration':{**dec,'reference':'Modifiee'},'expected_digest':r['sha256']},v,409)
    assert rev()==initial
    grant(a,adm,ids['editor']);run(status=403,client=e)
    print('PASS RC32.3B: partial reconciliation, missing vs zero, documented carry credit, signed adjustments, debt/credit exclusivity, read-only, stale source and export, ACL, safe CSV.')
if __name__=='__main__':main()
