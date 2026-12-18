"""Real pilot fixture, disposable normalized SQL draft replay and rollback."""
import copy
import os
import tempfile
import sys
from pathlib import Path
from decimal import Decimal
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine,text
from backend import collaboration as c, normalized_journal_rehearsal as j
from tests.test_unified_projection_rc312 import setup,local_transaction_adapter
from tests.test_records import H


def reject(fn,*args):
    try:fn(*args)
    except ValueError:return
    raise AssertionError('Expected rejection')


def extend_fixture(engine):
    # Use toy SQL types for local exact readback only. PostgreSQL's real
    # constraints are exercised by the separate v4-migration profile.
    with engine.begin() as conn:
        conn.execute(text('DROP TABLE accounting.journal_entry'))
        for table,cols in ((j.ENTRY,j.ENTRY_COLS),(j.LINE,j.LINE_COLS),(j.RECON,j.RECON_COLS)):
            ints={'company_id','journal_id','period_id','entry_id','line_number','account_id','created_by','updated_by','row_version','project_id','cost_center_id','establishment_id','source_document_id','bank_transaction_id','journal_line_id'}
            unique=',UNIQUE(company_id,journal_id,period_id,entry_number)' if table==j.ENTRY else ',UNIQUE(company_id,entry_id,line_number)' if table==j.LINE else ''
            conn.execute(text('CREATE TABLE '+table+' (id INTEGER PRIMARY KEY,'+','.join(k+(' INTEGER' if k in ints else ' TEXT') for k in cols)+unique+')'))


def bank_fixture():
    from tests.test_operational_bi_v4rc8 import populate
    from tests.test_accounting_cutover_preflight_v4rc22 import fixture
    with tempfile.TemporaryDirectory() as td:
        _,_,cl,wid,url,_=populate(td);a,e=cl['admin'],cl['editor'];current=lambda:a.get(url).raise_for_status().json()
        for entry in current()['state']['rows'][j.ENTRY]:
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+entry['id']+'/action',headers=H,json={'revision':current()['revision'],'action':action}).raise_for_status()
        raw=current();s=fixture(raw['state'],wid,raw['revision']);rev=raw['revision'];before=copy.deepcopy(s)
        report=j.prepare(s,wid,rev)['report'];assert report['candidate_entries']==3 and report['bank_reconciliation']['candidate_rows']==1,report
        for field,value,reason in [('matched_amount_base','999999','source_preflight_unresolved_preserve'),('method','','matching_metadata_unresolved_preserve'),('source_document_id','missing','source_preflight_unresolved_preserve')]:
            bad=copy.deepcopy(s);bad['rows'][j.RECON][0]['values'][field]=value
            r=j.prepare(bad,wid,rev)['report']['bank_reconciliation'];assert r['candidate_rows']==0 and r['active_rows_preserved']==1 and r['preservation_reason']==reason,r
        bad=copy.deepcopy(s);r=bad['rows'][j.RECON][0];linked=r['values']['journal_line_id'];next(x for x in bad['rows'][j.LINE] if x['id']==linked)['values']['source_document_id']='unmapped'
        r=j.prepare(bad,wid,rev)['report']['bank_reconciliation'];assert r['preservation_reason']=='journal_line_not_rehearsed_preserve',r
        bad=copy.deepcopy(s);dup=copy.deepcopy(bad['rows'][j.RECON][0]);dup['id']='duplicate-match';bad['rows'][j.RECON].append(dup)
        r=j.prepare(bad,wid,rev)['report']['bank_reconciliation'];assert r['candidate_rows']==0 and r['preservation_reason']=='duplicate_matching_identity_preserve',r
        split=copy.deepcopy(s);other=copy.deepcopy(split['rows'][j.RECON][0]);other['id']='different-allocation';other['values']['matched_amount_base']='1.0002';split['rows'][j.RECON].append(other)
        assert j.prepare(split,wid,rev)['report']['bank_reconciliation']['candidate_rows']==2
        from backend.journal_persistence_readback import _bank_sources
        split_plan = j.prepare(split, wid, rev)
        sources = _bank_sources(split, split_plan)
        assert len(sources) == 2 and 'different-allocation' in sources.values()
        split_plan['bank_rows'].reverse()
        assert _bank_sources(split, split_plan) == sources
        empty = copy.deepcopy(s)
        empty['rows'][j.RECON].clear()
        assert _bank_sources(empty, j.prepare(empty, wid, rev)) == {}
        other['values']['method']=''
        r=j.prepare(split,wid,rev)['report']['bank_reconciliation'];assert r['candidate_rows']==0 and r['active_rows_preserved']==2,r
        for incomplete in (split, bad):
            try:
                _bank_sources(incomplete, j.prepare(incomplete, wid, rev))
            except ValueError as exc:
                assert 'Unresolved active bank' in str(exc)
            else:
                raise AssertionError('Incomplete bank allocation batch accepted')
        bad=copy.deepcopy(s);bad['rows'][j.RECON][0]['deleted']=True
        assert _bank_sources(bad, j.prepare(bad, wid, rev)) == {}
        r=j.prepare(bad,wid,rev)['report']['bank_reconciliation'];assert r['candidate_rows']==0 and r['archived_rows']==1,r
        def exercise(engine):
            extend_fixture(engine)
            with engine.begin() as conn:
                result=j.rehearse(conn,s,wid,rev);assert result['entries_verified']==3 and result['lines_verified']==6 and result['bank_rows_verified']==1 and result['normalized_rows_persisted']==0,result
                original=j.verify_bank
                for sql in ("UPDATE treasury.reconciliation SET matched_amount_base='2'", "UPDATE treasury.reconciliation SET journal_line_id=999", "UPDATE treasury.reconciliation SET bank_transaction_id=999", "UPDATE treasury.reconciliation SET validation_status='validated'", "DELETE FROM treasury.reconciliation"):
                    def corrupt(conn,expected):
                        conn.execute(text(sql));return original(conn,expected)
                    with patch.object(j,'verify_bank',side_effect=corrupt):reject(j.rehearse,conn,s,wid,rev)
                    j._empty(conn)
                assert j.rehearse(conn,s,wid,rev)==result
        local_transaction_adapter(s,wid,rev,exercise);assert s==before
        c._engine.dispose();c._engine=None
    print('PASS bank matching draft: exact source-to-target links and amounts, exclusions, split allocations, five target corruptions and atomic rollback.')


def main():
    with tempfile.TemporaryDirectory() as td:
        a,e,_,wid,url,eid=setup(td,analytic=True)
        base=url+'/accounting-ledger';current=lambda:a.get(url).raise_for_status().json()
        led=a.get(base).raise_for_status().json();ac={x['code']:x['id'] for x in led['accounts']};jc={x['code']:x['id'] for x in led['journals']}
        req=dict(revision=current()['revision'],year_id='fy',period_id='period',journal_id=jc['OD'],accounting_date='2026-02-12',piece_date='2026-02-10',entry_number='000012',piece_reference='000004',label='Synthetic analytic entry',lines=[dict(account_id=ac['5141'],label='Synthetic debit',debit='20.01',credit='0',auxiliary_code='000003',cheque_number='000001',project_id='project',cost_center_id='child',establishment_id='branch'),dict(account_id=ac['7111'],label='Synthetic credit',debit='0',credit='20.01')])
        initial=current()
        second=e.post(base+'/entries',headers=H,json=req).raise_for_status().json()['id']
        for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
            who.post(base+'/entries/'+second+'/action',headers=H,json=dict(revision=current()['revision'],action=action)).raise_for_status()
        raw=current();s=raw['state'];rev=raw['revision'];before=copy.deepcopy(s)
        p=j.prepare(s,wid,rev);assert p['report']['candidate_entries']==2 and p['report']['candidate_lines']==5,p['report']
        # Freeze the actual pilot at this revision, before the later reversal.
        from backend import migration_preservation as mp
        from backend.archive_key import init_key
        from backend.encrypted_backup import provision
        from backend.backup import backup
        root=Path(td);scratch=root/'archive-scratch';archives=root/'archives';sources=root/'frozen'
        for folder in (scratch,archives,sources):folder.mkdir(mode=0o700)
        frozen=sources/'source.sqlite3';archive=archives/'source.dfb'
        key_env=dict(DIAVIFIN_ARCHIVE_KEY_FILE=str(root/'handoff-archive.key'),
            DIAVIFIN_BACKUP_KEY_FILE=str(root/'handoff-backup.key'),DIAVIFIN_CLOUD_MIRROR='0')
        with patch.dict(os.environ,key_env):
            init_key();provision();backup(root/'source.sqlite3',frozen)
            assert mp.full_snapshot(frozen)['workspaces'][wid]['revision']==rev
            assert mp.create(frozen,archive,scratch)['source_parity_verified']
        frozen_hash=mp.fingerprint(frozen);archive_hash=mp.file_hash(archive)
        assert Decimal(p['report']['total_debit'])==Decimal('1220.01')==Decimal(p['report']['total_credit'])
        assert s==before and not p['report']['approvals_transferred']
        # Source-only revision comparison never assigns target identities.
        hist=j.compare_source_revisions(initial['state'],initial['revision'],s,rev,wid)
        added=[x for x in hist['changes'] if x['change']=='added']
        assert len(added)==3 and {x['form'] for x in added}=={j.ENTRY,j.LINE}
        assert hist['previous_row_count']+3==hist['current_row_count']
        assert all(not hist[k] for k in ('source_history_authenticated','intermediate_revisions_verified',
            'master_data_equivalence_verified','target_mapping_verified','history_persisted',
            'write_authorized','production_authorized'))
        same=j.compare_source_revisions(s,rev,copy.deepcopy(s),rev+1,wid)
        assert all(x['change']=='unchanged' and not x['requires_review'] for x in same['changes'])
        reject(j.compare_source_revisions,s,rev,s,rev,wid)
        reject(j.compare_source_revisions,s,rev,s,rev-1,wid)
        # A synthetic later snapshot missing rows must preserve the prior IDs,
        # not propose deletion, even though its revision is not authenticated.
        absent=j.compare_source_revisions(s,rev,initial['state'],rev+1,wid)
        assert len([x for x in absent['changes'] if x['change']=='absent_preserve'])==3
        assert all(x['previous'] and x['current'] is None for x in absent['changes'] if x['change']=='absent_preserve')
        excluded=copy.deepcopy(s)
        next(x for x in excluded['rows'][j.LINE] if x['values']['entry_id']==second)['values']['source_document_id']='unmapped'
        h=j.compare_source_revisions(s,rev,excluded,rev+1,wid)
        assert len([x for x in h['changes'] if x['previous'] and x['current'] and
            x['previous']['eligibility']=='candidate_draft' and x['current']['eligibility']=='preserved_or_not_eligible'])==3
        assert s==before
        # Whole entry must be preserved if a nonrepresentable field is present.
        for field,value in (('source_document_id','missing'),('foreign_amount','10'),('foreign_currency_code','EUR'),('unknown','value'),('value_date','2026-02-31'),('payment_reference',123)):
            bad=copy.deepcopy(s);l=next(x for x in bad['rows'][j.LINE] if x['values']['entry_id']==second);l['values'][field]=value
            report=j.prepare(bad,wid,rev)['report'];assert report['counts']=={'candidate_draft':1,'unrepresented_or_unmapped_field_preserve':1},(field,report)
            assert report['preserved_bridge_lines']==2
        bad=copy.deepcopy(s);bad['rows'][j.ENTRY].append(copy.deepcopy(bad['rows'][j.ENTRY][0]));reject(j.prepare,bad,wid,rev)
        # Controlled reversal pair: both halves are deliberately retained in the pilot.
        rb=dict(revision=rev,year_id='fy',period_id='period',journal_id=jc['OD'],accounting_date='2026-02-13',entry_number='CORR-01',piece_reference='CORR-01',label='Correction synthetic')
        rev_id=e.post(base+'/entries/'+second+'/reverse',headers=H,json=rb).raise_for_status().json()['id']
        for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
            who.post(base+'/entries/'+rev_id+'/action',headers=H,json=dict(revision=current()['revision'],action=action)).raise_for_status()
        new=current();rp=j.prepare(new['state'],wid,new['revision'])['report'];assert rp['counts']=={'candidate_draft':1,'reversal_pair_preserve':2},rp
        assert rp['preserved_bridge_lines']==4
        h=j.compare_source_revisions(s,rev,new['state'],new['revision'],wid)
        old_second=next(x for x in h['changes'] if x['source_id']==second)
        assert old_second['previous']['eligibility']=='candidate_draft'
        assert old_second['current']['eligibility']=='preserved_or_not_eligible' and old_second['requires_review']
        new_reversal=next(x for x in h['changes'] if x['source_id']==rev_id)
        assert new_reversal['change']=='added' and new_reversal['current']['eligibility']=='preserved_or_not_eligible'
        def exercise(engine):
            extend_fixture(engine)
            with engine.begin() as conn:
                result=j.rehearse(conn,s,wid,rev)
                assert result['entries_verified']==2 and result['lines_verified']==5 and result['normalized_rows_persisted']==0 and result['rolled_back'] and not result['official_posting'] and not result['postgresql_executed'],result
                assert result['source_entry_mappings_verified']==2 and result['source_line_mappings_verified']==5
                assert result['source_mapping_bijective'] and not result['durable_target_mapping_created']
                assert result['registry_entry_rows_verified']==2 and result['registry_line_rows_verified']==5
                assert result['registry_schema_rehearsed'] and not result['registry_persisted']
                assert not result['registry_postgresql_fks_declared'];j._mapping_registry_absent(conn)
                assert result['registry_seal_verified'] and result['registry_revision_verified']
                assert result['registry_mutations_blocked']==9 and result['registry_single_snapshot']
                assert not result['registry_history_migration_supported']
                n=sum(len(s['rows'].get(form,[])) for form in (j.ENTRY,j.LINE))
                rows=[dict(source_revision=rev-1,source_state_sha256='a'*64,previous_revision=None,
                    previous_state_sha256=None,journal_row_count=n,journal_event_count=0),
                    dict(source_revision=rev,source_state_sha256=j.b.state_digest(s),previous_revision=rev-1,
                    previous_state_sha256='a'*64,journal_row_count=n,journal_event_count=0)]
                manifest=dict(workspace_id=wid,revisions=rows)
                manifest['manifest_sha256']=j.b.state_digest(manifest)
                combined=j.rehearse(conn,s,wid,rev,history_manifest=manifest)
                assert combined['history_revisions_verified']==2 and combined['history_seal_verified']
                assert combined['history_mutations_blocked']==3 and combined['history_mapping_head_bound']
                assert not combined['history_mapping_fk_verified'] and not combined['history_persisted']
                assert combined['mapped_current_entry_count']==2 and combined['mapped_current_line_count']==5
                assert combined['rolled_back'] and combined['normalized_rows_persisted']==0
                j._empty(conn);j._mapping_registry_absent(conn);j._history_registry_absent(conn)
                selection=dict(revision=rev,year_id='fy',start_date='2026-01-01',end_date='2026-12-31')
                from backend import auxiliary_ledger as aux
                source=aux.report(c.record_map(s),'co',aux.Selection(**selection))['matching_preflight']
                assert source['source_line_count']>0
                handoff=j.rehearse(conn,s,wid,rev,history_manifest=manifest,matching_selection=selection)['matching_handoff']
                assert handoff['source_lines']==source['source_line_count']
                assert handoff['source_candidates']==source['source_candidate_count']
                assert handoff['mapped_draft_candidates']+handoff['mapped_blocked_lines']==handoff['source_lines']
                assert handoff['source_mapping_verified'] and handoff['executable_requests']==0
                # Real archive, real version/event stream and the same SQL
                # draft replay. No manifest supplied by the test caller.
                with patch.dict(os.environ,key_env):
                    authenticated=j.rehearse_from_archive(conn,archive,scratch,frozen,wid,rev,matching_selection=selection)
                    evidence=authenticated['archive_handoff']
                    assert evidence['archive_authenticated'] and evidence['freshness_against_frozen_source_verified']
                    assert evidence['history_revisions_verified']==rev+1
                    assert evidence['archive_sha256']==archive_hash and evidence['source_sha256']==frozen_hash
                    assert evidence['source_state_sha256']==j.b.state_digest(s)
                    assert authenticated['mapped_current_entry_count']==2 and authenticated['mapped_current_line_count']==5
                    assert authenticated['matching_handoff']==handoff
                    assert authenticated['normalized_rows_persisted']==0 and evidence['temporary_restore_removed']
                    assert not evidence['live_source_freshness_verified'] and not authenticated['production_authorized']
                    reject(j.rehearse_from_archive,conn,archive,scratch,frozen,wid,rev+1)
                    damaged=archives/'tampered.dfb';raw=bytearray(archive.read_bytes());raw[-1]^=1
                    damaged.write_bytes(raw);damaged.chmod(0o600)
                    # Verify authentication rejection before any SQL staging.
                    with patch.object(j,'_stage',side_effect=AssertionError('Tampered archive reached SQL staging')):
                        try:j.rehearse_from_archive(conn,damaged,scratch,frozen,wid,rev)
                        except ValueError:pass
                        else:raise AssertionError('Expected tampered archive refusal')
                    j._empty(conn);j._mapping_registry_absent(conn);j._history_registry_absent(conn)
                    assert not list(scratch.iterdir()) and mp.fingerprint(frozen)==frozen_hash and mp.file_hash(archive)==archive_hash
                assert not handoff['residuals_verified'] and not handoff['write_authorized']
                original_handoff=j._verify_matching_handoff
                def corrupt_handoff(conn,state,plan,company,ids,selection):
                    conn.execute(text('UPDATE '+j.LINE+' SET debit=:bad WHERE id=(SELECT target_line_id FROM '+
                        j.LINE_MAP+' WHERE source_line_id=:sid)'),{'bad':'999999','sid':source['lines'][0]['line_id']})
                    return original_handoff(conn,state,plan,company,ids,selection)
                for bad_selection,bad_manifest in ((dict(selection,revision=rev-1),manifest),(selection,None)):
                    try:j.rehearse(conn,s,wid,rev,history_manifest=bad_manifest,matching_selection=bad_selection)
                    except ValueError:pass
                    else:raise AssertionError('Expected matching handoff rejection')
                    j._empty(conn);j._mapping_registry_absent(conn);j._history_registry_absent(conn)
                with patch.object(j,'_verify_matching_handoff',side_effect=corrupt_handoff):
                    try:j.rehearse(conn,s,wid,rev,history_manifest=manifest,matching_selection=selection)
                    except ValueError:pass
                    else:raise AssertionError('Expected corrupted matching handoff rejection')
                j._empty(conn);j._mapping_registry_absent(conn);j._history_registry_absent(conn)
                with patch.object(j,'_verify_history_mapping_binding',side_effect=ValueError('Synthetic binding rejection')):
                    try:j.rehearse(conn,s,wid,rev,history_manifest=manifest)
                    except ValueError:pass
                    else:raise AssertionError('Expected binding rejection')
                j._empty(conn);j._mapping_registry_absent(conn);j._history_registry_absent(conn)
                reject(j.rehearse,conn,s,wid,rev+1)
                # Check every corruption through the real rehearsal savepoint.
                original=j.verify
                statements=("UPDATE accounting.journal_entry SET label='altered'", "UPDATE accounting.journal_entry SET posting_state='posted'", "UPDATE accounting.journal_entry SET journal_id=999", "UPDATE accounting.journal_entry SET piece_date=NULL", "UPDATE accounting.journal_line SET debit='999' WHERE debit<>'0.0000'", "UPDATE accounting.journal_line SET account_id=999", "UPDATE accounting.journal_line SET entry_id=999 WHERE id=(SELECT min(id) FROM accounting.journal_line)", "UPDATE accounting.journal_line SET project_id=NULL WHERE project_id IS NOT NULL", "UPDATE accounting.journal_line SET cheque_number='1' WHERE cheque_number='000001'", "UPDATE accounting.journal_line SET validation_status='validated'", "DELETE FROM accounting.journal_line WHERE line_number=2")
                for sql in statements:
                    def corrupt(conn,entries,lines):
                        conn.execute(text(sql));return original(conn,entries,lines)
                    with patch.object(j,'verify',side_effect=corrupt):reject(j.rehearse,conn,s,wid,rev)
                    j._empty(conn)
                assert j.rehearse(conn,s,wid,rev)==result
                # Independent mapping refuses divergent input references, duplicate
                # source identities and mismatches even after earlier readback passed.
                original_map=j.verify_source_mapping
                def wrong_map(conn,plan,company,ids):
                    bad=dict(ids);bad[next(iter(bad))]=999999
                    return original_map(conn,plan,company,bad)
                def duplicate_source(conn,plan,company,ids):
                    bad=copy.deepcopy(plan)
                    sid,entry,ls=bad['candidates'][0]
                    ls[0]=(sid,ls[0][1])
                    return original_map(conn,bad,company,ids)
                def wrong_target(conn,plan,company,ids):
                    conn.execute(text("UPDATE accounting.journal_line SET label='wrong mapping'"))
                    return original_map(conn,plan,company,ids)
                for corrupt in (wrong_map,duplicate_source,wrong_target):
                    with patch.object(j,'verify_source_mapping',side_effect=corrupt):
                        reject(j.rehearse,conn,s,wid,rev)
                    j._empty(conn)
                assert j.rehearse(conn,s,wid,rev)==result
                # Corruption must fail and the proposed tables must disappear.
                original_registry=j._verify_mapping_registry
                def corrupt_registry(conn,entries,lines):
                    conn.execute(text("UPDATE "+j.LINE_MAP+" SET source_line_id='wrong source' WHERE target_line_id=(SELECT min(target_line_id) FROM "+j.LINE_MAP+")"))
                    return original_registry(conn,entries,lines)
                with patch.object(j,'_verify_mapping_registry',side_effect=corrupt_registry):
                    reject(j.rehearse,conn,s,wid,rev)
                j._empty(conn);j._mapping_registry_absent(conn)
                assert j.rehearse(conn,s,wid,rev)==result
                original_seal=j._verify_registry_seal
                def corrupt_seal(conn,expected):
                    conn.execute(text("UPDATE "+j.MAP_SEAL+" SET source_revision=source_revision+1"))
                    return original_seal(conn,expected)
                with patch.object(j,'_verify_registry_seal',side_effect=corrupt_seal):
                    reject(j.rehearse,conn,s,wid,rev)
                j._mapping_registry_absent(conn);j._empty(conn)
                assert j.rehearse(conn,s,wid,rev)==result
                # A preexisting official row or altered bridge blocks the recipe.
                for sql in ("INSERT INTO accounting.journal_entry(company_id) SELECT id FROM core.company", "UPDATE ledger_projection.line SET account_id=999"):
                    with conn.begin_nested() as sp:
                        conn.execute(text(sql));reject(j.rehearse,conn,s,wid,rev);sp.rollback()
            with engine.connect() as conn:j._empty(conn)
            # Authenticate and replay the SAME frozen pilot in the combined
            # path as well. This source has journal entries but may have no
            # eligible work-log, document catalogue or review-history rows.
            # The separate combined fixture exercises populated components.
            from backend import combined_transaction_rehearsal as combined
            from tests.test_combined_transaction_rehearsal_v4rc22 import install_local_components
            install_local_components(engine)
            with patch.dict(os.environ,key_env):
                snap=mp.full_snapshot(frozen)
                bindings={name:dict(workspace_id=wid,source_digest=module.digest(snap,wid),links=[])
                    for name,(module,_) in combined.COMPONENTS.items()}
                expected,_=combined.prepare(snap,wid,bindings)
                with engine.begin() as conn:
                    acl=combined._acl(conn)
                    got=combined.rehearse_from_archive(conn,archive,scratch,frozen,wid,rev,bindings,
                        matching_selection=selection)
                    evidence=got['archive_handoff']
                    assert got['staged_tables']==6 and got['staged_registry_tables']==4 and got['rollback_verified']
                    assert got['source_state_sha256']==j.b.state_digest(s) and got['source_revision']==rev
                    assert evidence['archive_authenticated'] and evidence['freshness_against_frozen_source_verified']
                    assert evidence['history_revisions_verified']==rev+1 and evidence['temporary_restore_removed']
                    assert evidence['archive_sha256']==archive_hash and evidence['source_sha256']==frozen_hash
                    assert not got['production_authorized'] and got['normalized_rows_persisted']==0
                    jp=got['components']['journal']
                    assert jp['mapped_current_entry_count']==2 and jp['mapped_current_line_count']==5
                    assert jp['matching_handoff']['executable_requests']==0
                    assert all(got['components'][k]['rows_checked']==len(expected[k]['rows']) for k in expected)
                    bad=copy.deepcopy(bindings);bad['document_metadata']['source_digest']='0'*64
                    with patch.object(combined,'_stage',side_effect=AssertionError('Invalid binding reached SQL staging')):
                        reject(combined.rehearse_from_archive,conn,archive,scratch,frozen,wid,rev,bad)
                    reject(combined.rehearse_from_archive,conn,archive,scratch,frozen,wid,rev+1,bindings)
                    with patch.object(combined,'_stage',side_effect=AssertionError('Tampered archive reached SQL staging')):
                        reject(combined.rehearse_from_archive,conn,damaged,scratch,frozen,wid,rev,bindings)
                    combined._empty(conn);j._mapping_registry_absent(conn);j._history_registry_absent(conn)
                    assert combined._acl(conn)==acl
                    assert mp.fingerprint(frozen)==frozen_hash and mp.file_hash(archive)==archive_hash
                    assert not list(scratch.iterdir())
        local_transaction_adapter(s,wid,rev,exercise)
        assert s==before
        disk=create_engine('sqlite:///'+str(Path(td)/'forbidden.sqlite'))
        with disk.begin() as conn:reject(j._guard,conn)
        disk.dispose();c._engine.dispose();c._engine=None
    print('PASS normalized journal draft replay: two balanced entries, five lines, analytical references and exact text; six unrepresentable fields, reversal pair, duplicate source, eleven corruptions, stale source, occupied target and rollback.')
    bank_fixture()
    print('SKIP PostgreSQL normalized journal rehearsal: run isolated v4-migration profile')

if __name__=='__main__':main()
