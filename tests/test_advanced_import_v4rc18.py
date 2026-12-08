"""Synthetic multipage bank import, restoration and conservative partial allocations."""
import base64
import copy
import os
import sys
import tempfile
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import fitz
from fastapi import HTTPException
from backend import collaboration as c, matching as m, source_formats as sf
from backend.archive_key import init_key
from backend.restore_copy import restore_copy
from tests.test_records import row
from tests.test_sage_intake_rc11 import setup,H
from tests.test_commercial_import_v4rc3 import PARTIES,INVOICES,PAYMENTS
from tests.test_matching_v4rc4 import DAY

MAPPING={'operation_date':1,'value_date':2,'original_label':3,'bank_reference':4,'cheque_number':5,'debit':6,'credit':7,'reported_balance':8}
HEADER=['Date','Valeur','Libelle','Reference','Cheque','Debit','Credit','Solde']
MOVEMENTS=[['01/02/2026','02/02/2026','Cheque fictif','B001','000012','50','0','950'],['03/02/2026','','Virement fictif','B002','','0','200','1150'],['04/02/2026','','Frais fictifs','B003','','10','0','1140']]


def pdf_file(mode='normal'):
    d=fitz.open()
    for i, movements in enumerate([MOVEMENTS[:2], MOVEMENTS[2:]]):
        p=d.new_page(width=820,height=350)
        if i and mode=='blank':continue
        header=HEADER.copy()
        if i and mode=='different':header[5],header[6]=header[6],header[5]
        if i and mode=='duplicate':movements=[MOVEMENTS[0]]
        if i and mode=='repeated':movements=[HEADER]+movements
        cols=[20,110,200,380,465,535,605,675,755]
        vals=[header]+movements;rows=[30+27*j for j in range(len(vals)+1)]
        for x in cols:p.draw_line((x,rows[0]),(x,rows[-1]),color=(0,0,0))
        for y in rows:p.draw_line((cols[0],y),(cols[-1],y),color=(0,0,0))
        for j,line in enumerate(vals):
            for k,v in enumerate(line):p.insert_text((cols[k]+4,rows[j]+17),v,fontsize=10)
    raw=d.tobytes();d.close();return raw


def source(mode='normal',**kw):
    return dict(filename='banque.pdf',content_b64=base64.b64encode(pdf_file(mode)).decode(),page=1,last_page=2,**kw)


def seed_accounts(e,url):
    s=e.get(url).json();s['state']['rows'].update({'treasury.bank_account':[row('bank',dict(code='BQ1',bank_name='Banque fictive',account_label='Courant',currency_code='MAD',account_id='cash',active=True),'co')],'treasury.cash_account':[row('register',dict(code='CS1',label='Caisse fictive',currency_code='MAD'),'co')]})
    e.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status()


def pdf_test(td):
    os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(Path(td)/'key');init_key()
    db,ids,clients,wid,url,adm=setup(td);e=clients['editor'];seed_accounts(e,url);base=url+'/import-center'
    def post(path,b,expected=200,client=e):
        r=client.post(base+'/'+path,headers=H,json=b);assert r.status_code==expected,(path,r.status_code,r.text[:600]);return r.json()
    src=source();ins=post('source/inspect',{**src,'kind':'bank'})
    assert ins['selected_rows']==3 and ins['suggested_mapping']==MAPPING and ins['source']['last_page']==2,ins
    assert [r['selected_rows'] for r in ins['source']['page_rows']]==[2,1]
    assert sf.suggest_mapping(['Date','Date operation','Libelle'],list(MAPPING),'bank')=={'original_label':3}
    for mode in ('blank','different','repeated'):
        post('source/inspect',{**source(mode),'kind':'bank'},422)
    for args in ({'last_page':3},{'last_row':2},{'page':2,'last_page':1}):
        post('source/inspect',{**src,**args,'kind':'bank'},422)
    post('source/inspect',{**src,'kind':'bank'},403,clients['viewer'])
    post('source/inspect',{**src,'kind':'bank'},404,clients['outside'])
    src.update(mapping=MAPPING,archive=True)
    conv=post('source/convert',{**src,'kind':'bank'});assert conv['row_count']==3 and '000012' in conv['csv_text']
    req=dict(kind='bank',revision=e.get(url).json()['revision'],year_id='fy',source_reference='Releve 2 pages fictif',csv_text=conv['csv_text'],source_file=src,period_id='wrong-period',bank_account_id='bank',start_date='2026-02-01',end_date='2026-02-28',opening_balance='1000',closing_balance='1140')
    post('preview',{**req,'closing_balance':'1139'},422)
    post('preview',{**req,'source_file':{**src,'last_page':1}},409)
    duplicate={**source('duplicate'), 'mapping':MAPPING, 'archive':True};dup=post('source/convert',{**duplicate,'kind':'bank'})
    r=e.post(base+'/preview',headers=H,json={**req,'source_file':duplicate,'csv_text':dup['csv_text']});assert r.status_code in (409,422),r.text
    p=post('preview',req);out=post('commit',{**req,'preview_sha256':p['preview_sha256'],'confirm_source':True});assert out['created']=={'treasury.bank_statement':1,'treasury.bank_transaction':3}
    rec=e.get(base+'/receipts/'+out['id']).json()['receipt'];assert rec['source_file']['page_rows']==ins['source']['page_rows']
    assert e.get(url+'/vault/'+out['vault_document_id']+'/download').content==base64.b64decode(src['content_b64'])
    assert restore_copy(db,Path(td)/'restored.sqlite3')['documents_verified']==1
    c._engine.dispose();c._engine=None;os.environ.pop('DIAVIFIN_ARCHIVE_KEY_FILE',None)
    print('PASS RC18 PDF: 2 pages, 3 persisted bank rows, 1000 -> 1140, exact aliases, rejected headers/ranges/duplicates, encrypted receipt and restore.')


def partial_scenario(td):
    db,ids,clients,wid,url,adm=setup(td);a,e=clients['admin'],clients['editor'];seed_accounts(e,url)
    def state():return e.get(url).json()
    def seed(kind,text):
        b=dict(revision=state()['revision'],kind=kind,year_id='fy',source_reference='Fictive '+kind,csv_text=text)
        if kind!='parties':b['period_id']='wrong-period'
        p=e.post(url+'/import-center/preview',headers=H,json=b);p.raise_for_status();r=e.post(url+'/import-center/commit',headers=H,json={**b,'preview_sha256':p.json()['preview_sha256'],'confirm_source':True});r.raise_for_status()
    seed('parties',PARTIES);seed('invoices',INVOICES);seed('payments',PAYMENTS+'R003;C001;incoming;2026-02-17;transfer;BQ1;300;\n')
    cur=state();pays=cur['state']['rows']['treasury.payment']
    for p in pays:
        if p['values']['direction']=='incoming':p['values'].update(payment_state='cleared',cleared_on='2026-02-20')
    e.put(url,headers=H,json={'revision':cur['revision'],'state':cur['state']}).raise_for_status()
    def transition(client,status,forms):
        cur=state();changes=[]
        for form in forms:
            for rr in cur['state']['rows'].get(form,[]):
                if rr['status']==status:continue
                rr['status']=status;changes.append({'form_code':form,'record':rr,'expected_revision':cur['row_revisions'][rr['id']]})
        r=client.patch(url+'/records',headers=H,json={'base_revision':cur['revision'],'changes':changes});r.raise_for_status()
    forms=['operations.invoice','operations.invoice_line','operations.invoice_due','treasury.payment']
    for t,status in ((e,'submitted'),(a,'reviewed'),(a,'approved')):transition(t,status,forms)
    return db,ids,clients,wid,url,adm,transition


def partial_test(td):
    db,ids,clients,wid,url,adm,transition=partial_scenario(td);a,e=clients['admin'],clients['editor'];base=url+'/matching'
    def preview(partial=True):
        r=e.get(base,params={'as_of':DAY,'include_partial':str(partial).lower()});r.raise_for_status();return r.json()
    p=preview();assert preview(False)['counts']['allocation']==0
    items=[x for x in p['items'] if x['kind']=='allocation'];assert len(items)==2 and {x['amount'] for x in items}=={'200.0000','300.0000'} and len({x['left_id'] for x in items})==1,p
    rec=c.record_map(e.get(url).json()['state']);day=date.fromisoformat(DAY)
    over=copy.deepcopy(rec);over[items[0]['right_id']][1]['values']['amount']='1100';assert m.analyze(over,'co',day,True)['counts']['allocation']==0
    amb=copy.deepcopy(rec);orig=amb[items[0]['left_id']][1];other=copy.deepcopy(orig);other['id']='other-invoice';other['values']['invoice_number']='F-OTHER';amb[other['id']]=(m.cycle.INV,other)
    for rid,(code,r) in list(amb.items()):
        if code in (m.cycle.LINE,m.cycle.DUE) and r['values'].get('invoice_id')==orig['id']:
            child=copy.deepcopy(r);child['id']='other-'+rid;child['values']['invoice_id']=other['id'];amb[child['id']]=(code,child)
    assert m.analyze(amb,'co',day,True)['counts']['allocation']==0
    args=dict(revision=p['revision'],as_of=DAY,ids=[x['id'] for x in items],include_partial=True)
    assert e.post(base+'/commit',headers=H,json={**args,'include_partial':False}).status_code==409
    assert clients['viewer'].post(base+'/commit',headers=H,json=args).status_code==403
    r=e.post(base+'/commit',headers=H,json=args);r.raise_for_status();assert len(r.json()['created'])==2
    assert e.post(base+'/commit',headers=H,json=args).status_code==409 and preview()['counts']['allocation']==0
    def invoice():return next(x for x in e.get(url+'/business-cycle',params={'as_of':DAY}).json()['invoices'] if x['direction']=='sale')
    assert invoice()['open']=='1200.0000' and invoice()['reserved']=='500.0000'
    for t,status in ((e,'submitted'),(a,'reviewed'),(a,'approved')):transition(t,status,[m.cycle.ALLOC])
    assert invoice()['open']=='700.0000' and invoice()['reserved']=='0.0000'
    later=c.record_map(e.get(url).json()['state'])
    nextpay=copy.deepcopy(later[items[0]['right_id']][1]);nextpay['id']='new-payment';nextpay['values'].update(payment_reference='R004',amount='700',cheque_number='000099');later[nextpay['id']]=(m.cycle.PAY,nextpay)
    rest=[x for x in m.analyze(later,'co',day,True)['items'] if x['kind']=='allocation']
    assert len(rest)==1 and rest[0]['amount']=='700.0000',rest
    # An approved allocation after the cutoff reserves capacity and prevents proposals.
    future=copy.deepcopy(later)
    for code,r in future.values():
        if code==m.cycle.ALLOC:r['values']['allocated_on']='2026-02-26'
    assert m.analyze(future,'co',day,True)['counts']['allocation']==0
    assert restore_copy(db,Path(td)/'restored.sqlite3')['status']=='verified_isolated_candidate'
    c._engine.dispose();c._engine=None
    print('PASS RC18 partial/grouped: 200 + 300 against 1200, 700 after approval, ambiguity/overpayment/stale/rights refused, restore.')

if __name__=='__main__':
    for test in (pdf_test,partial_test):
        with tempfile.TemporaryDirectory() as td:test(td)
