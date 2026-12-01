"""Synthetic read-only funding workpaper API and arithmetic tests."""
import copy,csv,io,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_statement_builder_rc15 import fixture
from tests.test_financial_analysis_rc291 import generate,add_year
from tests.test_business_integration_rc7 import H,grant
from backend import funding_table as f,collaboration as c,financial_analysis as fa


def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm=fixture(td);a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];base=url+'/financial-analysis'
    cur=generate(a,e,url);prior=generate(a,e,url,add_year(a,url,2025,'2025-12-31',800,300));interim=generate(a,e,url,add_year(a,url,2024,'2024-09-30',500,100));older=generate(a,e,url,add_year(a,url,2023,'2023-12-31',500,100))
    rev=a.get(url).json()['revision'];q=dict(revision=rev,receipt_id=cur,previous_id=prior,scope_reference='Dossier fictif, périmètre constant',confirm_scope=True)
    def call(q,status=200,client=v,path='/funding'):
        r=client.post(base+path,headers=H,json=q);assert r.status_code==status,(status,r.status_code,r.text[:500]);return r
    d=call(q).json();r={x['code']:x for x in d['rows']}
    assert d['flow_state']=='not_documented' and d['flows'] is None and d['published'] is False
    assert r['FRF']['current']=='800.0000' and r['FRF']['previous']=='700.0000' and r['FRF']['resource']=='100.0000'
    assert r['TN']['employment']=='100.0000' and r['BFG']['delta']=='0.0000' and d['summary_employment']==d['summary_resource']=='100.0000'
    assert set(d['checks'].values())=={'0.0000'} and not d['source']['source_approved']
    flows={k:{'amount':'0','reference':'Pièce fictive'} for k in f.FIELDS};flows['caf']['amount']='600';flows['dividends']['amount']='500';flows['new_debt']['amount']='200';flows['acquisitions']['amount']='200'
    body={**q,'flows':flows};d=call(body).json();assert d['flows']['autofinancing']=='100.0000' and d['flows']['stable_net']=='100.0000' and d['flows']['reconciled'] and d['flows']['total_resource']==d['flows']['total_employment']=='300.0000'
    assert a.get(url).json()['revision']==rev
    ex=call({**body,'expected_digest':d['digest']},path='/funding-export');rows=list(csv.DictReader(io.StringIO(ex.text.lstrip('\ufeff')),delimiter=';'));assert all(x['digest']==d['digest'] and x['receipt_n']==cur for x in rows) and any(x['code']=='frf_gap' and x['current']=='0.0000' for x in rows)
    bad=copy.deepcopy(body);bad['flows']['acquisitions']['amount']='225';x=call(bad).json();assert x['flow_state']=='gap' and x['flows']['frf_gap']=='-25.0000' and x['flows']['total_gap']=='-25.0000';call({**bad,'expected_digest':d['digest']},409,path='/funding-export')
    # Negative autofinancing is an employment, not a negative gross resource.
    neg=copy.deepcopy(body);neg['flows']['caf']['amount']='-50';neg['flows']['dividends']['amount']='0';neg['flows']['new_debt']['amount']='350';x=call(neg).json();assert x['flows']['autofinancing']=='-50.0000' and x['flows']['reconciled'] and x['flows']['rows'][0]['employment']=='50.0000'
    for mutate in (lambda x:x['flows'].pop('caf'),lambda x:x['flows']['dividends'].update(amount='-1'),lambda x:x['flows']['caf'].update(reference='  '),lambda x:x['flows']['caf'].update(amount='NaN')):
        bad=copy.deepcopy(body);mutate(bad);call(bad,422)
    for prev in (cur,interim,older):call({**q,'previous_id':prev},422)
    call({**q,'confirm_scope':False},422);call({**q,'scope_reference':' '},422);call({**q,'revision':rev-1},409);call(q,404,o)
    # Exact sign logic including nonzero BFG and negative FRF/TN.
    state=a.get(url).json()['state'];source=fa.read_source(state,c.record_map(state),cur);prev=fa.read_source(state,c.record_map(state),prior)
    def model(src,changes):
        m,ss,aa=src;return m,[{**x,'amount':changes.get(x['line_code'],x['amount'])} for x in ss],aa
    now=model(source,{'DF_FIXED':'1000','DF_STOCK':'200','DF_CASH_A':'50','DF_EQUITY':'-100','DF_DEBT':'700','DF_SUPPLIER':'500','DF_CASH_L':'150','RC15_TOTAL_ASSETS':'1250','RC15_TOTAL_LIABS':'1250'})
    before=model(prev,{'DF_FIXED':'900','DF_STOCK':'100','DF_CASH_A':'100','DF_EQUITY':'200','DF_DEBT':'600','DF_SUPPLIER':'200','DF_CASH_L':'100','RC15_TOTAL_ASSETS':'1100','RC15_TOTAL_LIABS':'1100'})
    x=f.report(now,before,f.Request(**q));m={r['code']:r for r in x['rows']};assert m['FRF']['delta']=='-300.0000' and m['BFG']['delta']=='-200.0000' and m['TN']['delta']=='-100.0000';assert x['summary_employment']==x['summary_resource']=='300.0000'
    # Source change invalidates report and export, even if old receipt is immutable.
    s=a.get(url).json();s['state']['rows']['accounting.balance_line'][0]['values']['closing_debit']='799';a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();call(q,409);call({**q,'revision':a.get(url).json()['revision']},409)
    grant(a,adm,ids['editor']);call({**q,'revision':a.get(url).json()['revision']},403,e)
    print('PASS RC32.2B funding: consecutive annual RC15 receipts, balance masses, net variations, stable documented flows, AF negative, zero/missing, total/FRF gap, CSV and digest, stale data, access and no write.')
if __name__=='__main__':main()
