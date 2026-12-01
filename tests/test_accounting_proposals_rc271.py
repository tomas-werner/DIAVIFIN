"""Synthetic API fixture: confirmed source, exact cents and protected lineage."""
import tempfile,sys,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_cycle_rc16 import fixture,H,grant
from backend import accounting_ledger as l

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm,_=fixture(td)
    a,e,v,o=[clients[n] for n in ('admin','editor','viewer','outside')];base=url+'/accounting-proposals';ledger=url+'/accounting-ledger'
    def get(client=a):
        r=client.get(base);r.raise_for_status();return r.json()
    r=a.post(ledger+'/references',headers=H,json={'revision':get()['revision'],'kind':'starter'});r.raise_for_status()
    refs=get();ac={r['code']:r['id'] for r in refs['accounts']};j={r['code']:r['id'] for r in refs['journals']}
    raw=a.get(url).json();state=raw['state'];state['rows']['treasury.cash_account'][0]['values']['account_id']=ac['5161'];a.put(url,headers=H,json={'revision':raw['revision'],'state':state}).raise_for_status()
    def req(source='inv-a',kind='invoice',journal='VT',party='3421',base_account='7111',tax='4455',purpose='settlement'):
        return {'revision':get()['revision'],'source_id':source,'source_kind':kind,'journal_id':j[journal],'period_id':'period','entry_number':'P-'+source,'party_account_id':ac[party],'base_account_id':ac[base_account] if base_account else '', 'tax_account_id':ac[tax] if tax else '', 'payment_purpose':purpose,'confirm_single_base':kind=='invoice','confirm_no_duplicate':True}
    def post(path,b,client=e,status=200):
        r=client.post(base+path,headers=H,json=b);assert r.status_code==status,(r.status_code,r.text);return r.json()
    assert o.get(base).status_code==404
    assert {x['id'] for x in get()['sources']}=={'inv-a','inv-b','inv-c','cn','pay-a','pay-c'}
    body=req();post('/preview',body,v,403);post('/preview',body,o,404)
    for wrong in [{'confirm_no_duplicate':False},{'confirm_single_base':False},{'source_id':'pay-b'},{'journal_id':j['OD']},{'party_account_id':ac['4411']},{'tax_account_id':ac['3421']}]:post('/preview',{**body,**wrong},status=422)
    p=post('/preview',body);assert p['proof']['total']=='1200.0000' and p['proof']['tax']=='200.0000';assert get()['revision']==body['revision'];assert p['entry']['lines'][0]['debit']=='1200.0000'
    post('',{**body,'preview_sha256':'0'*64},status=409)
    saved=post('',{**body,'preview_sha256':p['proof']['sha256']});eid=saved['id'];assert saved['status']=='draft';assert a.get(ledger).json()['posted_count']==0
    post('/preview',{**body,'revision':get()['revision']},status=409);post('',{**body,'preview_sha256':p['proof']['sha256']},status=409)
    assert a.get(ledger).json()['items'][0]['proposal']['source_id']=='inv-a'
    raw=a.get(url).json();s=raw['state'];entry=next(r for r in s['rows'][l.ENTRY] if r['id']==eid);entry['rc27_proposal']['source_id']='inv-b';assert a.put(url,headers=H,json={'revision':raw['revision'],'state':s}).status_code==422
    edit=e.put(ledger+'/entries/'+eid,headers=H,json={**p['entry'],'revision':get()['revision']});assert edit.status_code==422,edit.text
    def action(client,act,status=200):
        r=client.post(ledger+'/entries/'+eid+'/action',headers=H,json={'revision':get()['revision'],'action':act});assert r.status_code==status,(r.status_code,r.text)
    action(e,'submit');action(e,'review',403);action(a,'review');action(a,'approve');assert a.get(ledger).json()['posted_count']==1
    # An approved invoice cannot acquire a new child after approval of its proposal.
    raw=a.get(url).json();s=raw['state'];child=copy.deepcopy(s['rows']['operations.invoice_line'][0]);child.update(id='late-line',status='draft');child['values'].update(line_number=9);s['rows']['operations.invoice_line'].append(child)
    assert a.put(url,headers=H,json={'revision':raw['revision'],'state':s}).status_code==422
    # Credits invert the source entry. Purchase and effective payment do not assume TVA rates.
    p=post('/preview',req('cn',tax=''));assert p['entry']['lines'][0]['credit']=='100.0000' and p['entry']['lines'][1]['debit']=='100.0000'
    p=post('/preview',req('inv-c',journal='AC',party='4411',base_account='6111',tax=''));assert p['entry']['lines'][0]['credit']=='700.0000'
    p=post('/preview',req('pay-a','payment','CA','3421','',''));assert p['entry']['accounting_date']=='2026-02-20' and p['entry']['lines'][0]['debit']=='900.0000'
    p=post('/preview',req('pay-a','payment','CA','4421','','','advance'));assert p['entry']['lines'][1]['account_id']==ac['4421']
    p=post('/preview',req('pay-c','payment','CA','3411','','','advance'));assert p['entry']['lines'][1]['debit']=='300.0000'
    # Source changed after preview: revision conflict; draft evidence is immutable and must be regenerated.
    body=req('inv-b',tax='');p=post('/preview',body);eid=post('',{**body,'preview_sha256':p['proof']['sha256']})['id']
    raw=a.get(url).json();s=raw['state'];s['rows']['operations.party'][0]['values']['legal_name']='Client renommé';a.put(url,headers=H,json={'revision':raw['revision'],'state':s}).raise_for_status();action(e,'submit',422);action(e,'retire');assert not next(x for x in get()['sources'] if x['id']=='inv-b')['proposal_id']
    grant(a,adm,ids['editor']);assert e.get(base).status_code==403;post('/preview',req('inv-b',tax=''),status=403)
    print('PASS RC27.1: approved sources, sale/purchase/credit/payment/advance, explicit TVA, exact cents, revisions, digest, duplicate prevention, immutable provenance, stale source, human review and permissions.')
if __name__=='__main__':main()
