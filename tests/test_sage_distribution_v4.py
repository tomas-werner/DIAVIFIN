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


def large_export(sizes):
    """Balanced synthetic Sage groups with exact per-account running balances."""
    lines = []
    balance = 0
    for index, size in enumerate(sizes):
        date, journal = ('010126', 'RAN') if index == 0 else ('150226', 'BQ')
        key = f'{date}\t{journal}\tP{index:04d}'
        for line in range(size - 1):
            balance += 1
            lines.append(f'5141000000\t{key}\tBanque {line}\t\t1,00\t\t{balance},00')
        lines.append(f'1111000000\t{key}\tCapital\t\t\t{size-1},00\t-{balance},00')
    return '\n'.join(lines).encode('cp850')


def large_intake():
    from backend.sage_distribution import MAX_DETAIL_LINES
    with tempfile.TemporaryDirectory() as td:
        db, _, clients, _, url, _ = setup(td)
        editor = clients['editor']
        before = editor.get(url).raise_for_status().json()
        def preview(sizes):
            raw = large_export(sizes)
            info = request(editor, url, raw=raw).raise_for_status().json()
            assert info['summary']['eligible']
            return raw, info

        # A long export and a single oversize entry require different remedies.
        for sizes, reason in (([100]*99+[101], 'DETAIL_LIMIT'),
                              ([4001], 'GROUP_SIZE_LIMIT'),
                              ([2]*1001, 'ENTRY_LIMIT')):
            raw, info = preview(sizes)
            d = info['distribution']
            assert not d['eligible'] and d['issue_counts'] == {reason: 1}, d['issue_counts']
            post(editor, url, raw, info, 422)
        assert editor.get(url).raise_for_status().json() == before
        _, valid = preview([3254,769,769,717])
        assert valid['distribution']['eligible'] and valid['distribution']['lines'] == 5509
        raw, info = preview([4000,3254,769,769,769,439])
        assert info['distribution']['eligible'] and MAX_DETAIL_LINES == 10000
        assert info['distribution']['max_detail_lines'] == MAX_DETAIL_LINES
        out = post(editor, url, raw, info)
        assert out['journal_lines'] == 10000 and out['journal_entries'] == 6
        assert out['revision'] == before['revision'] + 1
        post(editor, url, raw, info, 409)
        again = request(editor, url, raw=raw).raise_for_status().json()
        assert not again['distribution']['eligible'] and again['summary']['duplicate_import']
        post(editor, url, raw, again, 422)
        latest = editor.get(url).raise_for_status().json()
        rows = latest['state']['rows']
        entries = rows['accounting.journal_entry']
        assert latest['revision'] == out['revision'] and len(rows['imports.batch']) == 1
        assert len(entries) == 6 and all(e['status']=='draft' for e in entries)
        assert sorted(n for e in entries for n in e['sage_source']['source_lines']) == list(range(1,10001))
        assert len(rows['accounting.journal_line']) == 10000
        assert sorted(len(e['sage_source']['source_lines']) for e in entries) == [439,769,769,769,3254,4000]
        journal = editor.get(url+'/accounting-ledger').raise_for_status().json()
        assert journal['posted_count']==0 and journal['total']==6
        first = next(x for x in journal['items'] if len(x['lines'])==4000)
        assert first['lines'][0]['counterparties']=='1111000000'
        assert first['lines'][-1]['counterparties']=='5141000000'
        verify_journal_receipts(c.record_map(latest['state']))
        assert restore_copy(db, Path(td)/'large.sqlite3')['status']=='verified_isolated_candidate'
    c.engine().dispose()
    c._engine = None
    print('PASS Sage: 5509 preview, 10000 exact persisted lines, no duplicate, isolated restore, limit refusals')



def large_reversal():
    """Large imports remain one piece. Only their exact reversals may be large."""
    from backend.accounting_ledger import EntryInput, SageEntryInput
    from pydantic import ValidationError
    with tempfile.TemporaryDirectory() as td:
        db, _, clients, _, url, _ = setup(td)
        editor, admin = clients['editor'], clients['admin']
        raw = large_export([769])
        info = request(editor, url, raw=raw).raise_for_status().json()
        result = post(editor, url, raw, info)
        base = url+'/accounting-ledger'
        journal = editor.get(base).raise_for_status().json()
        entry, = journal['items']
        fields = dict(revision=result['revision'], year_id='fy', period_id='period',
                      journal_id=entry['journal_id'], accounting_date='2026-01-01',
                      entry_number='REV-01', piece_reference='REV-01', label='Reversal')
        manual = dict(fields, lines=[{k:line[k] for k in ('account_id','debit','credit','label')}
                                     for line in entry['lines']])
        assert len(SageEntryInput(**manual).lines) == 769
        try:
            EntryInput(**manual)
        except ValidationError as exc:
            assert exc.errors()[0]['type']=='too_long'
        else:
            raise AssertionError('Manual entry limit lost')
        assert editor.post(base+'/entries',headers=H,json=manual).status_code==422
        def promote(item,rev):
            for who,action in [(editor,'submit'),(admin,'review'),(admin,'approve')]:
                rev = who.post(base+'/entries/'+item+'/action', headers=H,
                               json=dict(revision=rev,action=action)).raise_for_status().json()['revision']
            return rev
        fields['revision'] = promote(entry['id'],result['revision'])
        reversed_entry = editor.post(base+'/entries/'+entry['id']+'/reverse',headers=H,json=fields).raise_for_status().json()
        promote(reversed_entry['id'],reversed_entry['revision'])
        report = editor.get(base).raise_for_status().json()
        assert report['posted_count']==2 and report['total_debit']==report['total_credit']=='1536.0000'
        original = next(t for t in report['items'] if t['id']==entry['id'])
        reverse = next(t for t in report['items'] if t['id']==reversed_entry['id'])
        assert reverse['reversal_of']==original['id'] and len(reverse['lines'])==769
        assert [(x['account_id'],x['debit'],x['credit']) for x in original['lines']] == [
               (x['account_id'],x['credit'],x['debit']) for x in reverse['lines']]
        assert restore_copy(db,Path(td)/'reversal.sqlite3')['status']=='verified_isolated_candidate'
    c.engine().dispose()
    c._engine=None
    print('PASS controlled Sage reversal and manual entry limit')


def spaced_journals():
    from backend.accounting_ledger import valid_journal_code
    assert valid_journal_code('B 12345678901234')
    for invalid in [None, '', ' BQ', 'BQ ', 'BQ  1', 'B\tQ', 'BQ/1', 'B 123456789012345', 'BQ\u00a01']:
        assert not valid_journal_code(invalid)
    with tempfile.TemporaryDirectory() as td:
        db,_,clients,_,url,_ = setup(td)
        editor = clients['editor']
        before = editor.get(url).json()
        for code in (b'BQ  1', b'BQ/1', b'B 123456789012345'):
            invalid = RAW_CENTS.replace(b'\tBQ\t', b'\t'+code+b'\t')
            preview = request(editor,url,raw=invalid).raise_for_status().json()
            assert preview['distribution']['issue_counts']=={'GROUP_FIELDS':4}
            post(editor,url,invalid,preview,422)
            assert editor.get(url).json()==before
        raw = RAW_CENTS.replace(b'\tBQ\tF001',b'\tBQ 1\tF001').replace(b'\tBQ\tF002',b'\tBQ1\tF002')
        preview = request(editor,url,raw=raw).raise_for_status().json()
        assert preview['distribution']['eligible']
        result = post(editor,url,raw,preview)
        state = editor.get(url).json()['state']
        verify_journal_receipts(c.record_map(state))
        codes = {j['id']:j['values']['code'] for j in state['rows']['accounting.journal']}
        actual = {e['values']['piece_reference']:codes[e['values']['journal_id']]
                  for e in state['rows']['accounting.journal_entry']}
        assert actual=={'F001':'BQ 1','F002':'BQ1','R001':'RAN'}
        assert result['journal_entries']==3
        assert restore_copy(db,Path(td)/'spaced.sqlite3')['status']=='verified_isolated_candidate'
    c.engine().dispose()
    c._engine=None
    print('PASS distinct spaced Sage journals, no rewriting or partial writes')


def main():
    spaced_journals()
    large_reversal()
    large_intake()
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
        # No fictitious group for the 105 missing references. A real single
        # line group still has to be counted after the detail cap.
        invalid.append(dict(lines[0],source_line=106))
        blocked,groups=plan(state,p['summary'],p['balance'],invalid)
        assert len(groups)==blocked['entries']==1
        from backend.sage_distribution import diagnose
        detail=diagnose(invalid)
        assert detail['counts']==dict(missing_piece_lines=105,imbalanced_groups=1,
            single_account_groups=1,single_line_groups=1)
        assert detail['omitted_missing_piece_lines']==5 and detail['group_preview'][0]['source_lines']==[106]
        assert diagnose([dict(lines[0],piece=str(i)) for i in range(105)])['omitted_anomalous_groups']==5
        assert not blocked['eligible'] and len(blocked['issues'])==100
        assert blocked['issue_counts']=={'GROUP_FIELDS':105,'UNBALANCED_GROUP':1}
        assert blocked['omitted_issue_count']==6
        post(e,url,RAW_CENTS,p,422,confirm_groups='false')
        # The file balances as a whole. Two missing references, two opposite
        # gaps and a balanced single-account group must remain independent.
        raw=(b'1111000000\t010126\tRAN\t\tTest\t\t\t100\t-100\n'
             b'5141000000\t010126\tRAN\t\tTest\t\t100\t\t100\n'
             b'5141000000\t020126\tBQ 1\t001\tTest\t\t1,0001\t\t101,0001\n'
             b'7111000000\t020126\tBQ1\t001\tTest\t\t\t1,0001\t-1,0001\n'
             b'5141000000\t030126\tBQ 1\t001\tTest\t\t5\t\t106,0001\n'
             b'5141000000\t030126\tBQ 1\t001\tTest\t\t\t5\t101,0001')
        initial=e.get(url).json()
        result=request(e,url,raw=raw).raise_for_status().json()
        g=result['distribution']['group_diagnostic']
        assert result['summary']['eligible'] and not result['distribution']['eligible']
        assert g['counts']==dict(missing_piece_lines=2,imbalanced_groups=2,
                                  single_account_groups=3,single_line_groups=2)
        assert g['referenced_groups']==g['anomalous_referenced_groups']==3
        assert [(x['journal'],x['gap']) for x in g['group_preview']]==[
            ('BQ 1','1.0001'),('BQ1','-1.0001'),('BQ 1','0.0000')]
        assert g['group_preview'][2]['source_lines']==[5,6]
        assert all(set(x)=={'date','journal','source_line'} for x in g['missing_piece_preview'])
        assert request(v,url,raw=raw).status_code==403 and request(o,url,raw=raw).status_code==404
        import csv, io, zipfile
        def export(actor, data, preview, status=200):
            scope = preview['summary']
            r=request(actor,url,'diagnostic-export',raw=data,
                      preview_id=scope['preview_id'],revision=scope['workspace_revision'])
            assert r.status_code==status,(r.status_code,r.content[:100])
            if status==200:
                assert r.headers.get('cache-control')=='no-store'
                with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                    return {name:list(csv.DictReader(io.StringIO(z.read(name+'.csv').decode('utf-8-sig')),delimiter=';'))
                            for name in ('Source','Groupes','Lignes','Controles')}
        files=export(e,raw,result)
        assert [x['gap'] for x in files['Groupes']]==['1.0001','-1.0001','0.0000']
        assert len(files['Lignes'])==6 and len(files['Controles'])==0
        assert [x['group_id'] for x in files['Lignes']]==['','','1','2','3','3']
        assert files['Source'][0]['source_sha256']==result['summary']['sha256']
        export(v,raw,result,403);export(o,raw,result,404);export(e,raw+b'\n',result,409)
        many=raw+b'\n'+b''.join(
            f'7111000000\t040126\tBQ\t=X{n}\tSynthetic\t\t\t1\t\n'.encode() for n in range(110))
        digest=request(e,url,raw=many).raise_for_status().json()
        assert digest['distribution']['group_diagnostic']['omitted_anomalous_groups']==13
        all_rows=export(e,many,digest)
        assert len(all_rows['Groupes'])==113 and len(all_rows['Lignes'])==116
        assert all_rows['Lignes'][-1]['piece']=="'=X109"
        assert len(all_rows['Controles'])==sum(digest['summary']['blocking_counts'].values())>100
        post(e,url,raw,result,422)
        assert e.get(url).json()==initial
        print('PASS Sage diagnostic, exact gaps, split references, no mutation or unauthorized preview')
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
