"""Synthetic V4 integration: real persisted rows, exact provenance, no reexport.
SQLite pilot only; no native Sage, Neon, Cloudinary or PostgreSQL claim.
"""
import copy, sys, tempfile
from pathlib import Path
from decimal import Decimal
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_sage_intake_rc11 import setup, request, RAW, H
from tests.test_records import row
from backend.statement_builder import BUCKETS
from backend.restore_copy import restore_copy
from backend import collaboration as c
from backend.sage_intake import verify_journal_receipts
from backend.write_access import catalog

RAW_CENTS=RAW.replace(b'200,1250',b'200,1200').replace(b'1200,1250',b'1200,1200')
RAW_SALE=('11110000\t010126\tRAN\tR001\tCapital\t\t\t1000\t-1000\n'
          '51410000\t010126\tRAN\tR001\tBanque\t\t1000\t\t1000\n'
          '51410000\t150226\tBQ\tP001\tVente\tL1\t200\t\t1200\n'
          '71110000\t150226\tBQ\tP001\tVente\tL1\t\t200\t-200').encode('cp850')

def args(p,**kw):
    s=p['summary'];return {'preview_id':s['preview_id'],'revision':s['workspace_revision'],'confirm_coverage':'true','confirm_opening':'true','provisional':'true','detailed':'true','confirm_groups':'true',**kw}

def post(client,url,raw,p,expected=200,**kw):
    r=request(client,url,'commit',raw=raw,**args(p,**kw));assert r.status_code==expected,(r.status_code,r.text[:500]);return r.json()

def prep_mapping(e,a,url):
    d=e.get(url).json();s=d['state'];s['rows']['accounting.account'] += [row('cap',{'code':'11110000','name':'Capital','account_class':'1','nature':'equity','active':True},'co'),row('sale',{'code':'71110000','name':'Vente','account_class':'7','nature':'income','active':True},'co')]
    s['rows']['accounting.mapping_rule']=[row('map-'+aid,{'account_id':aid,'statement_type':BUCKETS[b][1],'line_code':b,'sign_multiplier':BUCKETS[b][3],'allocation_ratio':'1','mapping_version':1,'valid_from':'2026-01-01','valid_until':'2026-12-31','source_type':'manual'},'co') for aid,b in [('cash','CASH_A'),('cap','EQUITY_BASE'),('sale','MERCH_SALES')]]
    e.put(url,headers=H,json={'revision':d['revision'],'state':s}).raise_for_status()
    for client,stage in [(e,'submitted'),(a,'reviewed'),(a,'approved')]:
        d=client.get(url).json();s=d['state']
        for x in s['rows']['accounting.mapping_rule']:x['status']=stage
        client.put(url,headers=H,json={'revision':d['revision'],'state':s}).raise_for_status()

def main():
    with tempfile.TemporaryDirectory() as td:
        db,ids,cl,wid,url,adm=setup(td);e=cl['editor'];a=cl['admin'];v=cl['viewer'];o=cl['outside']
        p=request(e,url,raw=RAW).json();assert p['summary']['eligible'] and not p['distribution']['eligible'];assert 'JOURNAL_PRECISION' in {x['code'] for x in p['distribution']['issues']};post(e,url,RAW,p,422)
        p=request(e,url,raw=RAW_CENTS).json();assert p['distribution']['eligible'] and p['distribution']['entries']==3
        # A late group rejection must still be counted after 100 line errors.
        from backend.sage_distribution import plan
        from backend.sage_intake import parse
        from datetime import date
        lines = []
        parse(RAW_CENTS,'cp850',date(2026,1,1),date(2026,2,28),detail=lines)
        state=e.get(url).json()['state']
        clean,_=plan(state,p['summary'],p['balance'],lines)
        assert clean['issue_counts']=={} and clean['omitted_issue_count']==0
        invalid = [dict(lines[0],piece='',source_line=i) for i in range(1,106)]
        blocked,_=plan(state,p['summary'],p['balance'],invalid)
        assert not blocked['eligible'] and len(blocked['issues'])==100
        assert blocked['issue_counts']=={'GROUP_FIELDS':105,'UNBALANCED_GROUP':1}
        assert blocked['omitted_issue_count']==6
        post(e,url,RAW_CENTS,p,422,confirm_groups='false')
        # Initial balance-only receipt as produced by earlier versions.
        old=post(e,url,RAW_CENTS,p,detailed='false');assert old['balance_created'] and old['journal_entries']==0
        p=request(e,url,raw=RAW_CENTS).json();assert p['summary']['duplicate_import'] and p['distribution']['eligible'] and p['distribution']['recovery_batch_id']==old['batch_id']
        post(e,url,RAW_CENTS,p,422,provisional='false')
        # Withholding journal creation privileges rolls the whole transaction back.
        fam=catalog()[0];allowed={fam[code]:['create','edit'] for code in ('imports.batch','accounting.account','accounting.balance_snapshot','accounting.balance_line')}
        if fam['accounting.journal_entry'] not in allowed:
            a.put(adm+'/members/'+ids['editor']+'/write-policy',headers=H,json={'restricted':True,'families':allowed,'special':['imports']}).raise_for_status();post(e,url,RAW_CENTS,p,403);assert e.get(url).json()['revision']==p['summary']['workspace_revision']
            a.put(adm+'/members/'+ids['editor']+'/write-policy',headers=H,json={'restricted':False,'families':{},'special':[]}).raise_for_status()
        result=post(e,url,RAW_CENTS,p,auto_statements='true',confirm_preclosing='true');assert result['snapshot_id']==old['snapshot_id'] and not result['balance_created'] and result['journal_entries']==3 and result['journal_lines']==6 and result['statements']['status']=='blocked'
        s=e.get(url).json()['state'];assert len(s['rows']['accounting.balance_snapshot'])==1 and len(s['rows']['accounting.balance_line'])==3
        assert len(s['rows']['accounting.journal'])==2 and len(s['rows']['accounting.journal_entry'])==3 and len(s['rows']['accounting.journal_line'])==6
        verify_journal_receipts(c.record_map(s))
        bad=copy.deepcopy(s);bad['rows']['accounting.journal_line'][0]['values']['label']='falsified'
        try:verify_journal_receipts(c.record_map(bad));raise AssertionError('tampering accepted')
        except Exception as ex:assert getattr(ex,'status_code',None)==422
        p2=request(e,url,raw=RAW_CENTS).json();assert not p2['distribution']['eligible'];post(e,url,RAW_CENTS,p2,422)
        assert o.get(url+'/sage-intake/receipts/'+result['batch_id']).status_code==404
        receipt=v.get(url+'/sage-intake/receipts/'+result['batch_id']).json();assert receipt['matches_original'] and len(receipt['journal'])==3
        base=url+'/accounting-ledger';j=e.get(base).json();assert j['total']==3 and j['posted_count']==0 and e.get(base+'?view=ledger').json()['total']==0
        # No automatic posting; independent workflow and subsequent ledger/balance views.
        for ent in j['items']:
            for client,action in [(e,'submit'),(a,'review'),(a,'approve')]:
                client.post(base+'/entries/'+ent['id']+'/action',headers=H,json={'revision':client.get(url).json()['revision'],'action':action}).raise_for_status()
        assert e.get(base+'?view=ledger').json()['total']==6
        b=e.get(base+'?view=balance').json();assert b['total']==3 and sum(Decimal(x['closing_debit']) for x in b['items'])==Decimal('1000')
        assert e.get(url+'/sage-exchange').json()['candidate_count']==0
        y=next(y for y in e.get(url+'/sage-exchange/supervision').json()['years'] if y['id']=='fy')
        assert y['sage_imported']==3 and y['exportable']==0 and y['approved']==3
        assert e.get(url+'/accounting-review',params={'snapshot_id':old['snapshot_id']}).json()['posted_entries']==3
        assert restore_copy(db,Path(td)/'restored.sqlite3')['status']=='verified_isolated_candidate'
    c._engine.dispose();c._engine=None
    with tempfile.TemporaryDirectory() as td:
        db,ids,cl,wid,url,adm=setup(td);e=cl['editor'];a=cl['admin'];prep_mapping(e,a,url)
        p=request(e,url,raw=RAW_SALE).json();result=post(e,url,RAW_SALE,p,auto_statements='true',confirm_preclosing='true')
        st=result['statements'];assert st['status']=='created' and st['lines']==43
        s=e.get(url).json()['state'];assert len(s['rows']['accounting.statement_line'])==43
        assert len(s['rows']['accounting.journal_entry'])==2 and len(s['rows']['accounting.journal_line'])==4
        r=e.get(url+'/financial-analysis/report',params={'receipt_id':st['receipt_id']});r.raise_for_status();metrics={x['code']:x for x in r.json()['rows']};assert r.json()['source']['balance_snapshot_id']==result['snapshot_id']
        assert any(Decimal(str(x['value']))==200 for x in metrics.values() if x.get('value') is not None)
        assert not any(code in s['rows'] for code in ('operations.invoice','treasury.payment','treasury.bank_transaction'))
        print('PASS V4: 3 entries/6 lines recovery, no duplicate balance or posting; review/approval, ledger, balance, no reexport, receipt integrity and restore; second import generated 43 analytical rows and financial analysis.')
if __name__=='__main__':main()
