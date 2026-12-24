"""RC11: actual V4 imports, preserved exclusions and normalized recipe readback.
SQLite target is a query/transaction fixture, not a PostgreSQL certification.
"""
import copy
import os
import sys
import tempfile
from pathlib import Path
from decimal import Decimal
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import collaboration as c, unified_projection as u, unified_read as reader
from backend import cutover_readiness as cut, asset_projection as assets, migration_readback as migration, import_projection as ip
from backend.asset_import import ASSET_HEADER, MOVEMENT_HEADER
from tests.test_operational_bi_v4rc8 import populate
from tests.test_unified_projection_rc312 import local_transaction_adapter
from tests.test_records import row, H
from tools.audit_cloud7 import build_inventory


def exercise_durable_registry(engine,state,wid,rev,manifest):
    """Physical commit/reconnect proof, exclusively on the disposable local PG profile."""
    from backend import normalized_journal_rehearsal as j
    from sqlalchemy.exc import DBAPIError
    if engine.dialect.name!='postgresql':raise ValueError('PostgreSQL required')
    from backend import journal_persistence as durable
    plan=j.prepare(state,wid,rev)
    with engine.begin() as conn:
        conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
        staged=durable._stage_snapshot(conn,state,wid,rev,manifest)
        company=staged['company'];ids=staged['ids'];baseline=staged['baseline']
        entries=staged['entries'];lines=staged['lines'];bank=staged['bank']
        em=staged['entry_map'];lm=staged['line_map'];seal=staged['seal'];history=staged['history']
    # The outer commit is intentional ONLY in this isolated test. Dispose the
    # pool so the following transaction uses a fresh physical connection.
    engine.dispose()
    try:
        with engine.begin() as conn:
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            j._guard(conn)
            with conn.begin_nested():
                j.verify(conn,entries,lines);j.verify_bank(conn,bank)
                assert j._resolve_source_mapping(conn,plan,company,ids)==(em,lm)
                j._verify_mapping_registry(conn,em,lm)
                j._verify_registry_seal(conn,seal);j._verify_history_rows(conn,history)
                assert j._verify_history_mapping_binding(conn,manifest,wid,rev)['history_mapping_fk_verified']
            assert (len(entries),len(lines),len(bank),len(history))==(3,6,1,2)
            from backend import journal_persistence_readback as persisted
            independent=persisted.verify_persisted(conn,state,wid,rev,manifest)
            assert independent['entry_rows_verified']==3 and independent['line_rows_verified']==6
            assert independent['bank_rows_verified']==1 and independent['history_revisions_verified']==2
            assert independent['mapping_sha256']==seal['mapping_sha256']
            assert independent['read_only'] and independent['seal_triggers_present']==5
            assert independent['bank_source_ids_verified'] == 1
            assert independent['bank_mapping_sha256'] == staged['bank_mapping_sha256']
            source_match = next(r for r in state['rows'][j.RECON] if not r.get('deleted'))
            bank_link = conn.execute(text('SELECT * FROM ' + persisted.BANK_MAP)).mappings().one()
            assert bank_link['source_reconciliation_id'] == source_match['id']
            assert bank_link['target_reconciliation_id'] == next(iter(bank))
            assert bank_link['source_transaction_id'] == source_match['values']['bank_transaction_id']
            assert bank_link['source_line_id'] == source_match['values']['journal_line_id']
            assert bank_link['target_line_id'] == next(iter(bank.values()))['journal_line_id']
            assert bank_link['target_transaction_id'] == next(iter(bank.values()))['bank_transaction_id']
            # An equal amount cannot substitute for the original source or target ID.
            for field, replacement in [('source_reconciliation_id','wrong'), ('target_reconciliation_id',-1)]:
                try:
                    persisted._verify_bank_map(conn, [dict(bank_link, **{field:replacement})])
                except ValueError as exc:
                    assert 'registry mismatch' in str(exc)
                else:
                    raise AssertionError('Substituted bank identity accepted')
            assert source_match['id'] not in independent.values()
            assert not independent['archive_authenticated'] and not independent['production_authorized']
            from backend import matching_persistence_preview as mp
            # Classification fixture only; no assumption that source rows
            # in this migration dataset are eligible for actual matching.
            sim=dict(pairs=[dict(debit_line_id='d',credit_line_id='c',amount='10.00'),
                            dict(debit_line_id='d',credit_line_id='missing',amount='5.00')],
                     total_proposed='15.00')
            maps=[dict(source_line_id='d',target_line_id=1,target_entry_id=1),
                  dict(source_line_id='c',target_line_id=2,target_entry_id=2)]
            bound=mp._bind_pairs(sim,maps)
            assert bound['mapped_draft_pairs']==1 and bound['preserved_source_pairs']==1
            assert bound['mapped_gross_amount']=='10.00' and bound['preserved_gross_amount']=='5.00'
            assert bound['executable_requests']==0 and not bound['write_authorized']
            assert 'target_line_id' not in str(bound)
            try:mp._bind_pairs(sim,maps+[dict(maps[0])])
            except ValueError:pass
            else:raise AssertionError('Duplicate mapping accepted')
            try:persisted.verify_persisted(conn,state,wid,rev+1,manifest)
            except ValueError:pass
            else:raise AssertionError('Stale persisted revision accepted')
        with engine.begin() as conn:
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
            j._guard(conn)
            # Duplicate publication is rejected, and both seals survive commit.
            try:j._empty(conn)
            except ValueError:pass
            else:raise AssertionError('Occupied journal target accepted')
            for statement in ('INSERT INTO {t} SELECT * FROM {t}', 'UPDATE {t} SET source_revision=0',
                              'DELETE FROM {t}', 'TRUNCATE TABLE {t}'):
                sp=conn.begin_nested()
                try:
                    conn.execute(text(statement.format(t=persisted.BANK_MAP)))
                except DBAPIError as exc:
                    assert exc.orig.sqlstate == '55000'
                else:
                    raise AssertionError('Committed bank identity accepted mutation')
                finally:
                    sp.rollback()
            for table,column in ((j.MAP_SEAL,'singleton'),(j.HISTORY_TABLE,'source_revision')):
                sp=conn.begin_nested()
                try:conn.execute(text('UPDATE '+table+' SET '+column+'='+column))
                except DBAPIError as exc:
                    assert (getattr(exc.orig,'sqlstate',None) or getattr(exc.orig,'pgcode',None))=='55000'
                else:raise AssertionError('Committed seal accepted mutation')
                finally:sp.rollback()
    finally:
        # Fail closed on unexpected rows. The isolated runner removes its own
        # disposable volume on failure. Never use CASCADE or truncate data.
        with engine.begin() as conn:
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
            j._guard(conn)
            j.verify(conn,entries,lines);j.verify_bank(conn,bank)
            j._verify_registry_seal(conn,seal);j._verify_history_rows(conn,history)
            for table in (persisted.BANK_MAP,j.MAP_SEAL,j.LINE_MAP,j.ENTRY_MAP,j.HISTORY_TABLE):
                conn.execute(text('DROP TABLE '+table))
            for fn in (j.MAP_GUARD,j.HISTORY_GUARD):conn.execute(text('DROP FUNCTION '+fn+'()'))
            for table,rows in ((j.RECON,bank),(j.LINE,lines),(j.ENTRY,entries)):
                for key in rows:
                    assert conn.execute(text('DELETE FROM '+table+' WHERE company_id=:c AND id=:i'),
                        {'c':company,'i':key}).rowcount==1
            j._empty(conn);j._mapping_registry_absent(conn);j._history_registry_absent(conn)
            assert reader.read_verified(conn,state,wid,rev)==baseline
    engine.dispose()
    with engine.begin() as conn:
        conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
        j._guard(conn);j._empty(conn);j._mapping_registry_absent(conn);j._history_registry_absent(conn)
        assert reader.read_verified(conn,state,wid,rev)==baseline
        assert conn.execute(text('SELECT to_regclass(:name)'), {'name': persisted.BANK_MAP}).scalar_one() is None
    print('PASS bank source and target identities sealed across PostgreSQL reconnect')
    print('PASS physical PostgreSQL commit, reconnect, sealed mappings and exact cleanup; synthetic drafts only')


def run():
    if '--postgres' in sys.argv:
        from tests.test_federated_transaction_rehearsal_v4rc22 import secondary_source
        secondary,other=secondary_source()
    with tempfile.TemporaryDirectory() as td:
        db, _, cl, wid, url, _ = populate(td)
        a, e = cl['admin'], cl['editor']
        def current(): return a.get(url).raise_for_status().json()
        raw = current()
        p = u.prepare(raw['state'], wid, raw['revision'])
        assert p['report']['coverage']['active'] == 44
        assert p['report']['coverage']['projected'] == 35
        assert p['report']['journal_reference_coverage']['projected'] == 2
        assert p['report']['journal_reference_coverage']['used_by_approved_entries'] == 0
        assert p['report']['coverage']['import_receipt_rows_outside_projection'] == 0
        assert p['report']['ledger_excluded_entries'] == 3
        assert p['report']['ledger_excluded_lines'] == 6
        for entry in raw['state']['rows']['accounting.journal_entry']:
            for who, action in ((e,'submit'), (a,'review'), (a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+entry['id']+'/action', headers=H,
                         json={'revision':current()['revision'], 'action':action}).raise_for_status()
        raw = current()
        raw['state']['rows']['accounting.account'].append(row('asset-account',dict(code='2355',name='Materiel fictif',account_class='2',nature='asset',active=True),'co'))
        e.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).raise_for_status()
        def commit(kind, data, **extra):
            b = dict(revision=current()['revision'],kind=kind,year_id='fy',source_reference='Synthetic '+kind,csv_text=data,**extra)
            p = e.post(url+'/import-center/preview',headers=H,json=b).raise_for_status().json()
            return e.post(url+'/import-center/commit',headers=H,json={**b,'preview_sha256':p['preview_sha256'],'confirm_source':True}).raise_for_status().json()
        asset_csv = ';'.join(ASSET_HEADER)+'\nA001;Machine fictive;Materiel;2355;F001;2026-01-03;2026-01-15;1300;100;12;linear_monthly;0;0\nA002;Actif historique;Materiel;2355;;2025-01-01;2025-01-05;1000;0;24;linear_monthly;500;0\n'
        assert commit('assets',asset_csv)['created'] == {assets.ASSET:2}
        for who, stage in ((e,'submitted'),(a,'reviewed'),(a,'approved')):
            raw=current();changes=[]
            for r in raw['state']['rows'][assets.ASSET]:
                r['status']=stage
                changes.append(dict(form_code=assets.ASSET,record=r,expected_revision=raw['row_revisions'][r['id']]))
            who.patch(url+'/records',headers=H,json=dict(base_revision=raw['revision'],changes=changes)).raise_for_status()
        movement_csv=';'.join(MOVEMENT_HEADER)+'\nA002;2026-02-10;disposal;500;450;Cession fictive\n'
        assert commit('asset_movements',movement_csv,period_id='wrong-period')['created']=={assets.MOVEMENT:1}
        raw=current();s,rev=raw['state'],raw['revision'];p=u.prepare(s,wid,rev);r=p['report'];cov=r['coverage']
        assert r['assets']['counts']=={assets.ASSET:2,assets.MOVEMENT:1}
        assert r['approved_entries']==3 and r['approved_lines']==6
        assert cov['unmapped']==cov['import_receipt_rows_outside_projection']==0
        assert r['import_history']['counts']=={'imports.batch':7}
        assert cov['projected']==cov['active']
        assert all(x['values']['validation_status']=='draft' for x in p['assets']['rows'])
        assert cut.inventory(s,wid,rev)['totals']['projection_candidate']==cov['projected']
        assert not r['production_authorized'] and not r['full_migration']
        assert a.get(url+'/unified-projection').raise_for_status().json()==r
        assert e.get(url+'/unified-projection').status_code==403
        for form,key,value in [(assets.ASSET,'supplier_id','asset-account'),(assets.ASSET,'acquisition_cost','10'),(assets.ASSET,'project_id','missing'),(assets.MOVEMENT,'period_id','missing'),(assets.MOVEMENT,'amount','0')]:
            bad=copy.deepcopy(s);bad['rows'][form][0]['values'][key]=value
            try:u.prepare(bad,wid,rev);raise AssertionError('Invalid asset accepted: '+key)
            except ValueError:pass
        inventory=build_inventory()
        for rr in migration.business_rows(p):
            fields=set(migration.expected_values(rr,{x['source_id']:i+1 for i,x in enumerate(migration.mapped_rows(p))},1,1,p['legacy']['company_links']))
            assert fields<=set(inventory.tables[rr['table']]['columns']),(rr['table'],fields-set(inventory.tables[rr['table']]['columns']))
        for table, refs in assets.REFERENCES.items():
            for field,target in refs.items():
                assert (table,('company_id',field),target,('company_id','id')) in inventory.fks
        def readback(engine):
            with engine.connect() as conn:
                proof=reader.read_verified(conn,s,wid,rev)
                report=proof['evidence']['migration_readback']
                assert report['rows_by_table'][assets.ASSET]==2 and report['rows_by_table'][assets.MOVEMENT]==1
                assert report['tables_checked']==99
                assert proof['journal_total']==6
                assert sum(Decimal(x['debit']) for x in proof['journal'])==sum(Decimal(x['credit']) for x in proof['journal'])
                assert conn.execute(text('SELECT count(*) FROM operations.fixed_asset WHERE validation_status=\'draft\'')).scalar_one()==2
                assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0
            for stmt in ("UPDATE operations.fixed_asset SET acquisition_cost='999'", "UPDATE operations.asset_movement SET asset_id=999", "UPDATE operations.asset_movement SET sale_proceeds='499'", "UPDATE treasury.bank_transaction SET cheque_number='12'", "UPDATE accounting.balance_line SET closing_debit='999'"):
                with engine.begin() as conn:
                    tx=conn.begin_nested()
                    assert conn.execute(text(stmt)).rowcount>0
                    try:reader.read_verified(conn,s,wid,rev);raise AssertionError('Changed target accepted')
                    except ValueError:pass
                    finally:tx.rollback()
            print('PASS RC11 independent mapped readback:',report['tables_checked'],'tables;',report['rows_checked'],'rows;',report['fields_checked'],'fields')
        local_transaction_adapter(s,wid,rev,readback=readback)
        from tests.test_treasury_projection_v4rc22 import add_treasury
        from backend import treasury_projection as treasury
        from tests.test_analysis_projection_v4rc22 import add_analysis
        from backend import analysis_projection as analysis
        from tests.test_financial_projection_v4rc22 import add_financial
        from tests.test_commercial_projection_v4rc22 import add_commercial
        from tests.test_governance_projection_v4rc22 import add_governance
        from tests.test_property_projection_v4rc22 import add_property
        from tests.test_reporting_projection_v4rc22 import add_reporting
        pg_state=add_reporting(add_property(add_governance(add_commercial(add_financial(add_analysis(add_treasury(copy.deepcopy(s))))))))
        from tests.test_accounting_projection_v4rc22 import add_accounting
        pg_state=add_accounting(pg_state)
        from tests.test_mission_projection_v4rc22 import add_mission
        pg_state=add_mission(pg_state)
        next(t for t in pg_state['rows']['workflow.task'] if t['id']=='task-test')['pilot_assignee']='synthetic-pilot-user'
        from backend import accounting_cutover_preflight as accounting_preflight
        from tests.test_accounting_cutover_preflight_v4rc22 import fixture as preflight_fixture, OK_B, OK_R
        pg_state=preflight_fixture(pg_state,wid,rev)
        preflight=accounting_preflight.inspect(pg_state,wid,rev)
        assert preflight['analysis_basis']['counts']=={OK_B:1} and preflight['bank_reconciliation']['counts']=={OK_R:1}
        # Separate identity-bound work log: deliberately NOT part of the unified
        # projection. This synthetic source has an explicit local/user link.
        from backend import identity_migration as identity
        pg_state['rows'][identity.FORM]=[row('pg-work-log',dict(task_id='task-test',collaborator_id='mission-collaborator',work_date='2026-02-05',summary='Recette documentaire',minutes=0),'co','fy')]
        raw_mapping='{"value":9007199254740993.1234567890123456789,"cheque":"000012"}'
        pg_state['rows']['imports.batch'].append(row('synthetic-pg-batch',dict(format='csv',target_code='synthetic.pg',mapping=raw_mapping,row_count=1,error_count=1,state='failed'),'co','fy'))
        pg_state['rows']['imports.row_error']=[row('synthetic-pg-error',dict(batch_id='synthetic-pg-batch',row_number=1,error_code='TEST',message='Synthetic error',raw_values=raw_mapping),'co','fy')]
        identity_fixture={'workspaces':{wid:{'state':pg_state,'revision':rev}},'tables':{},'identity':{'users':{'synthetic-pilot-user':{'active':True,'admin':False}},'memberships':[(wid,'synthetic-pilot-user','editor')],'actor_counts':{}}}
        identity_binding={'workspace_id':wid,'source_digest':identity.digest(identity_fixture,wid),'links':[{'directory_id':'mission-collaborator','pilot_user_id':'synthetic-pilot-user','external_subject':'rc22-synthetic-worklog'}]}
        identity_plan=identity.prepare(identity_fixture,wid,identity_binding)
        assert identity_plan['report']['counts']=={'source_rows':1,'candidate_rows':1} and identity_plan['source_state_sha256']==u.b.state_digest(pg_state)
        from backend import document_migration as documents
        from tests.test_document_migration_v4rc22 import synthetic_fixture
        document_plan=synthetic_fixture(pg_state,wid,rev)
        assert document_plan['report']['counts']=={'source_rows':1,'candidate_rows':1}
        from backend import review_migration as reviews
        from tests.test_review_migration_v4rc22 import synthetic_fixture as review_fixture
        review_plan=review_fixture(pg_state,wid,rev)
        assert review_plan['report']['counts']=={'source_rows':1,'candidate_rows':1}
        # Work-log and document provenance must use the same source revision and contents.
        identity_binding['source_digest']=identity.digest(identity_fixture,wid)
        identity_plan=identity.prepare(identity_fixture,wid,identity_binding)
        document_plan=synthetic_fixture(pg_state,wid,rev)
        assert document_plan['source_state_sha256']==review_plan['source_state_sha256']==identity_plan['source_state_sha256']
        # Always exercise the full fixture plan locally; only the physical PG
        # transaction requires the dedicated disposable server.
        full=u.prepare(pg_state,wid,rev)
        assert len(migration.business_rows(full))==114, len(migration.business_rows(full))
        assert not full['report']['analysis_history']['excluded'], full['report']['analysis_history']
        assert full['report']['analysis_history']['counts']==dict.fromkeys(analysis.TABLES,1)
        if '--postgres' in sys.argv:
            assert os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1'
            assert os.getenv('PGHOST')=='127.0.0.1' and os.getenv('PGDATABASE')=='diavifin_test_rc301_v4_migration'
            target=URL.create('postgresql+psycopg',username=os.environ['PGUSER'],password=os.environ['PGPASSWORD'],host=os.environ['PGHOST'],port=int(os.environ['PGPORT']),database=os.environ['PGDATABASE'])
            result=u.apply_synthetic(pg_state,wid,rev,target,org_code='V4_RC11_RECIPE')
            assert result['report']['migration_readback']['rows_checked']==114
            engine=create_engine(target,hide_parameters=True)
            try:
                with engine.begin() as conn:
                    conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
                    checked=reader.read_verified(conn,pg_state,wid,rev)
                    accounting_proof=accounting_preflight.verify_recipe(conn,pg_state,wid,rev)
                    assert accounting_proof['postgresql_executed'] and accounting_proof['verified_projected_journal_lines']==6 and not any(accounting_proof['target_rows'].values())
                    assert checked['evidence']['migration_readback']['rows_by_table'][assets.ASSET]==2
                    assert checked['evidence']['migration_readback']['rows_by_table'][assets.MOVEMENT]==1
                    assert checked['journal_total']==6
                    assert all(checked['evidence']['migration_readback']['rows_by_table'][table]==1 for table in treasury.TABLES)
                    assert all(checked['evidence']['migration_readback']['rows_by_table'][table]==1 for table in analysis.TABLES)
                    assert conn.execute(text('SELECT reference FROM legal.agreement')).scalar_one()=='000012'
                    assert conn.execute(text('SELECT probability FROM legal.litigation')).scalar_one()==Decimal('0.12345678')
                    assert conn.execute(text('SELECT active FROM risk.control')).scalar_one() is False
                    assert conn.execute(text('SELECT fx_rate_to_base FROM valuation.cash_flow')).scalar_one()==Decimal('10.1234567890')
                    assert conn.execute(text('SELECT volume FROM planning.revenue_driver')).scalar_one()==Decimal('100.123456')
                    assert conn.execute(text('SELECT reference FROM tax.return_header')).scalar_one()=='000019'
                    assert conn.execute(text('SELECT shares FROM core.shareholder')).scalar_one()==9007199254740993
                    assert conn.execute(text('SELECT fx_rate_to_base FROM operations.cost_detail')).scalar_one()==Decimal('10.1234567890')
                    assert conn.execute(text('SELECT recurring FROM operations.cost_detail')).scalar_one() is False
                    assert conn.execute(text('SELECT investee_company_id FROM core.participation')).scalar_one() is None
                    assert conn.execute(text('SELECT cheque_number FROM treasury.cheque')).scalar_one()=='000012'
                    assert conn.execute(text('SELECT annual_rate FROM treasury.financing')).scalar_one()==Decimal('0.03245678')
                    from tests.test_reporting_projection_v4rc22 import MANIFEST, CONFIG
                    assert conn.execute(text('SELECT code FROM reporting.kpi_definition')).scalar_one()=='000007'
                    assert conn.execute(text('SELECT value FROM reporting.kpi_result')).scalar_one()==Decimal('-1234.1234')
                    assert ip.equal_json(conn.execute(text('SELECT CAST(input_manifest AS TEXT) FROM reporting.kpi_result')).scalar_one(),MANIFEST)
                    assert conn.execute(text('SELECT random_seed FROM planning.simulation_run')).scalar_one()==-9007199254740993
                    assert ip.equal_json(conn.execute(text('SELECT CAST(config AS TEXT) FROM reporting.dashboard_template')).scalar_one(),CONFIG)
                    assert conn.execute(text('SELECT allocation_ratio FROM accounting.mapping_rule')).scalar_one()==Decimal('0.87543210')
                    assert conn.execute(text('SELECT delta FROM accounting.adjustment')).scalar_one()==Decimal('-50.0001')
                    assert conn.execute(text('SELECT m.code,m.coordinator_id,t.assigned_to,t.validation_status FROM workflow.task t JOIN workflow.mission m ON (t.company_id,t.fiscal_year_id,t.mission_id)=(m.company_id,m.fiscal_year_id,m.id)')).one()==('000012',None,None,'draft')
                    actual=conn.execute(text("SELECT CAST(b.mapping AS TEXT), CAST(e.raw_values AS TEXT) FROM imports.batch b JOIN imports.row_error e ON e.batch_id=b.id WHERE b.target_code='synthetic.pg'")).one()
                    assert all(ip.equal_json(x,raw_mapping) for x in actual)
                # Rehearse the normalized journal and dependent bank allocation
                # in one rollback-only savepoint; do not post or persist rows.
                from backend import normalized_journal_rehearsal as normalized_journal
                with engine.connect() as conn:
                    tx=conn.begin()
                    try:
                        conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
                        replay=normalized_journal.rehearse(conn,pg_state,wid,rev)
                        assert replay['registry_schema_rehearsed'] and replay['registry_postgresql_fks_declared']
                        assert replay['registry_entry_rows_verified']==replay['entries_verified']
                        assert replay['registry_line_rows_verified']==replay['lines_verified']
                        assert not replay['registry_persisted'];normalized_journal._mapping_registry_absent(conn)
                        assert replay['registry_seal_verified'] and replay['registry_revision_verified']
                        assert replay['registry_mutations_blocked']==12 and replay['registry_single_snapshot']
                        assert not replay['registry_history_migration_supported']
                        assert replay['postgresql_executed'] and replay['rolled_back'] and not replay['official_posting']
                        assert replay['entries_verified']==3 and replay['lines_verified']==6 and replay['bank_rows_verified']==1,replay
                        assert replay['normalized_rows_persisted']==0
                        # Synthetic two-version schema fixture, not evidence
                        # authenticating the prior state or historical approvals.
                        from backend.normalized_bridge import state_digest
                        n=sum(len(pg_state['rows'].get(form,[])) for form in
                            (normalized_journal.ENTRY,normalized_journal.LINE))
                        revisions=[dict(source_revision=rev-1,source_state_sha256='a'*64,
                            previous_revision=None,previous_state_sha256=None,journal_row_count=n,journal_event_count=0),
                            dict(source_revision=rev,source_state_sha256=state_digest(pg_state),
                            previous_revision=rev-1,previous_state_sha256='a'*64,journal_row_count=n,journal_event_count=0)]
                        manifest=dict(workspace_id=wid,revisions=revisions)
                        manifest['manifest_sha256']=state_digest(manifest)
                        hist=normalized_journal.rehearse_history_manifest(conn,pg_state,wid,rev,manifest)
                        assert hist['history_revisions_verified']==2 and hist['history_schema_rehearsed']
                        assert hist['history_postgresql_fks_declared'] and hist['history_predecessor_fk_rejection_verified']
                        assert hist['rolled_back'] and not hist['history_persisted'] and not hist['archive_authenticated_by_target']
                        assert hist['history_seal_verified'] and hist['history_mutations_blocked']==4
                        linked=normalized_journal.rehearse(conn,pg_state,wid,rev,history_manifest=manifest)
                        assert linked['history_seal_verified'] and linked['history_mapping_head_bound'] and linked['history_mapping_fk_verified']
                        assert linked['history_mutations_blocked']==4 and linked['registry_mutations_blocked']==12
                        assert linked['mapped_current_entry_count']==3 and linked['mapped_current_line_count']==6
                        assert linked['rolled_back'] and not linked['history_persisted'] and not linked['durable_target_mapping_created']
                        normalized_journal._mapping_registry_absent(conn);normalized_journal._history_registry_absent(conn)
                        for key,value in (('previous_state_sha256','b'*64),('source_state_sha256','b'*64),('journal_row_count',n+1)):
                            bad=copy.deepcopy(manifest)
                            bad['revisions'][-1][key]=value
                            bad['manifest_sha256']=state_digest(dict(workspace_id=wid,revisions=bad['revisions']))
                            try:normalized_journal.rehearse_history_manifest(conn,pg_state,wid,rev,bad)
                            except ValueError:pass
                            else:raise AssertionError('Invalid history manifest accepted')
                            normalized_journal._history_registry_absent(conn)
                        assert not any(accounting_preflight.verify_recipe(conn,pg_state,wid,rev)['target_rows'].values())
                    finally:tx.rollback()
                # Provision ONLY a synthetic identity and ACL in a rollback
                # transaction, then exercise the actual PostgreSQL work-log
                # column types, composite FKs and independent readback. The
                # source never grants a right and no test data survives.
                with engine.connect() as conn:
                    tx=conn.begin()
                    try:
                        conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
                        co,org=conn.execute(text('SELECT id,organization_id FROM core.company')).one()
                        uid=conn.execute(text("INSERT INTO core.app_user(external_subject,email,display_name) VALUES('rc22-synthetic-worklog','worklog@example.invalid','Synthetic work-log user') RETURNING id")).scalar_one()
                        conn.execute(text("INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(:o,:u,'analyst')"),{'o':org,'u':uid})
                        conn.execute(text("INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(:o,:c,:u,'analyst')"),{'o':org,'c':co,'u':uid})
                        company,values=identity.target_values(conn,identity_plan)
                        assert company==co and values[0]['collaborator_id']==uid
                        expected=identity._insert_synthetic(conn,company,values)
                        assert identity.verify(conn,company,expected)=={'rows_checked':1,'fields_checked':14}
                        with conn.begin_nested() as sp:
                            conn.execute(text("UPDATE workflow.work_log SET summary='Altered' WHERE company_id=:c"),{'c':co})
                            try:identity.verify(conn,company,expected);raise AssertionError('Changed PostgreSQL work log accepted')
                            except ValueError:pass
                            sp.rollback()
                    finally:tx.rollback()
                with engine.connect() as conn:
                    tx=conn.begin()
                    try:
                        conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
                        conn.execute(text('LOCK TABLE documents.document IN ACCESS EXCLUSIVE MODE'))
                        company,values=documents.target_values(conn,document_plan)
                        assert company==co and len(values)==1
                        expected=documents._insert_synthetic(conn,company,values)
                        assert documents.verify(conn,company,expected)=={'rows_checked':1,'fields_checked':15}
                        with conn.begin_nested() as sp:
                            conn.execute(text("UPDATE documents.document SET title='Altered' WHERE company_id=:c"),{'c':co})
                            try:documents.verify(conn,company,expected);raise AssertionError('Changed PostgreSQL document accepted')
                            except ValueError:pass
                            sp.rollback()
                    finally:tx.rollback()
                with engine.connect() as conn:
                    tx=conn.begin()
                    try:
                        conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
                        conn.execute(text('LOCK TABLE workflow.review_event IN ACCESS EXCLUSIVE MODE'))
                        uid=conn.execute(text("INSERT INTO core.app_user(external_subject,email,display_name) VALUES('rc22-synthetic-review','review@example.invalid','Synthetic review actor') RETURNING id")).scalar_one()
                        conn.execute(text("INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(:o,:u,'analyst')"),{'o':org,'u':uid})
                        conn.execute(text("INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(:o,:c,:u,'analyst')"),{'o':org,'c':co,'u':uid})
                        company,values=reviews.target_values(conn,review_plan)
                        assert company==co and len(values)==1 and values[0]['actor_id']==uid
                        status=lambda:conn.execute(text('SELECT validation_status FROM operations.invoice WHERE company_id=:c AND id=:i'),{'c':co,'i':values[0]['record_id']}).scalar_one()
                        assert status()=='draft'
                        expected=reviews._insert_synthetic(conn,company,values)
                        assert reviews.verify(conn,company,expected)=={'rows_checked':1,'fields_checked':9}
                        with conn.begin_nested() as sp:
                            conn.execute(text("UPDATE workflow.review_event SET record_id=record_id+1 WHERE company_id=:c"),{'c':co})
                            try:reviews.verify(conn,company,expected);raise AssertionError('Changed PostgreSQL review event accepted')
                            except ValueError:pass
                            sp.rollback()
                        assert status()=='draft'
                    finally:tx.rollback()
                with engine.connect() as conn:
                    assert conn.execute(text('SELECT count(*) FROM workflow.review_event')).scalar_one()==0
                    assert conn.execute(text("SELECT count(*) FROM core.app_user WHERE external_subject='rc22-synthetic-review'")).scalar_one()==0
                    assert conn.execute(text('SELECT count(*) FROM documents.document')).scalar_one()==0
                    assert conn.execute(text('SELECT count(*) FROM workflow.work_log')).scalar_one()==0
                    assert conn.execute(text("SELECT count(*) FROM core.app_user WHERE external_subject='rc22-synthetic-worklog'")).scalar_one()==0
                # Shared transaction: all six staged tables coexist before
                # readback, and no synthetic rows or new ACL survive rollback.
                from tests.test_combined_transaction_rehearsal_v4rc22 import fixture as combined_fixture, exercise as combined_exercise, WORK_SUBJECT, REVIEW_SUBJECT
                snap,bindings=combined_fixture(pg_state,wid,rev)
                assert snap['workspaces'][wid]['state']==pg_state
                with engine.connect() as conn:
                    tx=conn.begin()
                    try:
                        conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
                        for subject in (WORK_SUBJECT,REVIEW_SUBJECT):
                            uid=conn.execute(text("INSERT INTO core.app_user(external_subject,email,display_name) VALUES(:s,:e,'Synthetic combined recipe actor') RETURNING id"),{'s':subject,'e':subject+'@example.invalid'}).scalar_one()
                            conn.execute(text("INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(:o,:u,'analyst')"),{'o':org,'u':uid})
                            conn.execute(text("INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(:o,:c,:u,'analyst')"),{'o':org,'c':co,'u':uid})
                        result=combined_exercise(conn,snap,wid,bindings,faults=True)
                        assert result['postgresql_executed'] and result['rollback_verified']
                        from tests.test_federated_transaction_rehearsal_v4rc22 import overlay,exercise as federated_exercise
                        joined,global_binding=overlay(snap,wid,secondary,other)
                        fed=federated_exercise(conn,joined,wid,bindings,global_binding,faults=True)
                        assert fed['postgresql_executed'] and fed['rollback_verified']
                    finally:tx.rollback()
                with engine.connect() as conn:
                    assert conn.execute(text('SELECT count(*) FROM core.app_user WHERE external_subject IN (:a,:b)'),{'a':WORK_SUBJECT,'b':REVIEW_SUBJECT}).scalar_one()==0
                exercise_durable_registry(engine,pg_state,wid,rev,manifest)
                print('PASS actual PostgreSQL V4 migration subset, identity-bound work log, document metadata and review-history rollback and independent readback')
            finally:engine.dispose()
        else:print('SKIP PostgreSQL V4 migration: dedicated profile not executed')
        assert current()['revision']==rev
        print('PASS RC11 real V4 imports: active',cov['active'],'projected',cov['projected'],'preserved import receipts',cov['unmapped'],'asset rows',r['assets']['counts'],'journal lines',r['approved_lines'])
        c._engine.dispose();c._engine=None

if __name__=='__main__':run()
