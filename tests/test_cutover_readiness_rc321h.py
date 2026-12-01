"""Offline cutover preparation on a real synthetic pilot backup; no production switch."""
import copy
import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import cutover_readiness as cut
from backend.backup import backup
from backend.restore_copy import restore_copy
from tests.test_unified_projection_rc312 import setup,local_transaction_adapter
from tests.test_analytic_budget_rc321e import fixture


def rejects(fn, *args, **kwargs):
    try: fn(*args, **kwargs)
    except (ValueError, FileExistsError, KeyError): return
    raise AssertionError('Unexpected acceptance')


def main():
    with tempfile.TemporaryDirectory() as td:
        root=Path(td); a,e,o,wid,url,_=setup(td,analytic=True);fixture(a,e,url)
        source=root/'source.sqlite3'; frozen=root/'frozen.sqlite3';backup(source,frozen)
        scratch=root/'scratch';scratch.mkdir(mode=0o700)
        before=cut.fingerprint(frozen); state=a.get(url).json(); result=cut.rehearse(frozen,wid,scratch)
        assert result['source_unchanged'] and cut.fingerprint(frozen)==before and not list(scratch.iterdir())
        assert result['source_revision']==state['revision'] and result['projection_plan']=='prepared_not_published'
        assert result['status']=='blocked_production' and not result['production_authorized'] and not result['official_posting'] and not result['production_cutover']
        inv=result['inventory']; totals=inv['totals']; assert totals['projection_candidate']>0 and totals['ledger_excluded_preserve']>0
        assert sum(totals.values())==sum(map(len,state['state']['rows'].values())) and inv['approved_lines_in_projection']==9
        assert not inv['coverage_is_complete_migration'] and not inv['approvals_transferred']
        assert result['rollback_rehearsal']['all_other_table_contents_equal'] and result['rollback_rehearsal']['sessions_revoked']>=3
        assert result['rollback_rehearsal']['restored_sessions']==0 and result['target_readback']=='not_executed'
        report=root/'report.json';cut.write_private_report(report,result);rejects(cut.write_private_report,report,result)
        if os.name=='posix':assert report.stat().st_mode&0o077==0
        rejects(cut.rehearse,frozen,'missing',scratch)
        if os.name=='posix':
            public=root/'public';public.mkdir(mode=0o755);rejects(cut.rehearse,frozen,wid,public)
        # Tampered copy with equal row count and valid SQLite constraints is rejected.
        original=cut.snapshot(frozen,wid); restored=root/'restored.sqlite3';restore_copy(frozen,restored)
        assert cut.compare_restored(original,cut.snapshot(restored,wid))['all_other_table_contents_equal']
        # Alter a real non-journal table in a separate candidate. Integrity checks
        # alone still pass, but the all-table logical comparison must fail.
        with sqlite3.connect(restored) as conn:conn.execute("UPDATE pilot_users SET name='Altered synthetic user'");conn.commit()
        rejects(cut.compare_restored,original,cut.snapshot(restored,wid))
        for name in ('pilot_users','pilot_versions','pilot_records'):
            changed=copy.deepcopy(original);changed['sessions']=0;changed['tables'][name]['sha256']='bad'
            rejects(cut.compare_restored,original,changed)
        changed=copy.deepcopy(original);changed['sessions']=1;rejects(cut.compare_restored,original,changed)
        bad=root/'bad.sqlite3';backup(frozen,bad)
        with sqlite3.connect(bad) as conn:conn.execute("UPDATE pilot_records SET payload='{}'");conn.commit()
        rejects(cut.rehearse,bad,wid,scratch)
        # Non-projectable but internally consistent copy: preserve/restore, block plan.
        with patch.object(cut.projection,'prepare',side_effect=ValueError('synthetic unsupported')):
            blocked=cut.rehearse(frozen,wid,scratch)
            assert blocked['projection_plan']=='blocked_invalid_or_unsupported_source' and blocked['rollback_rehearsal']['all_other_table_contents_equal']
            rejects(cut.rehearse,frozen,wid,scratch,verify_target=True)
        # Real SQLite projection reader exercises the binding, not the PG connector.
        def readback(engine):
            from backend import unified_read
            with engine.connect() as conn: proof=unified_read.read_verified(conn,state['state'],wid,state['revision'],journal_limit=1)
            with patch.object(cut.unified_read,'run',return_value=proof):
                checked=cut.rehearse(frozen,wid,scratch,verify_target=True)
                assert checked['target_readback_evidence']['line_rows']==9 and not checked['production_authorized']
            with patch.object(cut.unified_read,'run',return_value={**proof,'source_revision':state['revision']+1}):
                rejects(cut.rehearse,frozen,wid,scratch,verify_target=True)
        local_transaction_adapter(state['state'],wid,state['revision'],readback=readback)
        assert cut.fingerprint(frozen)==before and a.get(url).json()['revision']==state['revision'] and not list(scratch.iterdir())
        print('PASS RC32.1H: coverage and exclusions, real isolated restore, all non-session tables, source unchanged, no overwrite, blocked invalid source, simulated target binding; PostgreSQL NOT executed.')
        print('Synthetic inventory:',totals,'tables compared:',result['rollback_rehearsal']['tables_compared_excluding_sessions'],'rows compared:',result['rollback_rehearsal']['rows_compared_excluding_sessions'])

if __name__=='__main__':main()
