"""Synthetic API and persistent receipt coverage for explicit commercial imports."""
import copy
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import collaboration as c
from backend.commercial_import import INVOICE_HEADER, PAYMENT_HEADER
from backend.import_center import PARTY_HEADER, verify_receipts
from backend.restore_copy import restore_copy
from tests.test_sage_intake_rc11 import setup, H
from tests.test_records import row

PARTIES = ';'.join(PARTY_HEADER)+'\nC001;Client Test;1;0;;\nF001;Fournisseur Test;0;1;;\n'
INVOICES = ';'.join(INVOICE_HEADER)+'\nsale;C001;F001;2026-02-10;2026-03-10;1200;1;Produit;2;400;0;0.2;\nsale;C001;F001;2026-02-10;2026-03-10;1200;2;Service;1;200;0;0.2;\npurchase;F001;A001;2026-02-11;2026-03-15;500;1;Achat;1;500;0;0;\n'
PAYMENTS = ';'.join(PAYMENT_HEADER)+'\nR001;C001;incoming;2026-02-15;cheque;BQ1;200;000012\nR002;F001;outgoing;2026-02-16;cash;CS1;100;\n'


def main():
    with tempfile.TemporaryDirectory() as td:
        db, ids, clients, wid, url, adm = setup(td)
        editor, admin, viewer, outside = (clients[n] for n in ('editor', 'admin', 'viewer', 'outside'))
        base = url+'/import-center'
        def state(): return editor.get(url).json()
        def post(action, body, status=200, client=editor):
            r=client.post(base+'/'+action, headers=H, json=body)
            assert r.status_code==status,(r.status_code,r.text[:900])
            return r.json()
        def body(kind, data):
            b=dict(revision=state()['revision'],kind=kind,year_id='fy',source_reference='Synthetic '+kind,csv_text=data)
            if kind!='parties':b['period_id']='wrong-period'
            return b
        def commit(b):
            p=post('preview', b)
            return post('commit',{**b,'preview_sha256':p['preview_sha256'],'confirm_source':True})
        cur=state();cur['state']['rows'].update({'treasury.bank_account':[row('bank',dict(code='BQ1',bank_name='Banque fictive',account_label='Courant',currency_code='MAD',account_id='cash',active=True),'co')],'treasury.cash_account':[row('register',dict(code='CS1',label='Caisse fictive',currency_code='MAD'),'co')]})
        editor.put(url,headers=H,json={'revision':cur['revision'],'state':cur['state']}).raise_for_status()
        commit(body('parties',PARTIES))
        b=body('invoices',INVOICES)
        post('preview',b,403,viewer);post('preview',b,404,outside)
        for data in (INVOICES.replace(';1200;',';1201;'),INVOICES.replace('2026-03-10','2026-02-01'),INVOICES.replace('sale;C001','sale;F001'),INVOICES.replace(';2;Service',';1;Service'),INVOICES.replace(';0;0.2;',';0;20;'),INVOICES.replace('2026-02-10','2026-01-10')):
            r=editor.post(base+'/preview',headers=H,json={**b,'csv_text':data});assert r.status_code in (409,422),r.text
        p=post('preview',b);assert p['counts']['create']==7
        out=commit(b);assert out['created']=={'operations.invoice':2,'operations.invoice_line':3,'operations.invoice_due':2},out
        post('preview',body('invoices',INVOICES),409)
        post('preview',body('invoices',INVOICES.replace('Produit','Produit modifie')),409)
        b=body('payments',PAYMENTS)
        post('preview',{**b,'csv_text':PAYMENTS.replace('BQ1','UNKNOWN')},422)
        post('preview',{**b,'csv_text':PAYMENTS.replace(';000012',';')},422)
        out2=commit(b);assert out2['created']=={'treasury.payment':2}
        post('preview',body('payments',PAYMENTS.replace('200;','300;')),409)
        s=state();rows=s['state']['rows'];inv={r['id']:r for r in rows['operations.invoice']}
        assert len(inv)==2 and all(r['values']['invoice_id'] in inv for r in rows['operations.invoice_line']+rows['operations.invoice_due'])
        assert all(r['status']=='draft' for f in ('operations.invoice','operations.invoice_line','operations.invoice_due','treasury.payment') for r in rows[f])
        assert rows['treasury.payment'][0]['values']['cheque_number']=='000012'
        assert rows['treasury.payment'][0]['values']['payment_state']=='pending'
        assert len(verify_receipts(c.record_map(s['state'])))==3
        report=editor.get(url+'/business-cycle',params={'as_of':'2026-03-20'});report.raise_for_status()
        assert not report.json()['issues'],report.json()['issues']
        assert all(r['open'] is None for r in report.json()['invoices'])
        # Approval retains the original workflow; pending payments never settle invoices.
        for client, status in ((editor,'submitted'),(admin,'reviewed'),(admin,'approved')):
            cur=state();changes=[]
            for form in ('operations.invoice','operations.invoice_line','operations.invoice_due','treasury.payment'):
                for rr in cur['state']['rows'][form]:
                    rr['status']=status;changes.append({'form_code':form,'record':rr,'expected_revision':cur['row_revisions'][rr['id']]})
            r=client.patch(url+'/records',headers=H,json={'base_revision':cur['revision'],'changes':changes});assert r.status_code==200,r.text[:900]
        report=editor.get(url+'/business-cycle',params={'as_of':'2026-03-20'}).json()
        assert not report['issues'] and sorted(r['open'] for r in report['invoices'])==['1200.0000','500.0000'],report
        assert restore_copy(db,Path(td)/'restored.sqlite3')['status']=='verified_isolated_candidate'
        c._engine.dispose();c._engine=None
    print('PASS RC3: 2 invoices, 3 details, 2 due dates, 2 pending payments; exact totals, references, replay prevention, approval and restored exposure.')

if __name__=='__main__':main()
