"""Synthetic double-entry, atomic transitions, counterparty and authorization tests."""
import sys,tempfile,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_integration_rc7 import setup,H,grant
from backend import collaboration as c
from backend.accounting_ledger import ENTRY,LINE
from backend.restore_copy import restore_copy

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm,s=setup(td);a,e,v,o=[clients[n] for n in ('admin','editor','viewer','outside')];base=url+'/accounting-ledger'
    def get(t=a,**kw):
        r=t.get(base,params=kw);r.raise_for_status();return r.json()
    def rev():return get()['revision']
    def post(t,p,b):return t.post(base+p,headers=H,json=b)
    def action(t,eid,act,expect=200):
        r=post(t,'/entries/'+eid+'/action',dict(revision=rev(),action=act));assert r.status_code==expect,(act,r.status_code,r.text);return r
    assert o.get(base).status_code==404
    r=post(a,'/references',dict(revision=rev(),kind='starter'));r.raise_for_status();d=get();assert d['legacy_count']==2 and d['posted_count']==0
    accounts={x['code']:x['id'] for x in d['accounts']};journals={x['code']:x['id'] for x in d['journals']}
    def line(ac,de,cr):return dict(account_id=accounts[ac],label='Facture test',debit=de,credit=cr,auxiliary_code='001',cheque_number='000123')
    body=dict(revision=rev(),year_id='fy',period_id='period',journal_id=journals['VT'],accounting_date='2026-03-01',piece_reference='F001',entry_number='VT001',label='Vente fictive',lines=[line('3421','1200','0'),line('7111','0','1000'),line('4455','0','200')])
    assert post(v,'/entries',body).status_code==403
    for lines in [[line('3421','100','1'),line('7111','0','99')],[line('3421','1201','0'),*body['lines'][1:]],[line('3421','1.001','0'),line('7111','0','1.001')],[line('3421','100','0'),line('3421','0','100')],[line('3421','0','0'),line('7111','0','0')]]:
        bad=copy.deepcopy(body);bad['lines']=lines;assert post(e,'/entries',bad).status_code==422
    assert post(e,'/entries',{**body,'accounting_date':'2027-01-01'}).status_code==422
    r=post(e,'/entries',body);r.raise_for_status();eid=r.json()['id'];assert post(e,'/entries',body).status_code==409
    assert get()['posted_count']==0 and get(view='ledger')['total']==0
    assert post(e,'/entries',{**body,'revision':rev()}).status_code==422
    # Generic API cannot post, attach extra line or edit a controlled entry.
    raw=a.get(url).json();state=raw['state'];entry=next(r for r in state['rows'][ENTRY] if r['id']==eid);entry['values']['posting_state']='posted'
    assert a.put(url,headers=H,json={'revision':raw['revision'],'state':state}).status_code==422
    raw=a.get(url).json();state=raw['state'];extra=copy.deepcopy(next(r for r in state['rows'][LINE] if r['values']['entry_id']==eid));extra['id']='forged';extra.pop('ledger_version');state['rows'][LINE].append(extra)
    assert a.put(url,headers=H,json={'revision':raw['revision'],'state':state}).status_code==422
    # Edit remains a whole balanced draft, with prior rows retired.
    r=e.put(base+'/entries/'+eid,headers=H,json={**body,'revision':rev(),'label':'Vente corrigée'});r.raise_for_status()
    action(e,eid,'submit');action(e,eid,'review',403);action(a,eid,'review');action(a,eid,'approve')
    d=get();assert d['posted_count']==1 and d['total_debit']=='1200.0000';assert d['items'][0]['lines'][0]['counterparties']=='4455, 7111'
    b=get(view='balance')['items'];assert {x['code']:x['closing_debit'] for x in b}['3421']=='1200.0000'
    led=get(view='ledger',account_id=accounts['3421']);assert led['total']==1 and led['items'][0]['running']=='1200.0000' and led['items'][0]['cheque_number']=='000123'
    assert e.put(base+'/entries/'+eid,headers=H,json={**body,'revision':rev()}).status_code==422
    # Reversal exact opposite; no destructive reversal of original.
    rb=dict(revision=rev(),year_id='fy',period_id='period',journal_id=journals['OD'],accounting_date='2026-03-02',entry_number='OD001',piece_reference='R001',label='Correction fictive')
    r=post(e,'/entries/'+eid+'/reverse',rb);r.raise_for_status();reid=r.json()['id'];assert post(e,'/entries/'+eid+'/reverse',{**rb,'entry_number':'OD002','revision':rev()}).status_code==422
    action(e,reid,'submit');action(a,reid,'review');action(a,reid,'approve');assert all(x['closing_debit']==x['closing_credit']=='0.0000' for x in get(view='balance')['items'])
    # Opening and period locks; account is inactive but history survives.
    opening={**body,'revision':rev(),'journal_id':journals['AN'],'entry_number':'AN001','accounting_date':'2026-01-01','lines':[line('5141','100','0'),line('1111','0','100')]}
    r=post(e,'/entries',opening);r.raise_for_status();oid=r.json()['id'];action(e,oid,'submit');action(a,oid,'review');action(a,oid,'approve');assert get()['opening_count']==1
    assert any(x['opening_debit']=='100.0000' for x in get(view='balance')['items'])
    raw=a.get(url).json();state=raw['state'];state['rows']['core.period'][0]['values']['closed']=True;a.put(url,headers=H,json={'revision':raw['revision'],'state':state}).raise_for_status()
    assert post(e,'/entries',{**body,'revision':rev(),'entry_number':'VT002'}).status_code==422
    # Reopening and changes to account identities referenced by posted entries are refused.
    raw=a.get(url).json();state=raw['state'];state['rows']['core.period'][0]['values']['closed']=False
    assert a.put(url,headers=H,json={'revision':raw['revision'],'state':state}).status_code==422
    raw=a.get(url).json();state=raw['state'];next(r for r in state['rows']['accounting.account'] if r['id']==accounts['3421'])['values']['code']='3429'
    assert a.put(url,headers=H,json={'revision':raw['revision'],'state':state}).status_code==422
    pcsi=post(a,'/references',dict(revision=rev(),kind='pcsi'));pcsi.raise_for_status();assert pcsi.json()['created']==11 and any(r['code']=='71211' for r in get()['accounts'])
    import os
    if not os.environ.get('DIAVIFIN_TEST_DATABASE_URL'):assert restore_copy(db,Path(td)/'ledger-copy.sqlite3')['status']=='verified_isolated_candidate'
    # Explicit family restrictions and filtered readers.
    grant(a,adm,ids['editor']);assert e.get(base).status_code==403
    assert '000123' in a.get(base+'/export',params={'view':'ledger','year_id':'fy'}).text
    assert o.get(base+'/export').status_code==404
    print('PASS RC22: draft, double entry, compound counterparties, atomic review/post, exact reversal, AN, closed period, stale revision, generic bypass, filtered access and CSV.')
if __name__=='__main__':main()
