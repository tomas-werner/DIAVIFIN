"""RC4 end-to-end: exact candidates, ambiguity, atomic drafts, roles, replay."""
import copy
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import collaboration as c, matching as m
from backend.restore_copy import restore_copy
from tests.test_sage_intake_rc11 import setup, H
from tests.test_records import row
from tests.test_commercial_import_v4rc3 import PARTIES, INVOICES, PAYMENTS
from backend.import_center import BANK_HEADER

DAY='2026-02-25'

def scenario(td):
    db,ids,clients,wid,url,adm=setup(td)
    a,e=clients['admin'],clients['editor']
    def state():return e.get(url).json()
    def post(path,body,client=e):
        r=client.post(url+path,headers=H,json=body);r.raise_for_status();return r.json()
    def seed_import(kind,txt,**kwargs):
        b=dict(revision=state()['revision'],kind=kind,year_id='fy',source_reference='Fictive '+kind,csv_text=txt,**kwargs)
        if kind!='parties':b['period_id']='wrong-period'
        p=post('/import-center/preview',b)
        return post('/import-center/commit',{**b,'preview_sha256':p['preview_sha256'],'confirm_source':True})
    cur=state();cur['state']['rows'].update({'treasury.bank_account':[row('bank',dict(code='BQ1',bank_name='Banque fictive',account_label='Courant',currency_code='MAD',account_id='cash',active=True),'co')],'treasury.cash_account':[row('register',dict(code='CS1',label='Caisse fictive',currency_code='MAD'),'co')]})
    e.put(url,headers=H,json={'revision':cur['revision'],'state':cur['state']}).raise_for_status()
    seed_import('parties',PARTIES)
    seed_import('invoices',INVOICES)
    # Exact full payment of sale; outgoing cash payment remains pending.
    seed_import('payments',PAYMENTS.replace(';200;000012',';1200;000012'))
    seed_import('bank',';'.join(BANK_HEADER)+'\n2026-02-20;;Cheque fictif;REF001;000012;0;1200;2200;C001\n',bank_account_id='bank',start_date='2026-02-01',end_date='2026-02-28',opening_balance='1000',closing_balance='2200')
    # Only the declared payment becomes effective; never inferred by matching.
    cur=state();pay=cur['state']['rows']['treasury.payment'][0];pay['values'].update(payment_state='cleared',cleared_on='2026-02-20')
    e.put(url,headers=H,json={'revision':cur['revision'],'state':cur['state']}).raise_for_status()
    def transition(client,status,forms,only=None):
        cur=state();changes=[]
        for form in forms:
            for rr in cur['state']['rows'].get(form,[]):
                if only is None or rr['id'] in only:
                    rr['status']=status;changes.append({'form_code':form,'record':rr,'expected_revision':cur['row_revisions'][rr['id']]})
        r=client.patch(url+'/records',headers=H,json={'base_revision':cur['revision'],'changes':changes});r.raise_for_status()
    forms=['operations.invoice','operations.invoice_line','operations.invoice_due','treasury.payment','treasury.bank_statement','treasury.bank_transaction']
    for t,status in ((e,'submitted'),(a,'reviewed'),(a,'approved')):transition(t,status,forms)
    # Controlled journal, same company, bank account, date and exact cheque.
    post('/accounting-ledger/references',dict(revision=state()['revision'],kind='starter'),a)
    ledger=e.get(url+'/accounting-ledger').json();ac={x['code']:x['id'] for x in ledger['accounts']};journals={x['code']:x['id'] for x in ledger['journals']}
    entry=post('/accounting-ledger/entries',dict(revision=state()['revision'],year_id='fy',period_id='wrong-period',journal_id=journals['BQ'],accounting_date='2026-02-20',piece_reference='REF001',entry_number='BQ-001',label='Cheque fictif',lines=[dict(account_id='cash',label='Cheque fictif',debit='1200',credit='0',cheque_number='000012'),dict(account_id=ac['3421'],label='Client',debit='0',credit='1200')]))
    for t,act in ((e,'submit'),(a,'review'),(a,'approve')):post('/accounting-ledger/entries/'+entry['id']+'/action',dict(revision=state()['revision'],action=act),t)
    return db,ids,clients,wid,url,adm,transition


def main():
    with tempfile.TemporaryDirectory() as td:
        db,ids,clients,wid,url,adm,transition=scenario(td)
        a,e,v,o=(clients[n] for n in ('admin','editor','viewer','outside'));base=url+'/matching'
        def read(client=e):
            r=client.get(base,params={'as_of':DAY});r.raise_for_status();return r.json()
        p=read();print('Candidate counts:',p['counts']);assert p['counts']=={'allocation':1,'bank':1,'cheque':1},p
        assert read(v)['can_create'] is False and o.get(base,params={'as_of':DAY}).status_code==404
        assert e.get(base,params={'as_of':'2026-02-30'}).status_code==422
        assert all(x['amount']=='1200.0000' for x in p['items'])
        ids_to_create=[x['id'] for x in p['items'] if x['kind']!='cheque'];cheque=next(x for x in p['items'] if x['kind']=='cheque')
        assert cheque['left_label'].startswith('000012') and cheque['date']=='2026-02-20'
        body=dict(revision=p['revision'],as_of=DAY,ids=ids_to_create)
        def commit(client,body,status):
            r=client.post(base+'/commit',headers=H,json=body);assert r.status_code==status,(r.status_code,r.text[:600]);return r.json()
        commit(v,body,403);commit(o,body,404);commit(e,{**body,'ids':[cheque['id']]},409);commit(e,{**body,'ids':[ids_to_create[0]]*2},422)
        cur=e.get(url).json();records=c.record_map(cur['state'])
        # Leading zero change is not a matching reference. No fuzzy label parsing.
        changed=copy.deepcopy(records);changed[cheque['left_id']][1]['values']['cheque_number']='12';d=m.analyze(changed,'co',date.fromisoformat(DAY));assert d['counts']['cheque']==0 and d['counts']['bank']==0,d
        # Ambiguous cheque/amount: a duplicate source does not pick the first candidate.
        duplicate=copy.deepcopy(records);r=copy.deepcopy(duplicate[cheque['left_id']][1]);r['id']='second-bank';duplicate[r['id']]=(m.TX,r);d=m.analyze(duplicate,'co',date.fromisoformat(DAY));assert d['counts']['bank']==d['counts']['cheque']==0
        # Pending cheque can be identified, but never allocated or cleared.
        pending=copy.deepcopy(records);pending[cheque['right_id']][1]['values'].update(payment_state='pending',cleared_on=None);d=m.analyze(pending,'co',date.fromisoformat(DAY));assert d['counts']['allocation']==0 and d['counts']['cheque']==1
        assert pending[cheque['right_id']][1]['values']['payment_state']=='pending'
        # Same amount and party with two invoices: no arbitrary match.
        ambiguous=copy.deepcopy(records);match=next(x for x in p['items'] if x['kind']=='allocation');invoice=copy.deepcopy(ambiguous[match['left_id']][1]);invoice['id']='second-invoice';invoice['values']['invoice_number']='F-SECOND';ambiguous[invoice['id']]=(m.cycle.INV,invoice)
        for rid,(code,r) in list(ambiguous.items()):
            if code in (m.cycle.LINE,m.cycle.DUE) and r['values'].get('invoice_id')==match['left_id']:
                child=copy.deepcopy(r);child['id']='second-'+rid;child['values']['invoice_id']=invoice['id'];ambiguous[child['id']]=(code,child)
        d=m.analyze(ambiguous,'co',date.fromisoformat(DAY));assert d['counts']['allocation']==0 and d['ambiguous']['allocation']>=1
        # A different company must never be suggested.
        wrong=copy.deepcopy(records);wrong[cheque['left_id']][1]['company']='another-company';d=m.analyze(wrong,'co',date.fromisoformat(DAY));assert d['counts']['bank']==0 and d['counts']['cheque']==0
        # Closed period and reservation guard (even a future draft).
        closed=copy.deepcopy(records);closed['wrong-period'][1]['values']['closed']=True;d=m.analyze(closed,'co',date.fromisoformat(DAY));assert d['counts']['allocation']==d['counts']['bank']==0
        match=next(x for x in p['items'] if x['kind']=='allocation');reserved=copy.deepcopy(records);reserved['future-allocation']=(m.cycle.ALLOC,row('future-allocation',dict(invoice_id=match['left_id'],payment_id=match['right_id'],invoice_due_id=match['due_id'],allocated_on='2026-03-01',invoice_amount='1',payment_amount='1'),'co','fy'));assert m.analyze(reserved,'co',date.fromisoformat(DAY))['counts']['allocation']==0
        # Explicit write restrictions block the entire batch; no partial insert.
        a.put(adm+'/members/'+ids['editor']+'/write-policy',headers=H,json={'restricted':True,'families':{},'special':[]}).raise_for_status();commit(e,body,403)
        assert e.get(url).json()['revision']==p['revision']
        a.put(adm+'/members/'+ids['editor']+'/write-policy',headers=H,json={'restricted':False,'families':{},'special':[]}).raise_for_status()
        # Competing identical requests yield one success and one conflict.
        def race(_):return e.post(base+'/commit',headers=H,json=body)
        with ThreadPoolExecutor(2) as pool:responses=list(pool.map(race,range(2)))
        assert sorted(x.status_code for x in responses)==[200,409],[(x.status_code,x.text[:300]) for x in responses]
        result=next(x.json() for x in responses if x.status_code==200);assert len(result['created'])==2
        commit(e,body,409)
        after=read();assert after['counts']=={'allocation':0,'bank':0,'cheque':1},after
        cur=e.get(url).json();rows=cur['state']['rows'];assert len(rows[m.cycle.ALLOC])==len(rows[m.RECON])==1
        for f in (m.cycle.ALLOC,m.RECON):assert rows[f][0]['status']=='draft'
        # No automatic clearing or mutation of source records.
        assert rows[m.cycle.PAY][0]['values'].get('bank_transaction_id') in (None,'')
        report=e.get(url+'/business-cycle',params={'as_of':DAY}).json();sale=next(x for x in report['invoices'] if x['direction']=='sale');assert sale['open']=='1200.0000' and sale['reserved']=='1200.0000'
        for t,status in ((e,'submitted'),(a,'reviewed'),(a,'approved')):transition(t,status,[m.cycle.ALLOC,m.RECON])
        sale=next(x for x in e.get(url+'/business-cycle',params={'as_of':DAY}).json()['invoices'] if x['direction']=='sale');assert sale['open']=='0.0000',sale
        assert restore_copy(db,Path(td)/'restored.sqlite3')['status']=='verified_isolated_candidate'
        c._engine.dispose();c._engine=None
    print('PASS RC4: exact full allocation, bank ledger match, cheque date and leading zero, ambiguity, closed period, reserved capacity, role guards, atomic competing commits, approval, restoration.')

if __name__=='__main__':main()
