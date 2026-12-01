"""Synthetic tests of all four risk inputs; each tax-specific fixture is isolated."""
import csv,io,sys,tempfile,subprocess,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_tax_calendar_rc323e import setup_calendar
from tests.test_vat_timing_rc319 import prepare
from tests.test_income_tax_review_rc323c import setup_tax,payload as is_payload
from tests.test_withholding_review_rc323d import setup_ras,payload as ras_payload
from tests.test_business_integration_rc7 import H,grant
from backend import accounting_reference as ar

def post(client,url,q,status=200):
    r=client.post(url,headers=H,json=q);assert r.status_code==status,(status,r.status_code,r.text[:1000]);return r

def scope(rev):return dict(revision=rev,year_id='fy',as_of='2026-02-25',horizon_days=30)
def env(module,wid,q,digest):return dict(module=module,workspace_id=wid,request=q,expected_digest=digest)
def check_result(r,covered):
    assert r['digest']==ar.digest({k:v for k,v in r.items() if k!='digest'})
    assert len(r['coverage'])==4 and {x['module'] for x in r['coverage'] if x['status']=='recalculated'}==set(covered)
    assert not any(r[k] for k in ['legal_verified','coverage_complete','tax_return_eligible','published'])
    assert all(x['issue_count'] is None for x in r['coverage'] if x['status']=='missing')
    assert len({i['risk_id'] for i in r['issues']})==len(r['issues'])==sum(r['counts'].values())==sum(r['module_counts'].values())
    assert sum(x['code']=='WORKPAPER_MISSING' for x in r['issues'])==4-len(covered)

def calendar_case():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,rev=setup_calendar(td);v,a,o,e=[cl[x] for x in ('viewer','admin','outside','editor')];q=scope(rev());path=url+'/fiscal-risk'
    r=post(v,path,q).json();check_result(r,['CALENDRIER']);assert r['sources']['CALENDRIER']['task_count']==12
    assert any(x['code']=='DEADLINE_OVERDUE' and x['record_id']=='vat-p1' and x['priority']=='high' and x['responsible_id']==ids['editor'] for x in r['issues'])
    assert any(x['code']=='COMPLETED_LATE' and x['record_id']=='vat-jan' for x in r['issues'])
    assert not any(x['code']=='DEADLINE_OVERDUE' and x['record_id']=='vat-jan' for x in r['issues'])
    assert any(x['code']=='PERIOD_WITHOUT_SCHEDULE' for x in r['issues'])
    assert post(v,path,q).json()==r and rev()==q['revision']
    for ds in ['issues','coverage']:
        out=post(v,path+'/export',{**q,'expected_digest':r['digest'],'dataset':ds});rows=list(csv.DictReader(io.StringIO(out.text.lstrip('\ufeff')),delimiter=';'));assert len(rows)==len(r[ds]) and all(x['digest']==r['digest'] for x in rows)
    assert post(v,path+'/export',{**q,'expected_digest':r['digest']}).json()==r
    post(v,path+'/export',{**q,'expected_digest':'0'*64},409);post(v,path+'/export',{**q,'horizon_days':0,'expected_digest':r['digest']},409)
    post(v,path,{**q,'revision':q['revision']-1},409);post(o,path,q,404)
    post(v,path,{**q,'vat':{'issues':[]}},422)
    grant(a,adm,ids['editor']);post(e,path,q,403)
    print('PASS calendar risk: unknown coverage, due/late, assigned IDs, filters source, ACL, revision and export')

def vat_case():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,ac,j,p,timing,pp,rev,allocs=prepare(td);v=cl['viewer'];q=scope(rev());t=timing();src=post(v,url+'/accounting-reference/vat-timing',t).json()
    request={'timing':t,'timing_digest':src['sha256'],'declaration':{'reference':'=FICTIF','sales_vat':'155','purchase_vat':'25','prior_credit':'30','credit_as_of':'2026-01-31','credit_reference':'Piece','net_adjustments':'-5','adjustment_reference':'Piece','payable':'90','closing_credit':'0'}}
    result=post(v,url+'/accounting-reference/vat-declaration-review',request).json();en=env('TVA',wid,request,result['sha256']);path=url+'/fiscal-risk';rq={**q,'vat':en};r=post(v,path,rq).json();check_result(r,['CALENDRIER','TVA']);assert r['sources']['TVA']['issue_count']==len(result['issues']) and r['sources']['TVA']['digest']==result['sha256']
    assert {'CANDIDATE_GAP','BALANCE_GAP'}<={x['code'] for x in r['issues'] if x['module']=='TVA' and x['priority']=='high'}
    for invalid in [{**en,'workspace_id':'other'},{**en,'expected_digest':'0'*64},{**en,'request':{**request,'timing':{**t,'revision':rev()-1}}},{**en,'request':{**request,'declaration':{**request['declaration'],'reference':'changed'}}}]:post(v,path,{**q,'vat':invalid},409)
    assert rev()==q['revision'];print('PASS TVA: recalculation, original issues, digest tampering, wrong workspace, stale parameters')

def is_case():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,receipt=setup_tax(td);v=cl['viewer'];rev=v.get(url).json()['revision'];q=scope(rev);req=is_payload(rev,receipt);d=post(v,url+'/financial-analysis/income-tax',req).json();r=post(v,url+'/fiscal-risk',{**q,'income_tax':env('IS',wid,req,d['digest'])}).json();check_result(r,['CALENDRIER','IS']);assert {'GROSS_BELOW_DOCUMENTED_MINIMUM','BOOK_TAX_GAP'}<={x['code'] for x in r['issues'] if x['module']=='IS' and x['priority']=='high'};assert r['sources']['IS']['period_end']=='2026-12-31';assert r['sources']['IS']['digest']==d['digest'];assert v.get(url).json()['revision']==rev
    print('PASS IS: verified annual RC15 source and both documentary discrepancies')

def ras_case():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,rev=setup_ras(td);v=cl['viewer'];q=scope(rev());req=ras_payload(rev());d=post(v,url+'/accounting-reference/withholding-review',req).json();r=post(v,url+'/fiscal-risk',{**q,'withholding':env('RAS',wid,req,d['digest'])}).json();check_result(r,['CALENDRIER','RAS']);assert r['sources']['RAS']['digest']==d['digest'];assert any(x['module']=='RAS' and x['code']=='REMITTANCE_GAP' and x['record_id']=='inv-tax-buy' and x['scope']=='ras-a' for x in r['issues']);assert rev()==q['revision']
    print('PASS RAS: verified source and remittance risk with source identifiers')
if __name__=='__main__':
    cases={'calendar':calendar_case,'vat':vat_case,'is':is_case,'ras':ras_case}
    if len(sys.argv)==2 and sys.argv[1] in cases:cases[sys.argv[1]]()
    elif len(sys.argv)==1 and not os.environ.get('DIAVIFIN_TEST_DATABASE_URL'):
        for case in cases:subprocess.run([sys.executable,__file__,case],check=True)
    else:raise SystemExit('Choose one isolated fixture for PostgreSQL: calendar, vat, is, ras')
