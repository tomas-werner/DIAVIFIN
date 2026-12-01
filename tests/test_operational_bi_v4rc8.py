"""Synthetic API regression: persisted imports, exact exports, stale and scoped access."""
import csv, io, json, sys, tempfile, zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import collaboration as c, operational_bi as ob
from tests.test_sage_distribution_v4 import RAW_CENTS, request, post
from tests.test_sage_intake_rc11 import setup, H
from tests.test_records import row
from tests.test_import_center_v4rc2 import BANK
from tests.test_commercial_import_v4rc3 import PARTIES, INVOICES, PAYMENTS
from tests.test_group_review_rc293 import fixture
BASE='/api/collab/operational-bi'


def populate(td):
    db,ids,cl,wid,url,adm=setup(td)
    e=cl['editor']
    def state():return e.get(url).json()
    p=request(e,url,raw=RAW_CENTS).json();post(e,url,RAW_CENTS,p)
    cur=state();cur['state']['rows'].update({'treasury.bank_account':[row('bank',dict(code='BQ1',bank_name='Banque fictive',account_label='Courant',currency_code='MAD',account_id='cash',active=True),'co')], 'treasury.cash_account':[row('register',dict(code='CS1',label='Caisse fictive',currency_code='MAD'),'co')]})
    e.put(url,headers=H,json={'revision':cur['revision'],'state':cur['state']}).raise_for_status()
    for kind,data,extra in [('parties',PARTIES,{}),('invoices',INVOICES,{'period_id':'wrong-period'}),('payments',PAYMENTS,{'period_id':'wrong-period'}),('bank',BANK,dict(period_id='wrong-period',bank_account_id='bank',start_date='2026-02-01',end_date='2026-02-28',opening_balance='1000',closing_balance='1140'))]:
        b=dict(revision=state()['revision'],kind=kind,year_id='fy',source_reference='Synthetic '+kind,csv_text=data,**extra)
        p=e.post(url+'/import-center/preview',headers=H,json=b);p.raise_for_status()
        e.post(url+'/import-center/commit',headers=H,json={**b,'preview_sha256':p.json()['preview_sha256'],'confirm_source':True}).raise_for_status()
    return db,ids,cl,wid,url,adm


def readzip(r):
    r.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        manifest=json.loads(z.read('manifest.json'));tables={}
        for name,fields in ob.SCHEMA.items():
            reader=csv.DictReader(io.StringIO(z.read(name+'.csv').decode('utf-8-sig')),delimiter=';')
            assert reader.fieldnames==['dataset_digest',*fields]
            tables[name]=list(reader)
            assert len(tables[name])==manifest['row_counts'][name]
            assert all(x['dataset_digest']==manifest['digest'] for x in tables[name])
        ob.validate(tables)
        return manifest,tables


def test_operational(td):
    db,ids,cl,wid,url,adm=populate(td);v,e,a,o=[cl[n] for n in ('viewer','editor','admin','outside')]
    def state():return e.get(url).json()
    def body():return {'selections':[dict(workspace_id=wid,revision=state()['revision'],year_id='fy')]}
    def report(q=None,client=v,code=200):
        r=client.post(BASE+'/report',headers=H,json=q or body());assert r.status_code==code,(r.status_code,r.text[:1200]);return r.json()
    assert v.get(BASE+'/workspaces/'+wid).json()['years'][0]['id']=='fy'
    assert o.get(BASE+'/workspaces').json()==[]
    q=body();r=report(q);assert report(q)['digest']==r['digest'];assert state()['revision']==q['selections'][0]['revision']
    manifest,t=readzip(v.post(BASE+'/export',headers=H,json={**q,'expected_digest':r['digest']}))
    assert r['row_counts']['Journal']==6 and not t['Balance'] and len(t['Factures'])==2 and len(t['Reglements'])==2 and len(t['TVA'])==3 and len(t['Banque'])==3 and len(t['Releves'])==1 and len(t['Imports'])==5, r
    assert all(x['status']=='draft' for x in t['Journal']) and all(x['open']=='' for x in t['Factures'])
    assert sum(float(x['vat']) for x in t['TVA'])==200 and all(x['control']=='PENDING_DOCUMENT' for x in t['TVA'])
    assert next(x for x in t['Banque'] if x['cheque_number'])['cheque_number']=='000012'
    assert any(x['reported_balance']=='1140.0000' for x in t['Banque'])
    assert t['Releves'][0]['balance_control']=='MATCH' and t['Releves'][0]['calculated_closing']=='1140.0000'
    assert len({x['line_key'] for x in t['Journal']})==6
    report(q,o,404);report({'selections':q['selections']*2},code=422)
    assert v.post(BASE+'/export',headers=H,json={**q,'expected_digest':'0'*64}).status_code==409
    for ent in e.get(url+'/accounting-ledger').json()['items']:
        for client,action in [(e,'submit'),(a,'review'),(a,'approve')]:
            client.post(url+'/accounting-ledger/entries/'+ent['id']+'/action',headers=H,json={'revision':state()['revision'],'action':action}).raise_for_status()
    for client,status in [(e,'submitted'),(a,'reviewed'),(a,'approved')]:
        cur=state();changes=[]
        for form in ('operations.invoice','operations.invoice_line','operations.invoice_due'):
            for rr in cur['state']['rows'][form]:
                rr['status']=status;changes.append(dict(form_code=form,record=rr,expected_revision=cur['row_revisions'][rr['id']]))
        client.patch(url+'/records',headers=H,json={'base_revision':cur['revision'],'changes':changes}).raise_for_status()
    report(q,code=409);assert v.post(BASE+'/export',headers=H,json={**q,'expected_digest':r['digest']}).status_code==409
    q=body();r=report(q);_,t=readzip(v.post(BASE+'/export',headers=H,json={**q,'expected_digest':r['digest']}))
    assert len(t['Balance'])==3 and all(x['status']=='approved' for x in t['Journal'])
    assert sorted(x['open'] for x in t['Factures'])==['1200.0000','500.0000'] and all(x['control']=='APPROVED_DOCUMENT' for x in t['TVA'])
    a.put(adm+'/members/'+ids['viewer']+'/read-policy',headers=H,json={'mode':'filtered','approved_only':True,'forms':{'accounting.journal_line':['debit']}}).raise_for_status()
    assert v.get(BASE+'/workspaces').json()==[];report(q,code=403)
    assert v.post(BASE+'/export',headers=H,json={**q,'expected_digest':r['digest']}).status_code==403
    c._engine.dispose();c._engine=None


def test_multi(td):
    db,ids,cl,wids,urls,req=fixture(td);v=cl['viewer'];a=cl['admin']
    selections=[dict(workspace_id=w,revision=a.get(u).json()['revision'],year_id='fy',receipt_id=s['receipt_id']) for w,u,s in zip(wids,urls,req['members'])]
    q={'selections':selections};r=v.post(BASE+'/report',headers=H,json=q);r.raise_for_status();d=r.json()
    assert len(d['summary'])==2 and d['row_counts']['Indicateurs']>0 and d['row_counts']['Etats']==86
    assert v.post(BASE+'/report',headers=H,json={'selections':selections[::-1]}).json()['digest']==d['digest']
    _,t=readzip(v.post(BASE+'/export',headers=H,json={**q,'expected_digest':d['digest']}))
    assert len({s['source_id'] for s in t['Sources']})==2
    assert {r['value'] for r in t['Indicateurs'] if r['code']=='CA'}=={'1100.0000','1000.0000'}, [r for r in t['Indicateurs'] if r['code']=='CA']
    assert any(s['workspace_label'].startswith("'=") for s in t['Sources'])
    c._engine.dispose();c._engine=None

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as td:test_operational(td)
    with tempfile.TemporaryDirectory() as td:test_multi(td)
    print('PASS V4 RC8: imported journal, balance, invoices, payments, VAT, bank and receipts; approved versus pending; exact CSV, cross-dossier keys, stale/revoked denial and analytical sources.')
