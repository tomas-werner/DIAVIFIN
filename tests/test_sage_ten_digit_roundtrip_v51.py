"""Synthetic, local Sage exchange rehearsal; no native Sage access."""
import csv
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from decimal import Decimal

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from backend import collaboration as c, sage_exchange as sx, sage_supervision as ss
from backend.server import app
from tests.test_records import H, row


def main(output=None):
    checks = []
    def check(name, value):
        assert value, name
        checks.append(name)
    with tempfile.TemporaryDirectory() as td:
        os.environ['DIAVIFIN_RECIPE_NO_DOTENV'] = '1'
        os.environ['DIAVIFIN_DB_MODE'] = 'sqlite'
        os.environ['DIAVIFIN_CLOUD_MIRROR'] = '0'
        os.environ['DIAVIFIN_DATABASE_URL'] = 'sqlite:///' + str(Path(td)/'isolated.sqlite3')
        assert c.engine().dialect.name == 'sqlite'
        clients = {}; ids = {}
        password = 'Synthetic-recipe-only-1!'
        for role in ('admin','editor','viewer','outside'):
            ids[role] = c.create_account('sage51-'+role, role, password, role=='admin')
            client = TestClient(app)
            client.post('/api/collab/login', headers=H, json={'login':'sage51-'+role,'password':password}).raise_for_status()
            clients[role] = client
        a,e,v,o = [clients[k] for k in ('admin','editor','viewer','outside')]
        res = a.post('/api/collab/admin/workspaces', headers=H, json={'label':'SAGE synthetic 10-digit rehearsal'}).raise_for_status().json()
        wid = res['id']; url = '/api/collab/workspaces/'+wid; adm = '/api/collab/admin/workspaces/'+wid
        for role in ('editor','viewer'):
            a.put(adm+'/members', headers=H, json={'user_id':ids[role],'role':role}).raise_for_status()
        def rr(i, values, year=''):
            return row(i, values, 'co', year)
        state = c.empty_state(); state['rows'] = {
            'core.company':[row('co',dict(code='SYN51',legal_name='Synthetic Sage company',currency_code='MAD',country_code='MA',accounting_standard='CGNC'))],
            'core.fiscal_year':[rr('fy',dict(label='2027',start_date='2027-01-01',end_date='2027-12-31'))],
            'core.period':[rr('jan',dict(fiscal_year_id='fy',period_type='month',label='Jan',start_date='2027-01-01',end_date='2027-01-31'),'fy')],
            'accounting.account':[rr('receivable',dict(code='3421000000',name='Synthetic customer',account_class='3',nature='asset',active=True,auxiliary_type='customer')),
                                  rr('sales',dict(code='7111000000',name='Synthetic sale',account_class='7',nature='income',active=True))],
            'operations.party':[rr('customer',dict(code='0000000001',legal_name='Synthetic customer',account_id='receivable',is_customer=True,is_supplier=False))],
            'accounting.journal':[rr('vt',dict(code='VT',name='Synthetic sales',journal_type='sale'))]}
        a.put(url,headers=H,json={'revision':0,'state':state}).raise_for_status()
        def current(): return a.get(url).raise_for_status().json()
        def rev(): return current()['revision']
        def post(who,path,body,status=200):
            r=who.post(url+path,headers=H,json=body)
            assert r.status_code==status,(path,r.status_code,r.text[:1000])
            return r.json()
        p=dict(revision=rev(),general_length=10,party_length=10,source_reference='Synthetic reference only')
        preview=post(a,'/account-code-policy/preview',p)
        check('ten_digit_policy_compatible',preview['can_activate'])
        receipt=post(a,'/account-code-policy/activate',dict(p,preview_digest=preview['digest'],confirm=True))
        check('ten_digit_policy_activated',receipt['policy']['general_length']==receipt['policy']['party_length']==10)
        ledger='/accounting-ledger'; exchange='/sage-exchange'
        request=dict(revision=rev(),year_id='fy',period_id='jan',journal_id='vt',accounting_date='2027-01-15',piece_date='2027-01-15',piece_reference='SYN-001',entry_number='SYN-001',label='Synthetic sale',lines=[dict(account_id='receivable',label='Receivable',debit='1234.56',credit='0',auxiliary_code='0000000001'),dict(account_id='sales',label='Sale',debit='0',credit='1234.56')])
        for aux in ('','1','0000000002'):
            bad=copy.deepcopy(request);bad['lines'][0]['auxiliary_code']=aux
            post(e,ledger+'/entries',bad,422)
            check('invalid_auxiliary_'+(aux or 'missing')+'_atomic',rev()==request['revision'])
        eid=post(e,ledger+'/entries',request)['id']
        check('draft_not_exportable',e.get(url+exchange).json()['candidate_count']==0)
        for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
            post(who,ledger+'/entries/'+eid+'/action',dict(revision=rev(),action=action))
        body=dict(revision=rev(),year_id='fy',target_dossier='SAGE-FICTIF-51',mapping_reference='Synthetic plan only',entry_ids=[eid],accounts=[dict(source_id='receivable',external_code='3421000000'),dict(source_id='sales',external_code='7111000000')],journals=[dict(source_id='vt',external_code='VT')],confirm_checked_no_duplicate=True,confirm_same_auxiliary_codes=True)
        bad=copy.deepcopy(body);bad['accounts'][0]['external_code']='3421';post(e,exchange+'/preview',bad,422)
        post(e,exchange+'/preview',dict(body,confirm_same_auxiliary_codes=False),422)
        check('mapping_policy_rejections_atomic',rev()==body['revision'])
        package=post(e,exchange+'/preview',body)
        check('mapping_and_auxiliary_attestation',package['auxiliary_mapping']['pairs']==[['0000000001','3421000000']] and package['auxiliary_mapping']['confirmed'])
        saved=post(e,exchange+'/packages',dict(body,preview_sha256=package['sha256']));pid=saved['id']
        check('not_automatically_transmitted',saved['official_posting'] is False)
        path=url+exchange+'/packages/'+pid
        doc=e.get(path).raise_for_status().json();book_raw=e.get(path,params={'format':'xlsx'}).raise_for_status().content
        check('sealed_package_exact',doc['sha256']==sx.digest({k:z for k,z in doc.items() if k not in ('sha256','package_id')}))
        wb=load_workbook(io.BytesIO(book_raw),data_only=False);sheet=wb['Ecritures'];cols={cell.value:cell.column for cell in sheet[1]}
        check('xlsx_account_and_party_preserved',sheet.cell(2,cols['account']).value=='3421000000' and sheet.cell(2,cols['account']).data_type=='s' and sheet.cell(2,cols['auxiliary_code']).value=='0000000001' and sheet.cell(2,cols['auxiliary_code']).data_type=='s')
        check('xlsx_exact_amount',sheet.cell(2,cols['debit']).value==package['lines'][0]['debit'] and Decimal(sheet.cell(2,cols['debit']).value)==Decimal('1234.56') and sheet.cell(2,cols['debit']).data_type=='s');wb.close()
        check('reserved_entry_not_exportable',e.get(url+exchange).json()['candidate_count']==0)
        check('outside_access_denied',o.get(path).status_code==404 and v.get(path).status_code==403)
        ret=[{**{k:x[k] for k in ('source_line_id',*ss.RETURN_FIELDS)},'external_entry_id':'SYN-EXT-00001','external_line_id':'900719925474099'+str(i)} for i,x in enumerate(package['lines'],3)]
        def csv_text(rows):
            buf=io.StringIO(newline='');w=csv.DictWriter(buf,fieldnames=ss.RETURN_COLUMNS,delimiter=';');w.writeheader();w.writerows(rows);return buf.getvalue()
        scope=dict(revision=rev(),package_id=pid,package_sha256=package['sha256'])
        retpath=exchange+'/return-file-preview';commitpath=exchange+'/return-file-reconcile'
        for field,value in [('account','3421'),('auxiliary_code','1'),('debit','1234.55'),('piece_date','2027-01-16'),('source_line_id','other'),('external_line_id',ret[1]['external_line_id'])]:
            bad=copy.deepcopy(ret);bad[0][field]=value
            diag=post(a,retpath,dict(scope,file_text=csv_text(bad)))
            check('return_mismatch_'+field,not diag['ready_for_independent_attestation'] and rev()==scope['revision'])
        text=csv_text(ret);post(e,retpath,dict(scope,file_text=text),403)
        diag=post(a,retpath,dict(scope,file_text=text));check('neutral_return_ready',diag['ready_for_independent_attestation'] and diag['text_sha256']==hashlib.sha256(text.encode()).hexdigest())
        ack=dict(scope,file_text=text,preview_sha256=diag['preview_sha256'],evidence_reference='Synthetic independent return simulation',confirm_independent_return=True)
        post(a,commitpath,dict(ack,preview_sha256='0'*64),409)
        check('stale_return_refused',rev()==scope['revision'])
        result=post(a,commitpath,ack)
        check('independent_reconciliation_not_posting',result['official_posting'] is False)
        check('no_reexport',e.get(url+exchange).json()['candidate_count']==0)
        check('unchanged_posted_count',a.get(url+ledger).json()['posted_count']==1)
        check('exact_debit_credit',sum(Decimal(x['debit']) for x in package['lines'])==sum(Decimal(x['credit']) for x in package['lines'])==Decimal('1234.56'))
        report=dict(status='PASS',checks=checks,check_count=len(checks),scope='synthetic local SQLite; neutral exchange only',native_sage_executed=False,production_authorized=False)
        if output:
            output.mkdir(parents=True,exist_ok=True)
            (output/'package.json').write_text(json.dumps(doc,ensure_ascii=False,indent=2),encoding='utf-8')
            (output/'package.xlsx').write_bytes(book_raw)
            (output/'retour-fictif.csv').write_text(text,encoding='utf-8')
            (output/'result.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        c._engine.dispose(); c._engine=None
        print(json.dumps(report))

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path);args=p.parse_args();main(args.output)
