"""Cloud3 encrypted snapshot / unified accounting / Sage partition, optional real isolated PG."""
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine,text
from sqlalchemy.engine import URL
from backend import collaboration as c, unified_projection as u, cloud_projection as p
from backend.archive_key import init_key
from backend.encrypted_backup import provision
from backend.cloud_backup import snapshot_to_sqlite,publish_verified
from backend.recovery_drill import file_hash
from tests.test_records import H
from tests.test_unified_projection_rc312 import setup,local_transaction_adapter


def raises(fn, *args, **kwargs):
    try:fn(*args,**kwargs)
    except (ValueError,RuntimeError):return
    raise AssertionError('Expected refusal')


def make_packages(admin,editor,url):
    def rev():return admin.get(url).json()['revision']
    def post(who,path,body):
        result=who.post(url+path,headers=H,json=body);assert result.status_code==200,(result.status_code,result.text);return result.json()
    refs=admin.get(url+'/accounting-proposals').json()
    accounts={r['code']:r['id'] for r in refs['accounts']};journals={r['code']:r['id'] for r in refs['journals']}
    for i,amount in enumerate(('50','25')):
        entry=post(editor,'/accounting-ledger/entries',{'revision':rev(),'year_id':'fy','period_id':'period','journal_id':journals['OD'],'accounting_date':'2026-03-02','entry_number':'CLOUD-'+str(i),'piece_reference':'TEST','label':'Synthetic cloud only','lines':[{'account_id':accounts['5141'],'label':'Test','debit':amount,'credit':'0'},{'account_id':accounts['7111'],'label':'Test','debit':'0','credit':amount}]})
        for who,action in ((editor,'submit'),(admin,'review'),(admin,'approve')):
            post(who,'/accounting-ledger/entries/'+entry['id']+'/action',{'revision':rev(),'action':action})
    base='/sage-exchange'
    candidates=editor.get(url+base).json()['candidates'];assert len(candidates)==3
    for i,candidate in enumerate(candidates[:2]):
        body={'revision':rev(),'year_id':candidate['year_id'],'target_dossier':'SAGE-FICTIF','mapping_reference':'Synthetic mapping','entry_ids':[candidate['id']],'accounts':[{'source_id':a['id'],'external_code':a['code']} for a in candidate['accounts']], 'journals':[{'source_id':candidate['journal_id'],'external_code':candidate['journal_code']}],'confirm_checked_no_duplicate':True}
        preview=post(editor,base+'/preview',body)
        saved=post(editor,base+'/packages',{**body,'preview_sha256':preview['sha256']})
        if i==0:
            fields=('source_line_id','date','journal','account','piece','debit','credit','auxiliary_code','cheque_number','matching_code','piece_date')
            returned=[{**{k:x[k] for k in fields},'external_entry_id':'EXT-1','external_line_id':str(j+1)} for j,x in enumerate(preview['lines'])]
            post(admin,base+'/reconcile',{'revision':rev(),'package_id':saved['id'],'package_sha256':preview['sha256'],'evidence_reference':'Synthetic independent return','confirm_independent_return':True,'lines':returned})
    # An inbound Sage event is comparison evidence only, never an accounting write.
    account=next(a for a in refs['accounts'] if a['code']=='5141')
    state=admin.get(url).json()['state'];row=next(r for r in state['rows']['accounting.account'] if r['id']==account['id'])
    event={'system':'sage','dossier':'SAGE-FICTIF','event_id':'SYNTH-1','entity':'accounting.account','external_id':'ACC-5141','external_version':1,'local_id':account['id'],'fields':{'code':'5141','name':row['values']['name']},'evidence':'Synthetic independent file'}
    body={'revision':rev(),'year_id':'fy','events':[event]}
    preview=post(editor,'/external-adapter/batches/preview',body);assert preview['ready']
    post(editor,'/external-adapter/batches',{**body,'preview_sha256':preview['preview_sha256'],'confirm_receipts':True})


def main():
    pg='--postgres' in sys.argv
    target=None
    if pg:
        assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1'
        assert os.environ['PGHOST']=='127.0.0.1' and os.environ['PGDATABASE'].startswith('diavifin_test_normalized_')
        target=URL.create('postgresql+psycopg',username=os.environ['PGUSER'],password=os.environ['PGPASSWORD'],host=os.environ['PGHOST'],port=int(os.environ['PGPORT']),database=os.environ['PGDATABASE'])
    with tempfile.TemporaryDirectory() as td:
        root=Path(td);scratch=root/'scratch';repo=root/'repo';scratch.mkdir(mode=0o700);repo.mkdir(mode=0o700)
        env={'DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_CLOUD_MIRROR':'0','DIAVIFIN_ARCHIVE_KEY_FILE':str(root/'archive.key'),'DIAVIFIN_BACKUP_KEY_FILE':str(root/'backup.key'),'DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1'}
        with patch.dict(os.environ,env,clear=False):
            os.environ.pop('DIAVIFIN_RESTORE_DATABASE_URL',None)
            init_key();provision();admin,editor,_,wid,url,_=setup(td,analytic=True)
            make_packages(admin,editor,url)
            raw=admin.get(url).json();state=raw['state'];revision=raw['revision'];plan=u.prepare(state,wid,revision)
            assert plan['ledger']['entry_count']==3 and plan['ledger']['line_count']==7
            snap=scratch/'snapshot.sqlite3';candidate=scratch/'candidate.sqlite3';archive=repo/'snapshot.dfb'
            with c.engine().connect() as conn:
                report=snapshot_to_sqlite(conn,snap)
            publish_verified(snap,repo/'stage.dfb',candidate,archive,report,scratch)
            archive_hash=file_hash(archive);before=set(scratch.iterdir())
            report=p.audit(archive,scratch,wid)
            assert report['status']=='plan_verified_not_published' and report['target_status']=='not_contacted'
            assert report['source_revision']==revision and report['source_state_sha256']==plan['report']['source_state_sha256']
            assert report['journal']['approved_entries']==3 and report['journal']['ledger_excluded_entries']==1
            assert report['journal']['total_debit']==report['journal']['total_credit']
            assert report['sage']['packages']=={'awaiting_attestation':1,'attested':1}
            for bucket in report['sage']['journal_partition'].values():assert bucket['entries']==1 and bucket['debit']==bucket['credit']
            assert report['sage']['incoming_sage_reviews']=={'pending':1,'attest_match':0,'reject':0}
            assert not report['production_authorized'] and not report['official_posting'] and not report['sage']['automatic_transmission']
            assert report['temporary_plaintext_removed'] and set(scratch.iterdir())==before and file_hash(archive)==archive_hash
            assert admin.get(url).json()['revision']==revision
            assert 'Synthetic cloud only' not in json.dumps(report) and 'SAGE-FICTIF' not in json.dumps(report)
            # Fail closed before SQL contact, refuse wrong source and archive.
            raises(p.audit,archive,scratch,'missing')
            raises(p.audit,archive,scratch,wid,expected_digest='0'*64)
            synthetic='postgresql+psycopg://user:secret@db.example/diavifin_test_normalized_cloud?sslmode=verify-full'
            for bad in ('',synthetic.replace('normalized_',''),synthetic.replace('verify-full','require'),'sqlite://'):
                raises(p.normalized_target,bad)
            raises(p.normalized_target,synthetic,synthetic)
            raises(p.normalized_target,synthetic,None,synthetic.replace('db.example','other.example'))
            raises(p.audit,archive,scratch,wid,target=synthetic)
            with patch.object(p,'create_engine',side_effect=AssertionError('SQL contact on stale digest')):
                raises(p.audit,archive,scratch,wid,target=synthetic,expected_digest='0'*64)
            damaged=repo/'damaged.dfb';rawbytes=bytearray(archive.read_bytes());rawbytes[-1]^=1;damaged.write_bytes(rawbytes);damaged.chmod(0o600)
            raises(p.audit,damaged,scratch,wid);assert set(scratch.iterdir())==before
            report_path=repo/'projection.json';p.write_private_report(report_path,report)
            try:p.write_private_report(report_path,{'bad':True});raise AssertionError('Overwrite accepted')
            except FileExistsError:pass
            assert json.loads(report_path.read_text())==report
            if os.name=='posix':assert report_path.stat().st_mode&0o077==0
            # Local actual transaction of the unified extension; PostgreSQL DDL and
            # driver are NOT tested by this local SQLite adapter.
            local_transaction_adapter(state,wid,revision)
            if pg:
                result=p.audit(archive,scratch,wid,target=target,expected_digest=report['source_state_sha256'])
                assert result['target_status']=='verified_committed_recipe' and result['target_evidence']['entry_rows']==3 and result['target_evidence']['line_rows']==7
                with create_engine(target,hide_parameters=True).connect() as conn:
                    assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0
                    assert conn.execute(text('SELECT count(*) FROM ledger_projection.seal')).scalar_one()==1
                raises(p.audit,archive,scratch,wid,target=target,expected_digest=report['source_state_sha256'])
                print('PASS actual PostgreSQL cloud3 synthetic projection and independent readback')
            else:print('SKIP PostgreSQL: isolated cloud-projection profile required')
            print('PASS authenticated archive, controlled journal and Sage partition, incoming receipt, privacy, stale digest, damaged archive, distinct target, no source writes')
        if c._engine is not None:c._engine.dispose();c._engine=None

if __name__=='__main__':main()
