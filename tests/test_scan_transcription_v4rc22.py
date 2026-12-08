"""Synthetic raster PDF, actual OCR then reviewed CSV + encrypted archive."""
import base64, json, os, sys, tempfile
from pathlib import Path
from unittest.mock import patch
import fitz
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import collaboration as c, scan_transcription as scans
from backend.archive_key import init_key
from backend.restore_copy import restore_copy
from tests.test_advanced_import_v4rc18 import seed_accounts, pdf_file
from tests.test_import_center_v4rc2 import setup
from tests.test_records import H


def raster():
    with fitz.open() as text:
        p=text.new_page(width=600,height=250)
        for i,line in enumerate(('RELEVE BANCAIRE FICTIF','Date operation 01/02/2026','Cheque 000012 Debit 50.00','Solde 950.00')):
            p.insert_text((32,40+i*40),line,fontsize=19)
        pix=p.get_pixmap(matrix=fitz.Matrix(2,2),alpha=False)
        with fitz.open() as scanned:
            p=scanned.new_page(width=600,height=250);p.insert_image(p.rect,pixmap=pix)
            return scanned.tobytes(deflate=True)


def main():
    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {'DIAVIFIN_ARCHIVE_KEY_FILE':str(Path(td)/'key'),'DIAVIFIN_CLOUD_MIRROR':'0'}):
        init_key();db,ids,clients,wid,url,adm=setup(td);e=clients['editor'];seed_accounts(e,url);base=url+'/import-center'
        raw=raster();src={'filename':'scan.pdf','content_b64':base64.b64encode(raw).decode()}
        def post(path,b,status=200,client=e):
            r=client.post(base+'/'+path,headers=H,json=b);assert r.status_code==status,(path,r.status_code,r.text[:600]);return r.json()
        req={**src,'kind':'bank'}
        post('source/scan',req,403,clients['viewer']);post('source/scan',req,404,clients['outside'])
        post('source/scan',{**req,'last_page':2},422)
        post('source/scan',{**req,'content_b64':base64.b64encode(pdf_file()).decode()},422)
        result=post('source/scan',req)
        assert len(result['pages'])==1 and 'RELEVE' in result['pages'][0]['text'].upper() and '000012' in result['pages'][0]['text'],result
        assert result['manual_transcription_required'] and not result['automatic_amounts']
        csv_text='operation_date;value_date;original_label;bank_reference;cheque_number;debit;credit;reported_balance;party_code\n2026-02-01;;Cheque fictif;B001;000012;50;0;950;\n'
        body=dict(kind='bank',revision=e.get(url).json()['revision'],year_id='fy',source_reference='Scan fictif',csv_text=csv_text,source_file={**src,'mapping':{},'archive':True,'reviewed_scan':True},period_id='wrong-period',bank_account_id='bank',start_date='2026-02-01',end_date='2026-02-28',opening_balance='1000',closing_balance='950')
        post('preview',{**body,'source_file':{**body['source_file'],'archive':False}},422)
        post('preview',{**body,'closing_balance':'951'},422)
        post('preview',{**body,'source_file':{**body['source_file'],'mapping':{'debit':1}}},422)
        pre=post('preview',body);assert pre['source_file']['mode']=='reviewed_scan_transcription'
        args={**body,'preview_sha256':pre['preview_sha256'],'confirm_source':True}
        post('commit',{**args,'csv_text':csv_text.replace('000012','000013')},409)
        out=post('commit',args);assert out['created']=={'treasury.bank_statement':1,'treasury.bank_transaction':1}
        rec=e.get(base+'/receipts/'+out['id']).json()['receipt'];assert rec['source_file']['reviewed_csv']==csv_text
        assert e.get(url+'/vault/'+out['vault_document_id']+'/download').content==raw
        # No OCR engine call during backup restoration, even if OCR is removed.
        with patch.object(scans,'extract',side_effect=AssertionError('OCR rerun')):
            report=restore_copy(db,Path(td)/'restored.sqlite3');assert report['documents_verified']==1
        try:scans.validate_proof({**rec['source_file'],'reviewed_csv':csv_text.replace('000012','000013')},rec['source_sha256']);raise AssertionError('Changed transcription accepted')
        except ValueError:pass
        c._engine.dispose();c._engine=None
        print('PASS RC22: actual scanned PDF OCR, human CSV, original archive, preserved cheque zeros, exact historical replay without OCR, refused changed source/rights/range/amounts.')

if __name__=='__main__':main()
