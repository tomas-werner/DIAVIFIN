"""Synthetic source format, permission checks and provenance; no real company data."""
import os,sys,tempfile,copy,json
from datetime import date
from decimal import Decimal
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi import HTTPException
from fastapi.testclient import TestClient
from backend.server import app
from backend.sage_intake import parse,MARKER
from backend import collaboration as c
from backend.accounting_review import analyze
from backend.restore_copy import restore_copy
from tests.test_records import row
from backend.write_access import catalog
H={'X-DIAVIFIN-Request':'workspace'};PW='Synthetic-rc11-only-1!'
TEXT='\n'.join(['11110000\t010126\tRAN\tR001\tCapital initial\t\t\t1000,00\t-1000,00','51410000\t010126\tRAN\tR001\tBanque initiale\t\t1000,00\t\t1000,00','51410000\t150226\tBQ\tF001\tRèglement\t\t200,1250\t\t1200,1250','71110000\t150226\tBQ\tF001\tVentes\t\t\t200,1250\t-200,1250','51410000\t160226\tBQ\tF002\tAjustement\t\t\t200,1250\t1000,00','71110000\t160226\tBQ\tF002\tAjustement\t\t200,1250\t\t'])
RAW=TEXT.encode('cp850')

def setup(td):
    db=Path(td)/'rc11.sqlite3';os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(db)
    ids={n:c.create_account('rc11-'+n,'Synthetic '+n,PW,n=='admin') for n in ('admin','editor','viewer','outside')};clients={}
    for n in ids:
        t=TestClient(app);t.post('/api/collab/login',headers=H,json={'login':'rc11-'+n,'password':PW}).raise_for_status();clients[n]=t
    a=clients['admin'];wid=a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Societe DEMO 2026'}).json()['id'];url='/api/collab/workspaces/'+wid;adm='/api/collab/admin/workspaces/'+wid
    for n in ('editor','viewer'):a.put(adm+'/members',headers=H,json={'user_id':ids[n],'role':'viewer' if n=='viewer' else 'editor'}).raise_for_status()
    s=c.empty_state();s['rows']={'core.company':[row('co',{'code':'DEMO','legal_name':'Société fictive','country_code':'MA','currency_code':'MAD','accounting_standard':'CGNC'})], 'core.fiscal_year':[row('fy',{'label':'2026','start_date':'2026-01-01','end_date':'2026-12-31'},'co')], 'core.period':[row('period',{'fiscal_year_id':'fy','label':'Janvier à février','period_type':'custom','start_date':'2026-01-01','end_date':'2026-02-28'},'co','fy'),row('wrong-period',{'fiscal_year_id':'fy','label':'Février','period_type':'month','start_date':'2026-02-01','end_date':'2026-02-28'},'co','fy')], 'accounting.account':[row('cash',{'code':'51410000','name':'Banque','account_class':'5','nature':'asset','active':True},'co')]}
    a.put(url,headers=H,json={'revision':0,'state':s}).raise_for_status()
    return db,ids,clients,wid,url,adm

def request(t,url,action='preview',raw=RAW,**kw):
    d={'period_id':'period','encoding':'cp850','opening_code':'RAN',**kw}
    return t.post(url+'/sage-intake/'+action,headers=H,files={'file':('synthetic.txt',raw,'text/plain')},data=d)

def pure_tests():
    s,r=parse(RAW,'cp850',date(2026,1,1),date(2026,2,28));assert s['eligible'] and s['lines']==6 and s['accounts']==3 and s['blank_reported_balance']==1
    assert s['totals']=={'opening_debit':'1000.0000','opening_credit':'1000.0000','movement_debit':'400.2500','movement_credit':'400.2500','closing_debit':'1000.0000','closing_credit':'1000.0000'}
    for txt,code in [(TEXT.replace('1200,1250','1200,1200'),'RUNNING_BALANCE'),(TEXT.replace('150226','310226'),'INVALID_DATE_OR_AMOUNT'),(TEXT.replace('150226','150326'),'DATE_SCOPE'),(TEXT.replace('1000,00\t\t1000,00','1000,00\t1,00\t1000,00'),'TWO_SIDES'),(TEXT.replace('010126\tRAN','020126\tRAN'),'OPENING_DATE'),(TEXT+'\n'+TEXT.split('\n')[0],'POTENTIAL_DUPLICATE'),(TEXT.replace('200,1250','200,12501'),'INVALID_DATE_OR_AMOUNT'),(TEXT.replace('RAN','AN'),'NO_OPENING_JOURNAL'),(TEXT.replace('200,1250\t\t','\t\t',1),'MISSING_BOTH_AMOUNTS')]:
        bad,_=parse(txt.encode('cp850'),'cp850',date(2026,1,1),date(2026,2,28));assert not bad['eligible'] and code in bad['blocking_counts'],(code,bad['blocking_counts'])
    # No source reference from another period may be silently assumed zero.
    assert not parse(RAW,'cp850',date(2026,2,1),date(2026,2,28))[0]['eligible']
    # Gross RAN entries may contain both sides at account level; net openings preserved.
    text='\n'.join(['1\t010126\tRAN\tP\tA\t\t100\t\t100','1\t010126\tRAN\tP\tB\t\t\t50\t50','2\t010126\tRAN\tP\tC\t\t\t50\t-50'])
    ss,rr=parse(text.encode(),'utf8',date(2026,1,1),date(2026,1,31));assert ss['eligible'] and rr[0]['opening_debit']=='50.0000' and rr[0]['opening_credit']=='0.0000' and ss['gross_opening_debit']=='100.0000'

def main():
    pure_tests()
    with tempfile.TemporaryDirectory() as td:
        db,ids,clients,wid,url,adm=setup(td);a,e,v,o=(clients[n] for n in ('admin','editor','viewer','outside'))
        assert o.get(url+'/sage-intake').status_code==404 and request(o,url).status_code==404 and request(v,url).status_code==403
        assert request(e,url,period_id='wrong-period').status_code==422
        assert request(e,url,raw=b'bad').json()['summary']['eligible'] is False
        p=request(e,url);p.raise_for_status();s=p.json()['summary'];assert s['eligible'] and s['missing_accounts']==['11110000','71110000'];assert len(p.json()['balance'])==3
        options=e.get(url+'/sage-intake').json();assert len(options['periods'])==1 and options['revision']==1
        args={'preview_id':s['preview_id'],'revision':str(s['workspace_revision']),'confirm_coverage':'true','confirm_opening':'true','provisional':'true'}
        assert request(e,url,'commit',**dict(args,confirm_coverage='false')).status_code==422
        assert request(e,url,'commit',**dict(args,provisional='false')).status_code==422
        assert request(e,url,'commit',raw=RAW+b'\n',**args).status_code==409
        family=catalog()[0]['accounting.account'];a.put(adm+'/members/'+ids['editor']+'/write-policy',headers=H,json={'restricted':True,'families':{},'special':[]}).raise_for_status();assert request(e,url).status_code==403 and request(e,url,'commit',**args).status_code==403
        a.put(adm+'/members/'+ids['editor']+'/write-policy',headers=H,json={'restricted':False,'families':{},'special':[]}).raise_for_status()
        ok=request(e,url,'commit',**args);ok.raise_for_status();out=ok.json();assert out['accounts']==3 and out['revision']==2
        assert request(e,url,'commit',**args).status_code==409
        assert request(e,url).json()['summary']['duplicate_import']
        converted=('\r\n'.join(TEXT.splitlines())+'\r\n\r\n').encode('utf-8')
        retry=request(e,url,raw=converted,encoding='utf8').json()['summary']
        assert retry['equivalent_export'] and retry['duplicate_import'] and not retry['eligible']
        assert retry['sha256']!=s['sha256'] and retry['journal_content_sha256']==s['journal_content_sha256']
        for detailed in ('true','false'):
            again=dict(args,preview_id=retry['preview_id'],revision='2',encoding='utf8',detailed=detailed,confirm_groups='true')
            assert request(e,url,'commit',raw=converted,**again).status_code==422
        assert a.get(url).json()['revision']==2
        state=a.get(url).json()['state'];assert len(state['rows']['accounting.account'])==3 and len(state['rows']['accounting.balance_line'])==3 and not state['imports'];assert all(r['status']=='draft' for r in state['rows']['accounting.balance_line'])
        result=analyze(state,out['snapshot_id']);assert result['balance_complete'] and all(Decimal(x)==0 for x in result['balance_gaps'].values()) and not result['journal_comparable']
        endpoint=url+'/sage-intake/receipts/'+out['batch_id'];receipt=a.get(endpoint);receipt.raise_for_status();d=receipt.json();assert d['matches_original'] and d['receipt']['engine']==MARKER and sum(len(x['source_lines']) for x in d['receipt']['lines_manifest'])==6
        assert v.get(endpoint).status_code==200 and o.get(endpoint).status_code==404
        # Generic route cannot fabricate or alter protected source receipt.
        cur=a.get(url).json();forged=copy.deepcopy(cur['state']);r=copy.deepcopy(forged['rows']['imports.batch'][0]);r['id']='fake-receipt';forged['rows']['imports.batch'].append(r);assert a.put(url,headers=H,json={'revision':cur['revision'],'state':forged}).status_code==403
        broken=copy.deepcopy(cur['state']);broken['rows']['imports.batch'][0]['values']['row_count']=999;assert a.put(url,headers=H,json={'revision':cur['revision'],'state':broken}).status_code==422
        edited=copy.deepcopy(cur['state']);edited['rows']['accounting.balance_line'][0]['values']['movement_debit']='1.0000';a.put(url,headers=H,json={'revision':cur['revision'],'state':edited}).raise_for_status();assert a.get(endpoint).json()['matches_original'] is False
        restored=restore_copy(db,Path(td)/'restored.sqlite3');assert restored['status']=='verified_isolated_candidate' and restored['records']>=10
        print('PASS RC11: strict source format, exact decimals, net RAN, atomic balance draft, permissions, duplicate/replay, immutable receipts, provenance and changed draft detection.')
if __name__=='__main__':
    main()
