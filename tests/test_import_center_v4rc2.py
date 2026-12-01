"""Synthetic end-to-end tests using the real API, SQLite and restore verifier."""
import copy
import json
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select
from tests.test_sage_intake_rc11 import setup, H
from tests.test_records import row
from backend import collaboration as c
from backend.import_center import PARTY_HEADER, BANK_HEADER, verify_receipts, TARGET
from backend.restore_copy import restore_copy
from backend.write_access import catalog

PARTIES = ';'.join(PARTY_HEADER)+'\nC001;Client Test;1;0;001234567890123;51410000\nF001;Fournisseur Test;0;1;;\n'
BANK = ';'.join(BANK_HEADER)+'\n2026-02-01;2026-02-02;Cheque 000012;REF-A;000012;50;0;950;F001\n2026-02-03;;Virement recu;REF-B;;0;200;1150;C001\n2026-02-03;;Frais;REF-C;;10;0;1140;\n'


def main():
    with tempfile.TemporaryDirectory() as td:
        db,ids,clients,wid,url,adm=setup(td)
        editor,admin,viewer,outside=(clients[n] for n in ('editor','admin','viewer','outside'))
        base=url+'/import-center'
        def state():return editor.get(url).json()
        def request(client,action,body,status=200):
            r=client.post(base+'/'+action,headers=H,json=body);assert r.status_code==status,(r.status_code,r.text[:500]);return r.json()
        def body(kind='parties',**kwargs):
            return dict(revision=state()['revision'],kind=kind,year_id='fy',source_reference='Source fictive '+kind,csv_text=PARTIES if kind=='parties' else BANK,**kwargs)
        def commit_args(b,p):return {**b,'preview_sha256':p['preview_sha256'],'confirm_source':True}
        current=state();current['state']['rows']['treasury.bank_account']=[row('bank',{'code':'BQ1','bank_name':'Banque fictive','account_label':'Courant','currency_code':'MAD','account_id':'cash','active':True},'co')]
        editor.put(url,headers=H,json={'revision':current['revision'],'state':current['state']}).raise_for_status()
        pbody=body();assert outside.get(base).status_code==404 and viewer.get(base).status_code==200
        request(viewer,'preview',pbody,403);request(outside,'preview',pbody,404)
        request(editor,'preview',{**pbody,'csv_text':PARTIES+'c001;Autre;1;0;;\n'},422)
        request(editor,'preview',{**pbody,'csv_text':PARTIES.replace('51410000','99999999')},422)
        p=request(editor,'preview',pbody);assert p['counts']=={'create':2,'match':0}
        args=commit_args(pbody,p)
        request(editor,'commit',{**args,'confirm_source':False},422)
        request(editor,'commit',{**args,'csv_text':PARTIES+'C002;Autre;1;0;;\n'},409)
        fam=catalog()[0];allowed={fam['imports.batch']:['create']}
        admin.put(adm+'/members/'+ids['editor']+'/write-policy',headers=H,json={'restricted':True,'families':allowed,'special':['imports']}).raise_for_status()
        request(editor,'commit',args,403);assert state()['revision']==pbody['revision']
        admin.put(adm+'/members/'+ids['editor']+'/write-policy',headers=H,json={'restricted':False,'families':{},'special':[]}).raise_for_status()
        result=request(editor,'commit',args);assert result['created']=={'operations.party':2}
        request(editor,'commit',args,409);request(editor,'preview',body(),409)
        parties={r['values']['code']:r for r in state()['state']['rows']['operations.party']}
        assert len(parties)==2 and parties['C001']['values']['account_id']=='cash' and parties['F001']['values']['is_supplier']
        assert parties['C001']['values']['ice']=='001234567890123' and all(r['status']=='draft' for r in parties.values())
        nextbody=body();nextbody['csv_text']=PARTIES+'C002;Nouveau;1;0;;\n';p=request(editor,'preview',nextbody);assert p['counts']=={'create':1,'match':2}
        request(editor,'preview',{**nextbody,'csv_text':nextbody['csv_text'].replace('Client Test','Autre client')},409)
        nextresult=request(editor,'commit',commit_args(nextbody,p));assert nextresult['matched']==2
        b=body('bank',period_id='wrong-period',bank_account_id='bank',start_date='2026-02-01',end_date='2026-02-28',opening_balance='1000',closing_balance='1140')
        request(editor,'preview',{**b,'closing_balance':'1141'},422)
        request(editor,'preview',{**b,'csv_text':BANK.replace('950;F001','951;F001')},422)
        request(editor,'preview',{**b,'csv_text':BANK.replace('950;F001','950;UNKNOWN')},422)
        request(editor,'preview',{**b,'csv_text':BANK.replace('50;0;950','50;1;950')},422)
        request(editor,'preview',{**b,'start_date':'2026-01-01'},422)
        request(editor,'preview',{**b,'bank_account_id':'missing'},422)
        p=request(editor,'preview',b);assert p['counts']['create']==3 and p['statement']['closing_balance']=='1140.0000'
        result2=request(editor,'commit',commit_args(b,p));assert result2['created']=={'treasury.bank_statement':1,'treasury.bank_transaction':3}
        s=state();data=s['state']['rows'];tx=data['treasury.bank_transaction'];stmt=data['treasury.bank_statement'][0]
        assert all(r['values']['statement_id']==stmt['id'] and r['status']=='draft' for r in tx)
        assert tx[0]['values']['cheque_number']=='000012' and tx[0]['values']['party_id']==parties['F001']['id']
        assert tx[1]['values']['party_id']==parties['C001']['id'] and tx[2]['values'].get('party_id') is None
        assert not any(code in data for code in ('operations.invoice','accounting.journal_entry','treasury.reconciliation'))
        # Authoritative SQL index, not only front-end counts.
        with c.engine().connect() as conn:
            indexed=conn.execute(select(c.record_index.c.record_id,c.record_index.c.form_code).where(c.record_index.c.workspace_id==wid)).all()
            assert {r[0] for r in indexed if r[1]=='treasury.bank_transaction'}=={r['id'] for r in tx}
        b['revision']=s['revision'];request(editor,'preview',{**b,'source_reference':'Autre ref','csv_text':BANK.replace('REF-A','REF-X')},409)
        receipt_url=base+'/receipts/'+result2['id'];assert viewer.get(receipt_url).status_code==200 and outside.get(receipt_url).status_code==404
        assert all(x['identical_to_creation'] for x in editor.get(receipt_url).json()['records'])
        # Tamper/forgery of the receipt is forbidden via the existing generic API.
        forged=copy.deepcopy(s['state']);r=copy.deepcopy(next(r for r in forged['rows']['imports.batch'] if r['id']==result2['id']));r['id']='forged';forged['rows']['imports.batch'].append(r)
        assert editor.put(url,headers=H,json={'revision':s['revision'],'state':forged}).status_code==403
        changed=copy.deepcopy(s['state']);next(r for r in changed['rows']['imports.batch'] if r['id']==result2['id'])['values']['row_count']=999
        assert editor.put(url,headers=H,json={'revision':s['revision'],'state':changed}).status_code==409
        # Ordinary draft edit is allowed but receipt continues to reflect historical creation.
        changed=copy.deepcopy(s['state']);changed['rows']['treasury.bank_transaction'][0]['values']['original_label']='Cheque corrige'
        editor.put(url,headers=H,json={'revision':s['revision'],'state':changed}).raise_for_status()
        assert sum(not x['identical_to_creation'] for x in editor.get(receipt_url).json()['records'])==1
        # Existing control workflow (no new route to bypass separation).
        for client,status in [(editor,'submitted'),(admin,'reviewed'),(admin,'approved')]:
            cur=state();next(r for r in cur['state']['rows']['treasury.bank_statement'] if r['id']==stmt['id'])['status']=status
            client.put(url,headers=H,json={'revision':cur['revision'],'state':cur['state']}).raise_for_status()
        assert len(verify_receipts(c.record_map(state()['state'])))==3
        assert restore_copy(db,Path(td)/'restore.sqlite3')['status']=='verified_isolated_candidate'
        c._engine.dispose();c._engine=None
    print('PASS V4 RC2: 3 parties, one statement, 3 bank movements persisted and indexed; exact balances, rights, duplicate/conflict protection, explicit links, receipt protection, workflow and isolated restoration.')


if __name__=='__main__':main()
