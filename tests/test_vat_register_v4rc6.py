"""Synthetic persistent commercial imports and read-only VAT register."""
import csv
import copy
import io
from pathlib import Path
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import collaboration as c, vat_register as vr
from tests.test_commercial_import_v4rc3 import PARTIES, INVOICES
from tests.test_sage_intake_rc11 import setup, H
from tests.test_vat_reconciliation_rc317 import setup as fiscal_setup


def test_import(td):
    db, ids, clients, wid, url, adm = setup(td)
    editor, admin, viewer, outside = (clients[n] for n in ('editor', 'admin', 'viewer', 'outside'))
    def state(): return editor.get(url).json()
    def commit(kind, text):
        body = dict(revision=state()['revision'], kind=kind, year_id='fy', source_reference='Synthetic '+kind, csv_text=text)
        if kind != 'parties': body['period_id'] = 'wrong-period'
        preview = editor.post(url+'/import-center/preview', headers=H, json=body); preview.raise_for_status()
        result = editor.post(url+'/import-center/commit', headers=H, json={**body, 'preview_sha256':preview.json()['preview_sha256'], 'confirm_source':True})
        result.raise_for_status(); return result.json()
    def request(**kw): return {**dict(revision=state()['revision'],year_id='fy',start='2026-02-01',end='2026-02-28'),**kw}
    path = url+'/accounting-reference/vat-register'
    def run(client=viewer, code=200, **kw):
        r = client.post(path,headers=H,json=request(**kw)); assert r.status_code==code,(r.status_code,r.text[:800]);return r.json()
    empty=run(); assert not empty['documents'] and not empty['totals']
    commit('parties',PARTIES)
    # Explicit 0% purchase line and two 20% sale lines; amounts are source facts only.
    receipt=commit('invoices',INVOICES.replace('F001;2026-02-10','=F001;2026-02-10'))
    before=state()['revision'];r=run();assert state()['revision']==before
    assert r['counts']=={'PENDING_DOCUMENT':2} and len(r['lines'])==3 and not r['tax_return_eligible']
    sale=next(x for x in r['documents'] if x['direction']=='sale')
    assert sale['vat']=='200.0000' and sale['net']=='1000.0000' and sale['gross']=='1200.0000'
    assert sale['source_batch_id']==receipt['id'] and sale['source_reference']=='Synthetic invoices'
    assert next(x for x in r['documents'] if x['direction']=='purchase')['vat']=='0.0000'
    assert all(x['control']=='PENDING_DOCUMENT' for x in r['totals'])
    old={**request(),'expected_digest':r['sha256'],'dataset':'documents'}
    exp=viewer.post(path+'-export',headers=H,json=old);exp.raise_for_status()
    rows=list(csv.DictReader(io.StringIO(exp.text.lstrip('\ufeff')),delimiter=';'))
    assert len(rows)==2 and any(x['number']=="'=F001" for x in rows)
    run(outside,404);run(code=409,revision=before-1);run(code=422,start='2025-12-01');run(code=422,year_id='unknown')
    assert not run(start='2026-03-01',end='2026-03-31')['documents']
    for client, status in ((editor,'submitted'),(admin,'reviewed'),(admin,'approved')):
        current=state();changes=[]
        for form in ('operations.invoice','operations.invoice_line','operations.invoice_due'):
            for row in current['state']['rows'][form]:
                row['status']=status;changes.append({'form_code':form,'record':row,'expected_revision':current['row_revisions'][row['id']]})
        response=client.patch(url+'/records',headers=H,json={'base_revision':current['revision'],'changes':changes});response.raise_for_status()
    r=run();assert r['counts']=={'APPROVED_DOCUMENT':2} and all(x['control']=='APPROVED_DOCUMENT' for x in r['totals'])
    assert viewer.post(path+'-export',headers=H,json=old).status_code==409
    assert viewer.post(path+'-export',headers=H,json={**request(),'expected_digest':'0'*64,'dataset':'lines'}).status_code==409
    # Direct unit checks of malformed and foreign rows; no cross-company leak or zero substitution.
    rec=c.record_map(state()['state']); iid=sale['invoice_id']
    foreign=copy.deepcopy(rec[iid][1]);foreign.update(id='foreign-invoice',company='other-company');rec['foreign-invoice']=(vr.cycle.INV,foreign)
    assert 'foreign-invoice' not in {x['invoice_id'] for x in vr.report(rec,'co',vr.Request(**request()))['documents']}
    rec[iid][1]['values']['invoice_date']='invalid'
    pure=vr.report(rec,'co',vr.Request(**request()));blocked=next(x for x in pure['documents'] if x['invoice_id']==iid)
    assert blocked['control']=='BLOCKED' and blocked['vat'] is None
    c._engine.dispose();c._engine=None


def test_reconcile(td):
    db,ids,clients,wid,url,adm,accounts,journals,pid,req,post,propose,approve,rev=fiscal_setup(td)
    for iid in ('inv-a','inv-b','inv-c','cn','inv-tax-buy','cn-tax'):propose(iid)
    v=clients['viewer']; q=dict(revision=rev(),year_id='fy',start='2026-02-01',end='2026-02-28')
    r=v.post(url+'/accounting-reference/vat-register',headers=H,json=q);r.raise_for_status();r=r.json()
    assert r['counts']=={'APPROVED_DOCUMENT':6},r
    credit=next(x for x in r['documents'] if x['invoice_id']=='cn-tax');assert credit['vat']=='-20.0000'
    actual=post(url+'/accounting-reference/vat-reconciliation',req(),v)
    for t in r['totals']:
        assert t['vat']==next(x['document_vat'] for x in actual['totals'] if x['direction']==t['direction'])
    assert actual['documentary_match'] and not actual['tax_return_eligible']
    c._engine.dispose();c._engine=None


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as td:test_import(td)
    with tempfile.TemporaryDirectory() as td:test_reconcile(td)
    print('PASS V4 RC6: imported invoices auto-populate documentary register; pending/approved separation, exact signed VAT, export, revision, scope, and existing ledger reconciliation.')
