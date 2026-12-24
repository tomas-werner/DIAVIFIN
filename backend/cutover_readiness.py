"""RC32.1H: offline pre-cutover evidence and isolated rollback rehearsal.
Never changes the source, switches databases, grants rights or posts entries.
A verified rehearsal is not a production authorization.
"""
import argparse
import collections
import hashlib
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from . import normalized_bridge as bridge, unified_projection as projection
from . import unified_read, accounting_ledger as ledger
from .migration_readback import mapped_rows
from .restore_copy import verify, restore_copy
from .recovery_drill import fingerprint

VERSION = '3.0 RC32.1H'


def inventory(state, workspace, revision):
    """Explain row coverage, not just table count. No names or values exported."""
    plan = projection.prepare(state, workspace, revision)
    mapped = {r['source_id'] for r in mapped_rows(plan)}
    mapped |= {r['source_entry_id'] for r in plan['ledger']['entries']}
    mapped |= {r['source_line_id'] for r in plan['ledger']['lines']}
    forms = {}
    totals = collections.Counter()
    for form, rows in sorted(state['rows'].items()):
        counts = collections.Counter()
        for row in rows:
            if row.get('deleted'):
                action = 'archived_preserve'
            elif row['id'] in mapped:
                action = 'projection_candidate'
            elif form in (ledger.ENTRY, ledger.LINE):
                action = 'ledger_excluded_preserve'
            else:
                action = 'unmapped_preserve'
            counts[action] += 1
            totals[action] += 1
        if rows:
            forms[form] = dict(counts)
    expected = plan['report']['coverage']
    if (totals['projection_candidate'] != expected['projected'] or totals['archived_preserve'] != expected['archived'] or totals['ledger_excluded_preserve'] + totals['unmapped_preserve'] != expected['unmapped'] or sum(totals.values()) != sum(map(len, state['rows'].values()))):
        raise ValueError('Inventaire source non reconcilie.')
    from .accounting_cutover_preflight import inspect as accounting_preflight
    accounting_dependencies = accounting_preflight(state, workspace, revision, plan=plan)
    from .analysis_basis_rehearsal import prepare as analysis_selection
    selection_readiness=analysis_selection(state,workspace,revision,plan=plan)['report']
    gaps = plan['report']['cutover']
    return {'rows_by_form': forms, 'totals': dict(totals), 'accounting_dependency_preflight': accounting_dependencies, 'analysis_selection_readiness': selection_readiness, 'imports_outside_projection': expected['excluded_import_batches'],
            'import_receipt_rows_outside_projection': expected['import_receipt_rows_outside_projection'],
            'mission_projection': plan['legacy']['report']['mission_projection'],
            'asset_projection': plan['assets']['report'],
            'import_history_projection': plan['import_history']['report'],
            'historical_sage_projection':plan['historical_sage']['report'],
            'treasury_history_projection': plan['treasury_history']['report'],
            'analysis_history_projection': plan['analysis_history']['report'],
            'allocation_migration_preflight': plan['report']['allocation_migration'],
            'source_provenance_candidates': gaps['source_provenance_candidates'],
            'base_fields_without_preservation': gaps['base_fields_without_preservation'],
            'omitted_nonempty_base_fields': gaps['base_nonempty_fields_not_projected'],
            'omitted_nonempty_base_occurrences': gaps['base_nonempty_field_occurrences'],
            'unmapped_journal_dimension_fields': gaps['journal_dimension_fields_not_projected'],
            'analytic_metadata_not_transferred': plan['analytic']['report']['source_metadata_not_transferred'],
            'budget_metadata_not_transferred': plan['budget']['report']['source_metadata_not_transferred'],
            'budget_excluded_status_rows': plan['budget']['report']['excluded_status_rows'],
            'approved_entries_in_projection': plan['ledger']['entry_count'], 'approved_lines_in_projection': plan['ledger']['line_count'],
            'approvals_transferred': False, 'coverage_is_complete_migration': False}


def _quote(identifier):
    return '"' + identifier.replace('"', '""') + '"'


def _encoded(value):
    # Preserve SQLite storage types (including bytes and exact binary64 values).
    if value is None: return ['null']
    if isinstance(value, bytes): return ['blob', value.hex()]
    if isinstance(value, float): return ['real', value.hex()]
    if isinstance(value, int): return ['integer', str(value)]
    if isinstance(value, str): return ['text', value]
    raise TypeError('SQLite type non supporte.')


def snapshot(path, workspace=None):
    """Compare logical contents of all tables except deliberately revoked sessions.
    Hashes are kept in memory, never returned in the operator report per row.
    """
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as conn:
        conn.execute('PRAGMA query_only=ON')
        conn.execute('BEGIN')
        verified = verify(conn)
        if workspace is None:
            workspaces = {r['id']: {'revision': r['revision'], 'state': json.loads(r['state'])}
                          for r in conn.execute('SELECT id,revision,state FROM pilot_workspaces ORDER BY id')}
        else:
            row = conn.execute('SELECT revision,state FROM pilot_workspaces WHERE id=?', (workspace,)).fetchone()
            if row is None: raise ValueError('Dossier source absent.')
        schema = [tuple(r) for r in conn.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name')]
        tables = {}
        sessions = None
        for kind, name, _, _ in schema:
            if kind != 'table': continue
            if name == 'pilot_sessions':
                sessions = conn.execute('SELECT count(*) FROM pilot_sessions').fetchone()[0]
                continue
            # Sorted row hashes make comparison independent of physical row order;
            # duplicates remain in the list and therefore affect the digest.
            hashes = sorted(hashlib.sha256(json.dumps([_encoded(v) for v in r], ensure_ascii=False, separators=(',', ':')).encode()).digest()
                            for r in conn.execute('SELECT * FROM ' + _quote(name)))
            tables[name] = {'rows': len(hashes), 'sha256': hashlib.sha256(b''.join(hashes)).hexdigest()}
        if sessions is None: raise ValueError('Table sessions absente.')
        from .identity_migration import capture
        from .document_migration import capture as capture_documents
        from .review_migration import capture as capture_reviews
        from .report_snapshot_migration import capture as capture_reports
        scope = {'report_inventory': capture_reports(conn, workspaces), 'workspaces': workspaces, 'identity': capture(conn), 'document_inventory': capture_documents(conn), 'review_inventory': capture_reviews(conn, workspaces)} if workspace is None else {'revision': row['revision'], 'state': json.loads(row['state'])}
        return {**scope, 'integrity': verified, 'schema': schema, 'tables': tables, 'sessions': sessions}


def compare_restored(original, restored):
    if (original['schema'] != restored['schema'] or original['tables'] != restored['tables'] or
            original['revision'] != restored['revision'] or original['state'] != restored['state'] or
            original['integrity'] != restored['integrity'] or restored['sessions'] != 0):
        raise ValueError('Copie de repli divergente ou sessions encore actives.')
    return {'status': 'isolated_restore_verified', 'tables_compared_excluding_sessions': len(original['tables']),
            'rows_compared_excluding_sessions': sum(t['rows'] for t in original['tables'].values()),
            'sessions_revoked': original['sessions'], 'restored_sessions': 0, 'all_other_table_contents_equal': True,
            'source_replaced': False, 'production_rollback_tested': False}


def rehearse(source, workspace, scratch, *, verify_target=False):
    """Offline verified snapshot only. Optional real target verification is guarded
    by the existing disposable-PG operator reader. No actual cutover is possible.
    """
    src = Path(source).resolve(strict=True)
    scratch = Path(scratch).resolve(strict=True)
    if not src.is_file() or not scratch.is_dir() or (os.name == 'posix' and scratch.stat().st_mode & 0o077):
        raise ValueError('Copie source et repertoire prive 0700 requis.')
    before = fingerprint(src)
    original = snapshot(src, workspace)
    report = {'version': VERSION, 'scope': 'offline_cutover_rehearsal', 'workspace_id': workspace,
              'source_revision': original['revision'], 'source_state_sha256': bridge.state_digest(original['state']),
              'source_integrity': original['integrity'], 'source_storage_tables': {k: v['rows'] for k,v in original['tables'].items()},
              'other_workspaces_not_assessed_for_projection': original['integrity']['workspaces'] - 1,
              'source_of_truth': 'pilot_register', 'production_authorized': False, 'production_cutover': False,
              'official_posting': False, 'status': 'blocked_production', 'required_external_gates': [
                  'complete_data_and_metadata_mappings', 'postgresql_all_profiles_and_rls', 'normalized_transactional_writes',
                  'freeze_and_delta_reconciliation', 'postgresql_backup_restore_and_reverse_sync', 'accounting_and_business_acceptance',
                  'security_performance_and_written_authorization']}
    try:
        report['inventory'] = inventory(original['state'], workspace, original['revision'])
        report['projection_plan'] = 'prepared_not_published'
    except (ValueError, TypeError, KeyError) as exc:
        # A non-projectable dossier must still be eligible for a restore rehearsal.
        # No raw exception text (may contain source data) leaves this function.
        report['projection_plan'] = 'blocked_invalid_or_unsupported_source'
        report['projection_error_type'] = type(exc).__name__
    with tempfile.TemporaryDirectory(prefix='diavifin-cutover-', dir=scratch) as td:
        candidate = Path(td) / 'rollback.sqlite3'
        restored_report = restore_copy(src, candidate)
        restored = snapshot(candidate, workspace)
        report['rollback_rehearsal'] = compare_restored(original, restored)
        if restored_report['revoked_sessions'] != original['sessions']:
            raise ValueError('Nombre de sessions revoquees divergent.')
    report['rollback_rehearsal']['temporary_candidate_removed'] = True
    report['target_readback'] = 'not_executed'
    if verify_target:
        if report['projection_plan'] != 'prepared_not_published': raise ValueError('Plan de projection bloque.')
        result = unified_read.run(src, workspace, limit=1)
        if (result.get('workspace_id'),result.get('source_revision'),result.get('source_state_sha256')) != (workspace,original['revision'],report['source_state_sha256']) or result.get('scope') != 'verified_combined_recipe_read_only' or result.get('production_authorized') is not False or result.get('official_posting') is not False:
            raise ValueError('Preuve SQL non liee a la source.')
        report['target_readback'] = 'verified_disposable_postgresql_subset'
        report['target_readback_evidence'] = result['evidence']
    if fingerprint(src) != before:
        raise ValueError('Source modifiee pendant la recette.')
    report['source_unchanged'] = True
    return report


def write_private_report(path, report):
    payload = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle: handle.write(payload)
    except Exception:
        Path(path).unlink(missing_ok=True)
        raise


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', type=Path, required=True); p.add_argument('--workspace', required=True)
    p.add_argument('--scratch', type=Path, required=True); p.add_argument('--report', type=Path, required=True)
    p.add_argument('--offline-copy', action='store_true', help='Confirm a frozen copy, not the live database')
    p.add_argument('--verify-target', action='store_true', help='Optional guarded read of disposable PostgreSQL')
    a = p.parse_args()
    if not a.offline_copy: p.error('Explicit offline copy acknowledgement required.')
    try:
        if a.report.exists() or a.report.is_symlink(): raise ValueError('Rapport existant.')
        if os.name == 'posix' and a.report.parent.stat().st_mode & 0o077: raise ValueError('Repertoire rapport prive requis.')
        result = rehearse(a.source, a.workspace, a.scratch, verify_target=a.verify_target)
        write_private_report(a.report, result)
        print('Recette de repli verifiee ; rapport prive ; production_authorized=false')
        return 0 if result['projection_plan'] == 'prepared_not_published' else 2
    except Exception as exc:
        print('Recette bloquee ; type : ' + type(exc).__name__ + ' ; production_authorized=false')
        return 1


if __name__ == '__main__': raise SystemExit(main())
