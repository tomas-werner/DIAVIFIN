"""Read-only post-commit test using actual projection extension and SQLite target."""
import sys, tempfile
from pathlib import Path
from decimal import Decimal
from sqlalchemy import text
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import unified_read as reader
from tests.test_unified_projection_rc312 import setup,local_transaction_adapter
from tests.test_analytic_budget_rc321e import fixture
from tests.test_records import H


def assert_reader(conn,state,wid,rev):
    result=reader.read_verified(conn,state,wid,rev,journal_limit=2)
    assert not result['production_authorized'] and not result['http_enabled'] and not result['official_posting']
    assert result['evidence']['budget']['comparisons_verified']==6
    assert result['evidence']['migration_readback']['tables_checked']==99
    assert result['journal_total']==9 and result['next_offset']==2, result['journal_total']
    full=reader.read_verified(conn,state,wid,rev)
    assert len(full['journal'])==9 and full['next_offset'] is None
    assert sum(Decimal(r['debit']) for r in full['journal'])==sum(Decimal(r['credit']) for r in full['journal'])
    second=reader.read_verified(conn,state,wid,rev,journal_offset=2,journal_limit=2)
    assert full['journal'][:2]==result['journal'] and full['journal'][2:4]==second['journal']
    assert len({r['source_line_id'] for r in full['journal']})==9
    assert any(r['project_id']=='project' and r['establishment_id']=='branch' for r in full['journal'])
    report=next(x for x in full['comparisons'] if x['request']['period_id']=='period' and x['request']['plan_type']=='budget' and x['request']['budget_scope']=='working')
    items={r['budget_id']:r for r in report['rows']}
    assert Decimal(items['ba']['actual'])==200 and Decimal(items['ba']['delta'])==50
    assert Decimal(items['bz']['budget'])==0 and items['missing']['actual'] is None
    approved=next(x for x in full['comparisons'] if x['request']['period_id']=='period' and x['request']['plan_type']=='budget' and x['request']['budget_scope']=='approved')
    assert not any(r['budget_id']=='missing' for r in approved['rows'])
    return full


def local_checks(engine,state,wid,rev):
    with engine.connect() as conn:
        conn.exec_driver_sql('PRAGMA query_only=ON')
        try:
            before=conn.connection.driver_connection.total_changes
            assert_reader(conn,state,wid,rev)
            assert conn.connection.driver_connection.total_changes==before
            for st,w,r,kwargs in [(state,wid,rev+1,{}),(state,'other-workspace',rev,{}),(dict(state,rc321g_changed=True),wid,rev,{}),(state,wid,rev,{'journal_limit':101})]:
                try:reader.read_verified(conn,st,w,r,**kwargs);raise AssertionError('Invalid read accepted')
                except ValueError:pass
        finally:
            conn.exec_driver_sql('PRAGMA query_only=OFF');conn.rollback()
    mutations=[
      "UPDATE pilot_bridge.projection_manifest SET source_state_sha256='invalid'",
      "UPDATE pilot_bridge.projection_manifest SET summary='{}'",
      "UPDATE pilot_bridge.projection_manifest SET company_id=999",
      "DELETE FROM pilot_bridge.source_map WHERE source_id='ba'",
      "UPDATE pilot_bridge.source_map SET source_status='draft' WHERE source_id='ba'",
      "UPDATE pilot_bridge.source_map SET row_sha256='invalid' WHERE source_id='ba'",
      "UPDATE core.period SET start_date='2026-04-01'",
      "UPDATE accounting.account SET code='9999' WHERE code='6111'",
      "UPDATE accounting.account SET deleted_at='2026-03-01' WHERE code='6111'",
      "UPDATE core.project SET name='altered'",
      "UPDATE planning.budget_line SET amount='999' WHERE amount='150.0000' OR amount='150'",
      "UPDATE ledger_projection.line SET debit=999 WHERE debit>0",
      "UPDATE ledger_projection.line SET project_id=NULL WHERE project_id IS NOT NULL",
      "DELETE FROM ledger_projection.seal",
      "UPDATE operations.invoice_line SET gross_amount='999'",
      "UPDATE treasury.payment SET payment_state='pending'",
      "UPDATE operations.invoice SET party_id=999",
      "UPDATE operations.party SET deleted_at='2026-03-01'",
      "UPDATE accounting.account SET parent_id=999",
      "INSERT INTO treasury.bank_statement(company_id) VALUES(1)",
      "UPDATE core.company SET group_id=999",

      "INSERT INTO accounting.journal_entry SELECT company_id FROM pilot_bridge.projection_manifest",
    ]
    for stmt in mutations:
        with engine.begin() as conn:
            tx=conn.begin_nested()
            try:
                result=conn.execute(text(stmt));assert result.rowcount>0,stmt
                try:reader.read_verified(conn,state,wid,rev);raise AssertionError('Corrupt read accepted: '+stmt)
                except ValueError:pass
            finally:tx.rollback()
    with engine.connect() as conn:assert_reader(conn,state,wid,rev)
    print('PASS read-only SQL reconciliation; 4 invalid requests rejected; post-commit corruptions rejected:',len(mutations))


def main():
    with tempfile.TemporaryDirectory() as td:
        a,e,o,wid,url,_=setup(td,analytic=True);fixture(a,e,url)
        for who,stage in [(e,'submitted'),(a,'reviewed'),(a,'approved')]:
            raw=who.get(url).json();changes=[]
            for form in ('planning.scenario','planning.budget_line'):
                for row in raw['state']['rows'][form]:
                    if row['id']=='missing':continue
                    row['status']=stage;changes.append({'form_code':form,'record':row,'expected_revision':raw['row_revisions'][row['id']]})
            who.patch(url+'/records',headers=H,json={'base_revision':raw['revision'],'changes':changes}).raise_for_status()
        raw=a.get(url).json();state=raw['state'];rev=raw['revision']
        # Source verification against an actual copied SQLite backup.
        from backend.backup import backup
        source=Path(td)/'source.sqlite3';copied=Path(td)/'reader-backup.sqlite3';backup(source,copied)
        assert reader.read_source(copied,wid)==(rev,state)
        local_transaction_adapter(state,wid,rev,readback=lambda eng:local_checks(eng,state,wid,rev))
        assert a.get(url).json()['revision']==rev
        print('PASS frozen source, journal pagination, analytic axes, six SQL budget slices, no official posting')
if __name__=='__main__':main()
