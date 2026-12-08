"""RC21 import provenance projection: real V4 source, exact JSON and blocked refs."""
import copy
import sys
import tempfile
from pathlib import Path
from sqlalchemy import text
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import collaboration as c, unified_projection as u, unified_read as reader
from backend import import_projection as ip, migration_readback as migration
from tests.test_operational_bi_v4rc8 import populate
from tests.test_unified_projection_rc312 import local_transaction_adapter
from tests.test_records import row, H
from tools.audit_cloud7 import build_inventory


def main():
    with tempfile.TemporaryDirectory() as td:
        _,_,clients,wid,url,_=populate(td)
        a,e=clients['admin'],clients['editor']
        for entry in a.get(url).raise_for_status().json()['state']['rows']['accounting.journal_entry']:
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+entry['id']+'/action',headers=H,json={'revision':a.get(url).raise_for_status().json()['revision'],'action':action}).raise_for_status()
        raw=a.get(url).raise_for_status().json()
        original=raw['state']; s=copy.deepcopy(original); rev=raw['revision']
        rows=s['rows']; good={'format':'csv','target_code':'synthetic.legacy','state':'failed','row_count':2,'error_count':1,
                             'mapping':'{"exact":9007199254740993.1234567890123456789,"cheque":"000012","flag":true}'}
        def batch(rid, **updates):return row(rid,{**good,**updates},'co','fy')
        rows['imports.batch'] += [batch('manual-batch'),batch('doc-batch',source_document_id='unmapped-doc'),
                                  batch('dup-json',mapping='{"a":1,"a":2}'),batch('bad-count',row_count='1.5'),
                                  batch('bad-period',period_id='missing')]
        err=dict(batch_id='manual-batch',row_number=2,column_name='Cheque',error_code='FORMAT',message='Synthetic error',raw_values='{"cheque":"000012","value":false}')
        rows['imports.row_error']=[row('error',err,'co','fy'),row('blocked-error',{**err,'batch_id':'doc-batch'},'co','fy')]
        p=u.prepare(s,wid,rev); report=p['report']['import_history']
        assert report['counts']=={'imports.batch':6,'imports.row_error':1},report
        assert report['excluded']=={'imports.batch.document_reference':1,'imports.batch.invalid_or_unsupported_value':3,'imports.row_error.parent_not_projected':1},report
        assert p['report']['coverage']['active']==51 and p['report']['coverage']['projected']==46
        assert report['receipt_replay_enabled'] is False and p['report']['full_migration'] is False
        assert ip.equal_json('{"a":1.0,"b":true}','{"b":true,"a":1}')
        assert not ip.equal_json('{"a":1}','{"a":true}')
        assert not ip.equal_json('{"x":9007199254740993.1234567890123456789}','{"x":9007199254740993.1234567890123456790}')
        assert not ip.equal_json('{"a":1,"a":1}','{"a":1}')
        inventory=build_inventory(); assert ('imports.row_error',('company_id','batch_id'),'imports.batch',('company_id','id')) in inventory.fks
        ids={x['source_id']:i+1 for i,x in enumerate(migration.mapped_rows(p))}
        for rr in p['import_history']['rows']:
            fields=set(migration.expected_values(rr,ids,1,1,p['legacy']['company_links']))
            assert fields<=set(inventory.tables[rr['table']]['columns'])
        def check(engine):
            with engine.begin() as conn:
                proof=reader.read_verified(conn,s,wid,rev)['evidence']['migration_readback']
                assert proof['rows_by_table']['imports.batch']==6 and proof['rows_by_table']['imports.row_error']==1
                stored=conn.execute(text("SELECT b.mapping,e.raw_values FROM imports.batch b JOIN imports.row_error e ON e.batch_id=b.id WHERE b.target_code='synthetic.legacy'")).one()
                assert ip.equal_json(stored[0],good['mapping']) and ip.equal_json(stored[1],err['raw_values'])
                for sql,args in [
                    ("UPDATE imports.batch SET mapping=:v WHERE target_code='synthetic.legacy'",{'v':'{"exact":9007199254740993.1234567890123456790,"cheque":"000012","flag":true}'}),
                    ("UPDATE imports.row_error SET raw_values=:v",{'v':'{"cheque":"12","value":false}'}),
                    ("UPDATE imports.row_error SET batch_id=999",{}),
                    ("UPDATE imports.batch SET validation_status='approved'",{}),
                    ("UPDATE imports.batch SET deleted_at='2026-01-01'",{}),
                    ("INSERT INTO imports.row_error(id,company_id) VALUES(999,1)",{})]:
                    tx=conn.begin_nested()
                    try:
                        conn.execute(text(sql),args)
                        try:reader.read_verified(conn,s,wid,rev);raise AssertionError('Changed import target accepted')
                        except ValueError:pass
                    finally:tx.rollback()
                print('PASS RC21 exact import readback:',proof['tables_checked'],'tables;',proof['rows_checked'],'rows;',proof['fields_checked'],'fields')
        local_transaction_adapter(s,wid,rev,readback=check)
        assert clients['admin'].get(url).json()['state']==original
        c._engine.dispose();c._engine=None
        print('PASS RC21: 6 batches, 1 error, 5 explicitly excluded; precise JSON, zero-preserving codes, typed booleans, scoped references, rollback and no source mutation.')

if __name__=='__main__':main()
