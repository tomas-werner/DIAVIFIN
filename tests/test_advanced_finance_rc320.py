"""Synthetic financial workpapers: exact arithmetic, provenance and access."""
import copy,csv,io,json,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_statement_builder_rc15 import fixture
from tests.test_financial_analysis_rc291 import generate
from tests.test_business_integration_rc7 import H,grant
from backend import advanced_finance as af


def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm=fixture(td)
    a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')]
    cur=generate(a,e,url);base=url+'/financial-analysis';d=v.get(base+'/report',params={'receipt_id':cur}).json()
    initial=a.get(url).json();rev=initial['revision']
    def req(metric='CAF',amounts=None,**kw):
        data={'CAF':{'noncash_expenses':'100','noncash_income':'20','disposal_book_value':'40','disposal_proceeds':'80','grant_income':'10'},'DSCR':{'cfads':'450','principal':'200','interest':'25'},'ROIC':{'operating_tax':'120','capital_start':'800','capital_end':'1000'}}[metric]
        if amounts is not None:data.update(amounts)
        return {'revision':rev,'receipt_id':cur,'source_digest':d['source']['source_digest'],'metric':metric,'inputs':{k:{'amount':val,'reference':'=DOCUMENT fictif '+k} for k,val in data.items()},'scope_reference':'Exercice synthetique 2026 ; MAD ; methode documentee','confirm_scope':True,**kw}
    def post(q,status=200,client=v,path='/advanced',headers=H):
        r=client.post(base+path,json=q,headers=headers)
        assert r.status_code==status,(r.status_code,status,r.text[:600]);return r
    q=req();caf=post(q).json();assert caf['value']=='630.0000' and caf['numerator']=='630.0000' and caf['denominator'] is None
    assert caf['source_lines']==[{'code':'RC15_NET_RESULT','amount':'600.0000'}] and caf['components'][0]['amount']=='30.0000'
    assert all(x['origin']=='analyst_assertion' for x in caf['inputs']) and not caf['evidence_independently_verified'] and not caf['published'] and not caf['source_approved']
    assert post(req('DSCR')).json()['value']=='2.0000'
    rr=post(req('ROIC')).json();assert rr['value']=='53.3333' and rr['numerator']=='480.0000' and rr['denominator']=='900.0000'
    assert rr['source_lines']==[{'code':'RC15_OP_RESULT','amount':'600.0000'}]
    fine=post(req('ROIC',{'capital_start':'0.0001','capital_end':'0.0002'})).json();assert fine['denominator']=='0.00015' and fine['value']=='320000000.0000'
    assert post(req('DSCR',{'cfads':'-100'})).json()['value']=='-0.4444'
    z=post(req('DSCR',{'principal':'0','interest':'0'})).json();assert z['value'] is None and z['reason']
    z=post(req('ROIC',{'capital_start':'0','capital_end':'1000'})).json();assert z['value'] is None and z['reason']
    assert post(req('CAF',{k:'0' for k in af.FIELDS['CAF']})).json()['value']=='600.0000'
    # Invalid or missing information must not become zero, or allow scope drift.
    bad=copy.deepcopy(q);del bad['inputs']['grant_income'];post(bad,422)
    bad=copy.deepcopy(q);bad['inputs']['noncash_expenses']['reference']='   ';post(bad,422)
    bad=copy.deepcopy(q);bad['inputs']['noncash_expenses']['reference']='\u0000';post(bad,422)
    for value in ('','-1','1e3','1,0','NaN','Infinity','0001','1.00001','10000000000000000',10,True,None):post(req('CAF',{'noncash_expenses':value}),422)
    post(req('DSCR',{'principal':'-1'}),422);post(req('ROIC',{'operating_tax':'-1'}),422)
    post({**q,'confirm_scope':False},422);post({**q,'confirm_scope':1},422);post({**q,'scope_reference':' '},422);post({**q,'other':1},422)
    post({**q,'source_digest':'0'*64},409);post({**q,'revision':rev-1},409);post({**q,'receipt_id':'target'},404)
    post(q,403,headers={});post(q,404,client=o)
    # Export retains explicit zero/signed values, and makes untrusted text inert.
    ex=post({**q,'expected_digest':caf['digest']},path='/advanced-export')
    assert ex.headers['cache-control']=='no-store';lines=list(csv.DictReader(io.StringIO(ex.text.lstrip('\ufeff')),delimiter=';'))
    assert len(lines)==10 and {r['digest'] for r in lines}=={caf['digest']}
    assert all(r['reference'].startswith("'=") for r in lines if r['kind']=='analyst_assertion')
    assert next(r for r in lines if r['code']=='value')['amount']=='630.0000'
    post({**q,'expected_digest':'0'*64},409,path='/advanced-export')
    signed=req('DSCR',{'cfads':'-100'});sd=post(signed).json();ex=post({**signed,'expected_digest':sd['digest']},path='/advanced-export');assert '"-100.0000"' in ex.text
    # No business record changes from any computation or export.
    final=a.get(url).json();assert final['state']==initial['state'] and final['revision']==rev and final['row_revisions']==initial['row_revisions']
    # Re-check access and the exact revision on every export.
    ed=post(q,client=e).json();grant(a,adm,ids['editor']);post({**q,'expected_digest':ed['digest']},403,client=e,path='/advanced-export');post(q,403,client=e)
    # Unrelated mutation invalidates the signed workpaper's revision; altered source fails RC15 proof.
    s=a.get(url).json();s['state']['rows']['accounting.journal'][0]['values']['name']='Journal modifie';a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status()
    post({**q,'expected_digest':caf['digest']},409,path='/advanced-export')
    s=a.get(url).json();s['state']['rows']['accounting.balance_line'][0]['values']['closing_debit']='799';a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();post({**q,'revision':a.get(url).json()['revision']},409)
    print('PASS RC32.0: CAF/DSCR/ROIC workpapers, verified RC15, explicit complements, negative and zero denominator controls, CSV proof, unchanged business records, stale source/revision, restricted access.')
if __name__=='__main__':main()
