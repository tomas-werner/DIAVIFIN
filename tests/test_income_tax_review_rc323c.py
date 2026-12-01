"""Synthetic IS worksheet recipe. No legal rates or real fiscal records."""
import copy,csv,io,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_statement_builder_rc15 import fixture
from tests.test_financial_analysis_rc291 import ASSIGN,generate,add_year
from tests.test_records import row
from tests.test_business_integration_rc7 import H,grant
from backend import statement_builder as sb


def setup_tax(td):
    db,ids,cl,wid,url,adm=fixture(td);a,e=cl['admin'],cl['editor']
    def rule(code,rate='0.1234',start='2026-01-01',mode='rate'):
        return dict(tax_type='IS',code=code,mode=mode,rate=rate,valid_from=start,valid_until='2026-12-31',scope='Recette uniquement',basis='Hypothese fictive',legal_reference='Document fictif')
    p=dict(revision=a.get(url).json()['revision'],year_id='fy',standard='CGNC',valid_from='2026-01-01',valid_until='2026-12-31',source_reference='Document fictif',confirm_documented=True,fiscal_rules=[rule('FICTIF'),rule('ZERO','0'),rule('PARTIAL',start='2026-07-01'),rule('DOC',None,mode='documentary')])
    s=a.get(url).json();rows=s['state']['rows'];rows['accounting.account'].append(row('tax',{'code':'6701','name':'Impots sur les resultats'},'co',''))
    rows['accounting.balance_line'][0]['values'].update(movement_credit='450',closing_debit='750')
    rows['accounting.balance_line'].append(row('bal-tax',dict(snapshot_id='bal',account_id='tax',opening_debit='0',opening_credit='0',movement_debit='50',movement_credit='0',closing_debit='50',closing_credit='0'),'co','fy'))
    for acc in rows['accounting.account']:acc['values']['account_class']=acc['values']['code'][0]
    a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status()
    p.update(revision=a.get(url).json()['revision'],mappings=[{**x,'justification':'Document fictif'} for x in ASSIGN+[dict(account_id='tax',bucket='TAX')]])
    r=a.post(url+'/accounting-reference/profiles',headers=H,json=p);assert r.is_success,r.text;pid=r.json()['id']
    r=a.post(url+'/accounting-reference/mapping',headers=H,json=dict(revision=a.get(url).json()['revision'],profile_id=pid,snapshot_id='bal',confirm_mapping=True));assert r.is_success,r.text;v=r.json()['mapping_version']
    def post(t,suffix,b):
        r=t.post(url+'/statement-builder/'+suffix,headers=H,json={'revision':a.get(url).json()['revision'],**b});assert r.is_success,r.text;return r.json()
    p=dict(snapshot_id='bal',mapping_version=v,confirm_complete=True,confirm_preclosing=True);r=post(e,'preview',p);assert r['eligible'],r['issues'];cur=post(e,'commit',{**p,'preview_id':r['preview_id']})['batch_id']
    return db,ids,cl,wid,url,adm,cur

def payload(rev,cur):
    def ev(a,ref='Piece fictive'):return dict(amount=str(a),reference=ref)
    return dict(revision=rev,receipt_id=cur,scope_reference='Dossier fictif',confirm_scope=True,adjustment_reference='Liste fictive',adjustments=[dict(code='A',label='Charge a reintegrer',kind='addback',account_id='personnel',**ev(100,'=PIECE')),dict(code='D',label='Deduction documentee',kind='deduction',**ev(50))],loss_used=ev(100),ordinary_rule_code='FICTIF',minimum_tax=ev(75),gross_tax=ev('67.87'),gross_basis='ordinary',advances=ev(80))

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,cur=setup_tax(td);a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];base=url+'/financial-analysis';rev=a.get(url).json()['revision'];q=payload(rev,cur)
    def call(body,status=200,client=v,suffix='/income-tax'):
        r=client.post(base+suffix,headers=H,json=body);assert r.status_code==status,(status,r.status_code,r.text[:800]);return r
    def values(d):return {x['code']:x['amount'] for x in d['rows']}
    d=call(q).json();x=values(d)
    assert x=={'NET':'550.0000','BOOK_TAX':'50.0000','PRE_TAX':'600.0000','ADDBACKS':'100.0000','DEDUCTIONS':'50.0000','FISCAL_BEFORE_LOSS':'650.0000','LOSS_USED':'100.0000','FISCAL_AFTER_LOSS':'550.0000','ORDINARY_SCENARIO':'67.8700','MINIMUM_TAX':'75.0000','GROSS_TAX':'67.8700','GROSS_GAP':'0.0000','BOOK_GAP':'17.8700','ADVANCES':'80.0000','NET_SETTLEMENT':'-12.1300'},x
    assert {'GROSS_BELOW_DOCUMENTED_MINIMUM','BOOK_TAX_GAP'} <= {r['code'] for r in d['issues']} and d['selected_candidate_matches'] is True
    assert d['arithmetic_complete'] and not d['tax_return_eligible'] and not d['legal_applicability_verified'] and not d['published'];assert d['digest']==sb.digest({k:v for k,v in d.items() if k!='digest'});assert d['adjustments'][0]['account_code']=='6171';assert a.get(url).json()['revision']==rev
    for dataset,n in [('summary',15),('adjustments',2)]:
        ex=call({**q,'expected_digest':d['digest'],'dataset':dataset},suffix='/income-tax-export');rows=list(csv.DictReader(io.StringIO(ex.text.lstrip('\ufeff')),delimiter=';'));assert len(rows)==n and all(r['digest']==d['digest'] and r['receipt_id']==cur and r['tax_return_eligible']=='false' for r in rows)
        if dataset=='adjustments':assert rows[0]['reference']=="'=PIECE"
        else:assert rows[-1]['amount']=='-12.1300'
    assert call({**q,'expected_digest':d['digest'],'dataset':'json'},suffix='/income-tax-export').json()==d
    # No automatic maximum: ordinary 67.87 remains selected even with higher documented minimum 75.
    minimum=call({**q,'gross_basis':'minimum','gross_tax':{'amount':'75','reference':'Justificatif fictif'}}).json();assert values(minimum)['GROSS_GAP']=='0.0000'
    gap=call({**q,'gross_basis':'minimum'}).json();assert values(gap)['GROSS_GAP']=='-7.1300' and 'GROSS_GAP' in {r['code'] for r in gap['issues']};call({**q,'gross_basis':'minimum','expected_digest':d['digest']},409,suffix='/income-tax-export')
    missing=call(dict(revision=rev,receipt_id=cur,scope_reference='Perimetre',confirm_scope=True)).json();x=values(missing);assert x['PRE_TAX']=='600.0000' and x['ADDBACKS'] is None and x['FISCAL_AFTER_LOSS'] is None and x['NET_SETTLEMENT'] is None and not missing['arithmetic_complete']
    empty=call({**q,'adjustments':[],'loss_used':{'amount':'0','reference':'Zero explicite'},'ordinary_rule_code':'ZERO','gross_tax':{'amount':'0','reference':'Zero explicite'}}).json();assert values(empty)['ADDBACKS']=='0.0000' and values(empty)['ORDINARY_SCENARIO']=='0.0000' and values(empty)['GROSS_GAP']=='0.0000'
    doc=call({**q,'ordinary_rule_code':'DOC'}).json();assert values(doc)['ORDINARY_SCENARIO'] is None and 'RATE_DOCUMENTARY' in {x['code'] for x in doc['issues']}
    neg=copy.deepcopy(q);neg['adjustments'][1]['amount']='900';neg['loss_used']['amount']='0';x=values(call(neg).json());assert x['FISCAL_AFTER_LOSS']=='-200.0000' and x['ORDINARY_SCENARIO']=='0.0000'
    for mutate in (lambda x:x['loss_used'].update(amount='651'),lambda x:x['adjustments'][0].update(account_id='tax'),lambda x:x['adjustments'][0].update(account_id='other'),lambda x:x['adjustments'][1].update(code='a'),lambda x:x['adjustments'][0].update(amount='-1'),lambda x:x.update(adjustment_reference=None),lambda x:x.update(gross_basis=None),lambda x:x.update(confirm_scope=False),lambda x:x['advances'].update(reference=' ')):
        bad=copy.deepcopy(q);mutate(bad);call(bad,422)
    call({**q,'ordinary_rule_code':'ABSENT'},409);call({**q,'ordinary_rule_code':'PARTIAL'},409);call({**q,'revision':rev-1},409);call(q,404,o)
    interim=generate(a,e,url,add_year(a,url,2024,'2024-09-30',500,100));rev2=a.get(url).json()['revision'];call({**q,'revision':rev2,'receipt_id':interim},422);call(q,409)
    # Stale RC15 proof cannot be reused even with refreshed workspace revision.
    s=a.get(url).json();s['state']['rows']['accounting.balance_line'][0]['values']['closing_debit']='749';a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();call({**q,'revision':a.get(url).json()['revision']},409)
    grant(a,adm,ids['editor']);call({**q,'revision':a.get(url).json()['revision']},403,e)
    print('PASS RC32.3C: annual verified RC15, nonzero booked tax, pre-tax identity, explicit adjustments, losses, rule dates and zero, no auto regime, negative net, missing, CSV/JSON, stale receipt and export, ACL, read-only.')
if __name__=='__main__':main()
