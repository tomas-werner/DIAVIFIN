"""Synthetic API test: neutral exchange monitoring; no Sage network or posting."""
import copy, sys, tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_closing_review_rc274 import setup_closing
from tests.test_business_integration_rc7 import H, grant
from backend import sage_supervision as ss, sage_exchange as sx


def main():
    with tempfile.TemporaryDirectory() as td:
        db,ids,clients,wid,url,adm,acs,add,approve,post,update,state,rev=setup_closing(td)
        a,e,v,o=[clients[k] for k in ('admin','editor','viewer','outside')]; base=url+'/sage-exchange'
        def supervision(client=a):
            r=client.get(base+'/supervision');r.raise_for_status();return r.json()
        def balance(**kw):
            fields=ss.FIELDS
            def line(code,vals):return {'external_code':code,**dict(zip(fields,vals))}
            return {**dict(revision=rev(),year_id='fy',period_id='period',target_dossier='SAGE-FICTIF',
                mapping_reference='Mapping fictif',evidence_reference='Extraction indépendante fictive',confirm_independent=True,confirm_coverage=True,
                accounts=[dict(source_id=acs['5141'],external_code='BQ001'),dict(source_id=acs['7111'],external_code='VENTE001')],
                lines=[line('BQ001',['0','0','1000','0','1000','0']),line('VENTE001',['0','0','0','1000','0','1000'])]),**kw}
        def preview(b=None,client=a,status=200):return post(client,base+'/balance-preview',b or balance(),status)
        assert o.get(base+'/supervision').status_code==404 and v.get(base+'/supervision').status_code==403
        assert a.post(base+'/balance-preview',json=balance()).status_code==403
        s=supervision(e);y=next(y for y in s['years'] if y['id']=='fy');assert y['approved']==y['unreserved']==1 and not s['lots'] and not s['native_connector_active']
        oldrev=rev();r=preview();assert r['match_on_declared_scope'] and r['posted_not_attested_in_sage']==1 and not r['saved'] and rev()==oldrev
        assert r['sha256']==sx.digest({k:v for k,v in r.items() if k!='sha256'})
        assert r['rows'][0]['state']=='match' and r['local_totals']['movement_debit']=='1000.00'
        preview(client=e,status=403);preview(client=v,status=403);preview(client=o,status=404)
        preview(balance(revision=oldrev-1),status=409)
        assert not preview(balance(confirm_coverage=False))['match_on_declared_scope']
        assert all(x['state']!='match' for x in preview(balance(accounts=[]))['rows'])
        assert 'missing_external' in {x['state'] for x in preview(balance(lines=balance()['lines'][:1]))['rows']}
        wrong=balance();wrong['lines'][0]['movement_debit']='990';wrong['lines'][0]['closing_debit']='990';p=preview(wrong);assert not p['match_on_declared_scope'] and 'external_balance_unbalanced' in p['blockers']
        assert any(x['difference'] and x['difference']['movement_debit']=='10.00' for x in p['rows'])
        wrong=balance();wrong['lines'][0]['closing_debit']='999';preview(wrong,status=422)
        wrong=balance();wrong['lines'].append(copy.deepcopy(wrong['lines'][0]));preview(wrong,status=409)
        wrong=balance();wrong['accounts'][1]['external_code']='BQ001';preview(wrong,status=409)
        wrong=balance();wrong['lines'][0]['movement_debit']=1000;preview(wrong,status=422)
        # Exact byte digest, independent return, strict ten-digit CSV and both exports.
        from base64 import b64encode
        from hashlib import sha256
        import csv, io, zipfile
        from openpyxl import load_workbook
        header = ';'.join(s['balance_csv_columns'])+'\r\n'
        first = '0000005141;0;0;1000,00;0;1000;0\r\n'
        second = '0000007111;0;0;0;1000.00;0;1000\r\n'
        raw = ('\ufeff'+header+first+second).encode()
        def encoded(data):
            return b64encode(data).decode('ascii')
        scope = balance()
        del scope['lines']
        scope['accounts'][0]['external_code']='0000005141'
        scope['accounts'][1]['external_code']='0000007111'
        scope['evidence_reference']='=Synthetic only'
        file_req = dict(scope,csv_base64=encoded(raw))
        file_report = preview(file_req)
        assert file_report['file_sha256']==sha256(raw).hexdigest()
        assert file_report['match_on_declared_scope'] and not file_report['identical_pairs']
        assert file_report['sha256']==sx.digest({k:v for k,v in file_report.items() if k!='sha256'})
        assert not preview(dict(file_req,accounts=[],confirm_identical_codes=True))['match_on_declared_scope']
        assert not preview(dict(file_req,csv_base64=encoded((header+first).encode())))['match_on_declared_scope']
        for bad in (b'\xff',b'',raw.replace(b'1000,00',b''),raw.replace(b'1000,00',b'1000,001'),
                    raw.replace(b'0000005141',b'5141'),raw.replace(b'compte',b'ouverture_credit'),
                    raw.replace(b'1000,00',b'=1000'),raw.replace(b'1000,00',b'1 000,00'),
                    raw.replace(b'1000,00',b'1000e0'),raw.replace(b'1000,00',b'1000;0')):
            preview(dict(file_req,csv_base64=encoded(bad)),status=422)
        preview(dict(file_req,csv_base64='***'),status=422)
        preview(dict(file_req,lines=balance()['lines']),status=422)
        preview(dict(file_req,csv_base64=encoded(raw+first.encode())),status=409)
        preview(file_req,client=o,status=404)
        preview(file_req,client=v,status=403)
        preview(file_req,client=e,status=403)
        path=base+'/balance-export'
        export_req = dict(selection=file_req,report_sha256=file_report['sha256'],format='xlsx')
        post(a,path,dict(export_req,report_sha256='0'*64),409)
        post(a,path,dict(export_req,selection=dict(file_req,csv_base64=encoded(raw[3:]))),409)
        post(e,path,export_req,403)
        post(o,path,export_req,404)
        output=a.post(path,headers=H,json=export_req)
        assert output.status_code==200 and output.headers['cache-control']=='no-store'
        book=load_workbook(io.BytesIO(output.content))
        assert not any(c.data_type=='f' for sh in book for row in sh for c in row)
        cols,*data=book['Balance'].values
        assert {line[cols.index('external_code')] for line in data}=={'0000005141','0000007111'}
        assert {line[cols.index('difference_movement_debit_exact')] for line in data}=={'0.00'}
        with zipfile.ZipFile(io.BytesIO(a.post(path,headers=H,json=dict(export_req,format='csv')).content)) as z:
            csvrows=list(csv.DictReader(io.StringIO(z.read('Balance.csv').decode('utf-8-sig')),delimiter=';'))
            assert {r['external_code'] for r in csvrows}=={'0000005141','0000007111'}
            assert "'=Synthetic only" in z.read('Source.csv').decode('utf-8-sig')
        assert rev()==oldrev
        # Prepare an existing lot, no new write path in Cloud5.
        cand=e.get(base).json()['candidates'][0];req=dict(revision=rev(),year_id='fy',target_dossier='SAGE-FICTIF',mapping_reference='Mapping fictif',entry_ids=[cand['id']],accounts=balance()['accounts'],journals=[dict(source_id=cand['journal_id'],external_code='VENTES')],confirm_checked_no_duplicate=True)
        p=post(e,base+'/preview',req);saved=post(e,base+'/packages',{**req,'preview_sha256':p['sha256']});pid=saved['id']
        post(a,path,export_req,409)
        preview(dict(file_req,revision=rev()),status=409)
        s=supervision();assert s['lots'][0]['state']=='prepared_unconfirmed' and s['lots'][0]['debit']=='1000.00';assert s['years'][0]['waiting_return']==1
        assert any(x['source_id']==acs['5141'] and x['external_code']=='BQ001' for x in s['account_references'])
        assert preview(balance(accounts=[]))['match_on_declared_scope'] # persistent mapping reused
        wrong=balance();wrong['accounts'][0]['external_code']='OTHER';preview(wrong,status=409)
        preview(balance(target_dossier='OTHER'),status=409)
        lines=[{**{k:x[k] for k in ('source_line_id',*ss.RETURN_FIELDS)},'external_entry_id':'EXT-1','external_line_id':str(i+1)} for i,x in enumerate(p['lines'])]
        def ret(**kw):return {**dict(revision=rev(),package_id=pid,package_sha256=p['sha256'],lines=lines),**kw}
        oldrev=rev();r=post(a,base+'/return-preview',ret());assert r['ready_for_independent_attestation'] and not r['saved'] and rev()==oldrev
        post(e,base+'/return-preview',ret(),403);post(o,base+'/return-preview',ret(),404);post(v,base+'/return-preview',ret(),403)
        post(a,base+'/return-preview',ret(package_sha256='0'*64),409)
        bad=copy.deepcopy(lines);bad[0]['debit']='99';bad[1]['external_line_id']=bad[0]['external_line_id'];r=post(a,base+'/return-preview',ret(lines=bad));assert not r['ready_for_independent_attestation'] and {'field_mismatch','duplicate_external_line'}<={x['code'] for x in r['issues']}
        r=post(a,base+'/return-preview',ret(lines=lines[:1]));assert 'missing_source_line' in {x['code'] for x in r['issues']}
        assert rev()==oldrev
        post(a,base+'/reconcile',{**ret(),'evidence_reference':'Fictif indépendant','confirm_independent_return':True});assert supervision()['lots'][0]['state']=='reconciled_attested'
        assert preview()['posted_not_attested_in_sage']==0
        post(a,base+'/return-preview',ret(),409)
        # Reusing an external entry ID in another lot is forbidden.
        eid=add('SECOND','2026-04-02','10');approve(eid);cand=e.get(base).json()['candidates'][0]
        req.update(revision=rev(),entry_ids=[cand['id']]);p2=post(e,base+'/preview',req);pid2=post(e,base+'/packages',{**req,'preview_sha256':p2['sha256']})['id']
        lines2=[{**{k:x[k] for k in ('source_line_id',*ss.RETURN_FIELDS)},'external_entry_id':'EXT-1','external_line_id':str(i+1)} for i,x in enumerate(p2['lines'])]
        r=post(a,base+'/return-preview',ret(package_id=pid2,package_sha256=p2['sha256'],lines=lines2));assert not r['ready_for_independent_attestation'] and 'external_entry_already_used' in {x['code'] for x in r['issues']}
        # A cumulative cut-off excludes later approved entries; no inferred monthly opening.
        from tests.test_records import row
        update(lambda s:s['rows']['core.period'].append(row('q1',{'fiscal_year_id':'fy','period_type':'quarter','label':'T1','start_date':'2026-01-01','end_date':'2026-03-31'},'co','fy')))
        assert preview(balance(period_id='q1'))['match_on_declared_scope']
        # Pending entry makes otherwise matching coverage incomplete.
        add('DRAFT','2026-03-02','10');assert 'pending_local_entries' in preview(balance(period_id='q1'))['blockers']
        # Existing import permission is mandatory for supervision, including reviewers.
        grant(a,adm,ids['editor']);assert e.get(base+'/supervision').status_code==403
        print('PASS Cloud5: supervision, historical mappings, exact balance, absent/extra accounts, stale revisions, independent return diagnostics, existing receipt, access, no business writes.')

if __name__=='__main__':main()
