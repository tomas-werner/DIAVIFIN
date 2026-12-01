"""End-to-end synthetic XLSX/PDF conversion, receipt and encrypted archive."""
import base64
import hashlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datetime import datetime
from openpyxl import Workbook
import fitz
from tests.test_sage_intake_rc11 import setup,H
from tests.test_records import row
from backend import collaboration as c
from backend.archive_key import init_key
from backend.restore_copy import restore_copy
from backend.source_formats import MAX_FILE


def xlsx(formula=False):
    w=Workbook();s=w.active;s.title='Tiers';s.append(['Export fictif']);s.append(['Raison sociale','Code','Client','Fournisseur','ICE']);s.append(['Client A','C007',True,False,1234]);s['E3'].number_format='000000000000000';s.append(['Fournisseur B','F008',False,True,None]);
    if formula:s['A3']='=1+1'
    b=io.BytesIO();w.save(b);return b.getvalue()


def pdf_table():
    d=fitz.open();p=d.new_page(width=820,height=350)
    cols=[20,110,200,380,465,535,605,675,755]
    rows=[30,57,84,111]
    values=[['Date','Valeur','Libelle','Reference','Cheque','Debit','Credit','Solde'],['01/02/2026','02/02/2026','Cheque fictif','B001','000012','50','0','950'],['03/02/2026','','Virement fictif','B002','','0','200','1150']]
    for x in cols:p.draw_line((x,rows[0]),(x,rows[-1]),color=(0,0,0))
    for y in rows:p.draw_line((cols[0],y),(cols[-1],y),color=(0,0,0))
    for i,line in enumerate(values):
        for j,v in enumerate(line):p.insert_text((cols[j]+4,rows[i]+17),v,fontsize=10)
    raw=d.tobytes();d.close();return raw


def selection(raw,name,**kw):return dict(filename=name,content_b64=base64.b64encode(raw).decode(),**kw)


def main():
    with tempfile.TemporaryDirectory() as td:
        old_key=os.environ.get('DIAVIFIN_ARCHIVE_KEY_FILE')
        os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(Path(td)/'key');init_key()
        db,ids,clients,wid,url,adm=setup(td);editor,viewer,outside=(clients[n] for n in ('editor','viewer','outside'));base=url+'/import-center'
        def post(path,body,status=200,who=editor):
            r=who.post(base+'/'+path,headers=H,json=body);assert r.status_code==status,(path,r.status_code,r.text[:500]);return r.json()
        raw=xlsx();mapping=dict(code=2,legal_name=1,is_customer=3,is_supplier=4,ice=5)
        src=selection(raw,'tiers.xlsx',sheet='Tiers',header_row=2)
        inspect=post('source/inspect',{**src,'kind':'parties'});assert inspect['columns'][1]=='Code' and inspect['selected_rows']==2
        post('source/inspect',{**src,'kind':'parties'},403,viewer);post('source/inspect',{**src,'kind':'parties'},404,outside)
        src.update(mapping=mapping,archive=True)
        conv=post('source/convert',{**src,'kind':'parties'});assert '000000000001234' in conv['csv_text'] and conv['row_count']==2
        post('source/convert',{**src,'mapping':{**mapping,'legal_name':2},'kind':'parties'},422)
        post('source/convert',{**src,'content_b64':base64.b64encode(xlsx(True)).decode(),'kind':'parties'},422)
        request=dict(kind='parties',revision=editor.get(url).json()['revision'],year_id='fy',source_reference='Export tiers',csv_text=conv['csv_text'],source_file=src)
        post('preview',{**request,'csv_text':conv['csv_text'].replace('Client A','Client modifie')},409)
        preview=post('preview',request);assert preview['source_file']['raw_sha256']==hashlib.sha256(raw).hexdigest()
        # With an unavailable archive key, neither business records nor receipt may commit.
        key=Path(os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']);keybytes=key.read_bytes();key.unlink()
        args={**request,'preview_sha256':preview['preview_sha256'],'confirm_source':True}
        post('commit',args,503);assert editor.get(url).json()['revision']==request['revision']
        key.write_bytes(keybytes);key.chmod(0o600)
        out=post('commit',args);assert out['created']=={'operations.party':2}
        receipt=editor.get(base+'/receipts/'+out['id']).json()['receipt'];assert receipt['source_file']['vault_document_id']==out['vault_document_id'] and 'content_b64' not in json.dumps(receipt)
        assert editor.get(url+'/vault/'+out['vault_document_id']+'/download').content==raw
        assert editor.get(url+'/vault').json()['rows'][0]['media_type']=='application/octet-stream'
        assert outside.get(url+'/vault/'+out['vault_document_id']+'/download').status_code==404
        s=editor.get(url).json();s['state']['rows']['treasury.bank_account']=[row('bank',{'code':'BQ1','bank_name':'Banque fictive','account_label':'Courant','currency_code':'MAD','account_id':'cash','active':True},'co')];editor.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status()
        p_raw=pdf_table();p_src=selection(p_raw,'banque.pdf',mapping={'operation_date':1,'value_date':2,'original_label':3,'bank_reference':4,'cheque_number':5,'debit':6,'credit':7,'reported_balance':8},archive=True)
        p_conv=post('source/convert',{**p_src,'kind':'bank'});assert '2026-02-01;2026-02-02;Cheque fictif;B001;000012' in p_conv['csv_text'],p_conv
        post('source/convert',{**p_src,'kind':'parties'},422)
        p_req=dict(kind='bank',revision=editor.get(url).json()['revision'],year_id='fy',source_reference='Releve PDF',csv_text=p_conv['csv_text'],source_file=p_src,period_id='wrong-period',bank_account_id='bank',start_date='2026-02-01',end_date='2026-02-28',opening_balance='1000',closing_balance='1150')
        post('preview',{**p_req,'closing_balance':'1149'},422)
        pv=post('preview',p_req);res=post('commit',{**p_req,'preview_sha256':pv['preview_sha256'],'confirm_source':True});assert res['created']=={'treasury.bank_statement':1,'treasury.bank_transaction':2}
        st=editor.get(url).json()['state'];assert st['rows']['treasury.bank_transaction'][0]['values']['cheque_number']=='000012'
        assert editor.get(url+'/vault/'+res['vault_document_id']+'/download').content==p_raw
        report=restore_copy(db,Path(td)/'restored.sqlite3');assert report['documents_verified']==2
        c._engine.dispose();c._engine=None
        if old_key is None:os.environ.pop('DIAVIFIN_ARCHIVE_KEY_FILE',None)
        else:os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=old_key
    print('PASS RC7: XLSX mapping, leading zeros, formula and rights rejection, atomic encrypted original, structured PDF bank movements, receipt verification and isolated restore.')


if __name__=='__main__':main()
