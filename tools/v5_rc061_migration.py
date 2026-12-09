"""RC06.1: deterministic schema map and private frozen-copy diagnostics.
No target connection, no INSERT, no migration, no cutover. Run with python -m.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path

from backend import (normalized_bridge as bridge, legacy_normalization as legacy,
                     analytic_projection as analytic, budget_projection as budget,
                     asset_projection as asset, import_projection as imports,
                     treasury_projection as treasury, analysis_projection as analysis,
                     migration_preservation as preservation, accounting_ledger as ledger,
                     reference_migration, identity_migration, document_migration,
                     review_migration, intercompany_migration, report_snapshot_migration,
                     accounting_cutover_preflight, normalized_journal_rehearsal)
from backend.grid_query import catalog
from backend.import_followup import catalog_contract
from backend.pilot_transfer import meta
from backend.cloud_backup import private_dir
from backend.recovery_drill import fingerprint
from backend.cutover_readiness import write_private_report
from tools.reconcile_catalog_rc22 import contract, sql_seeds
from tools.v5_rc02_audit import inventory

ROOT = Path(__file__).resolve().parents[1]
VERSION = 'diavifin.v5.rc061.migration-map.v1'
GROUPS = (
    ('normalized_bridge', bridge.TABLES), ('legacy_normalization', legacy.ALIASES),
    ('analytic_projection', analytic.FIELDS), ('budget_projection', budget.FIELDS),
    ('asset_projection', asset.TABLES), ('import_projection', imports.TABLES),
    ('treasury_projection', treasury.TABLES), ('analysis_projection', analysis.TABLES),
    ('unified_projection.journal_reference', (ledger.JOURNAL,)),
)
SEPARATE = {
    **{x: ('reference_migration', 'separate_global_reference') for x in reference_migration.TABLES},
    identity_migration.FORM: ('identity_migration', 'identity_bound_history'),
    document_migration.FORM: ('document_migration', 'document_metadata_only'),
    review_migration.FORM: ('review_migration', 'review_history_only'),
    intercompany_migration.FORM: ('intercompany_migration', 'separate_intercompany'),
    report_snapshot_migration.FORM: ('report_snapshot_migration', 'frozen_report_history'),
    accounting_cutover_preflight.BASIS: ('analysis_basis_rehearsal', 'synthetic_selection_only'),
    normalized_journal_rehearsal.RECON: ('normalized_journal_rehearsal', 'rollback_only_reconciliation'),
}
PILOT_DISPOSITION = {
    'pilot_users': 'identities_and_password_hashes_preserve',
    'pilot_sessions': 'revoke_on_restore_never_replay',
    'pilot_workspaces': 'canonical_dossiers_and_customization_preserve',
    'pilot_memberships': 'access_control_preserve',
    'pilot_versions': 'all_historical_revisions_preserve',
    'pilot_admin_events': 'audit_preserve',
    'pilot_login_limits': 'security_state_preserve_review',
    'pilot_records': 'classify_each_current_record_preserve_original',
    'pilot_record_events': 'row_history_preserve',
    'pilot_record_checkpoints': 'index_consistency_preserve',
    'pilot_mfa_credentials': 'encrypted_credentials_preserve_separate_keys',
    'pilot_write_policies': 'access_control_preserve',
    'pilot_read_policies': 'access_control_preserve',
    'pilot_team_tasks': 'collaborative_history_preserve',
    'pilot_team_events': 'collaborative_history_preserve',
    'pilot_workflow_policies': 'workflow_configuration_preserve',
    'pilot_financial_proofs': 'calculation_proofs_preserve',
    'pilot_vault_documents': 'encrypted_documents_preserve_separate_keys',
    'pilot_vault_events': 'vault_audit_preserve',
}


def dependency_groups(tables, fks):
    """SCC condensation: parent components precede child components.
    Cyclic/self-referencing groups explicitly require a reviewed SQL strategy.
    This is a DDL graph, not an executable row insertion plan.
    """
    graph = {t: set() for t in tables}
    for child, _, parent, _ in fks:
        if child not in graph or parent not in graph:
            raise ValueError('Unknown dependency endpoint')
        graph[child].add(parent)
    index, low, stack, active, components = {}, {}, [], set(), []

    def visit(node):
        index[node] = low[node] = len(index)
        stack.append(node); active.add(node)
        for parent in sorted(graph[node]):
            if parent not in index:
                visit(parent); low[node] = min(low[node], low[parent])
            elif parent in active:
                low[node] = min(low[node], index[parent])
        if low[node] == index[node]:
            group = []
            while True:
                member = stack.pop(); active.remove(member); group.append(member)
                if member == node:
                    break
            components.append(tuple(sorted(group)))

    for table in sorted(graph):
        if table not in index:
            visit(table)
    components.sort()
    owners = {t: i for i, group in enumerate(components) for t in group}
    deps = {i: {owners[p] for t in group for p in graph[t] if owners[p] != i}
            for i, group in enumerate(components)}
    done, ordered = {}, []
    while len(done) < len(components):
        ready = [i for i in deps if i not in done and deps[i] <= done.keys()]
        if not ready:
            raise ValueError('Unexpected cycle in condensed graph')
        for i in ready:
            group = components[i]
            level = 1 + max((done[p] for p in deps[i]), default=-1)
            done[i] = level
            ordered.append({'level': level, 'tables': list(group),
                            'cyclic': len(group) > 1 or any(t in graph[t] for t in group),
                            'parent_components': [list(components[p]) for p in sorted(deps[i])]})
    return sorted(ordered, key=lambda x: (x['level'], x['tables']))


def mapping():
    schema = inventory(); metadata = contract(); seeded_forms, seeded_fields = sql_seeds()
    target_columns = {(t, c): (typ, required) for t, c, typ, required in schema['columns']}
    by_source = {x['form']: x for x in catalog_contract()}
    by_field = {(x['frontend_form'], x['frontend_field']): x for x in metadata['mappings']}
    fk_by_field = defaultdict(list)
    for child, cols, parent, refs in schema['foreign_keys']:
        for col, ref in zip(cols, refs):
            fk_by_field[child, col].append({'target_table': parent, 'target_column': ref,
                                          'source_columns': list(cols), 'target_columns': list(refs)})
    forms, fields = [], []
    for form in catalog()['forms']:
        code = form['code']; spec = by_source[code]; target = spec['sql_target']
        if spec['projection'] == 'approved_journal_subset':
            engine, disposition = 'unified_projection.ledger', 'approved_subset_to_projection_only'
            actual = 'ledger_projection.entry' if code == ledger.ENTRY else 'ledger_projection.line'
        elif spec['projection'] == 'conditional_candidate':
            matches = [name for name, group in GROUPS if code in group]
            if len(matches) != 1:
                raise ValueError('Ambiguous or absent projection route: ' + code)
            engine, disposition, actual = matches[0], 'conditional_projection', target
        else:
            engine, disposition = SEPARATE[code]; actual = None
        if target not in schema['tables'] or (actual and actual not in schema['tables']):
            raise ValueError('Missing target table')
        missing = 0
        for f in form['fields']:
            m = by_field[code, f['key']]; col = m['sql_field']
            if m['table'] != target or m['sql_form'] != target:
                raise ValueError('Field target divergence')
            typ, required = target_columns[target, col]
            is_seeded = (target, col) in seeded_fields; missing += not is_seeded
            fields.append({'form': code, 'field': f['key'], 'label': f['label'],
                           'input_type': f['type'], 'frontend_required': bool(f.get('required')),
                           'declared_target': target, 'target_column': col, 'sql_type': typ,
                           'sql_not_null_declared': required, 'metadata_seeded': is_seeded,
                           'foreign_keys': fk_by_field[target, col],
                           'value_transfer_verified': False})
        forms.append({'form': code, 'label': form['label'], 'family': spec['family'],
                      'declared_target': target, 'projection_destination': actual,
                      'projection_contract': spec['projection'], 'route': engine,
                      'disposition': disposition, 'field_count': len(form['fields']),
                      'metadata_seeded': target in seeded_forms, 'missing_field_metadata': missing,
                      'conditional_not_runtime_proof': True, 'production_migration_verified': False})
    if len(forms) != len(by_source) or len(fields) != len(by_field) or len({(f['form'], f['field']) for f in fields}) != len(fields):
        raise ValueError('Incomplete or duplicate catalogue mapping')
    if {f['form'] for f in forms if f['projection_contract'] == 'preserve_only'} != set(SEPARATE):
        raise ValueError('Separate form routes incomplete')
    if set(meta.tables) != set(PILOT_DISPOSITION):
        raise ValueError('Pilot table coverage incomplete')
    pilot = [{'table': name, 'columns': list(meta.tables[name].c.keys()), 'disposition': PILOT_DISPOSITION[name]}
             for name in sorted(meta.tables)]
    groups = dependency_groups(schema['tables'], schema['foreign_keys'])
    missing_forms = sum(not f['metadata_seeded'] for f in forms)
    missing_fields = sum(not f['metadata_seeded'] for f in fields)
    if (missing_forms, missing_fields) != (metadata['summary']['missing_forms'], metadata['summary']['missing_fields']):
        raise ValueError('Seed count divergence')
    return {'contract': VERSION, 'scope': 'static_source_contract_not_live_database',
            'reference': schema['reference'], 'summary': {
                'pilot_tables': len(pilot), 'conditional_forms': sum(f['projection_contract'] == 'conditional_candidate' for f in forms),
                'approved_subset_forms': sum(f['projection_contract'] == 'approved_journal_subset' for f in forms),
                'separate_forms': len(SEPARATE), 'missing_form_metadata': missing_forms,
                'missing_field_metadata': missing_fields, 'dependency_components': len(groups),
                'cyclic_components': sum(g['cyclic'] for g in groups),
                'dependency_levels': max(g['level'] for g in groups)+1},
            'forms': forms, 'fields': fields, 'pilot_tables': pilot,
            'target_columns': schema['columns'], 'foreign_keys': schema['foreign_keys'],
            'unique_key_shapes': schema['keys'], 'dependency_groups': groups,
            'source_catalog_sha256': hashlib.sha256((ROOT/'frontend/catalog.json').read_bytes()).hexdigest(),
            'production_authorized': False, 'postgresql_executed': False, 'rows_migrated': 0}


def diagnose(source):
    """Read an explicitly frozen private SQLite copy; count, never export row values.
    Requires historical keys when the snapshot contains encrypted documents/MFA.
    """
    source = Path(source)
    if not source.is_absolute() or source.is_symlink() or not source.is_file():
        raise ValueError('Absolute frozen SQLite file required')
    parent = private_dir(source.parent)
    source = parent / source.name
    if os.name == 'posix' and (source.stat().st_mode & 0o077 or source.stat().st_uid != os.geteuid()):
        raise ValueError('Private source file required')
    before = fingerprint(source)
    snap = preservation.full_snapshot(source)
    cv = preservation.coverage(snap)
    codes = {f['form'] for f in catalog_contract()}
    # Do not publish source identifiers, field values, custom names, or raw errors.
    custom = Counter(); by_form = {}
    for code, counts in sorted(cv['rows_by_form'].items()):
        if code in codes:
            by_form[code] = counts
        else:
            custom.update(counts)
    if custom:
        by_form['__custom_or_unknown__'] = dict(custom)
    if sum(sum(v.values()) for v in by_form.values()) != snap['integrity']['records']:
        raise ValueError('Source count mismatch')
    dossiers = []
    for i, item in enumerate(cv['workspaces'], 1):
        plan = item.get('inventory', {})
        dossiers.append({'number': i, 'revision': item['revision'], 'status': item['status'],
                         'row_counts': item['row_counts'],
                         'omitted_nonempty_base_occurrences': plan.get('omitted_nonempty_base_occurrences'),
                         'approved_entries_in_projection': plan.get('approved_entries_in_projection'),
                         'approved_lines_in_projection': plan.get('approved_lines_in_projection')})
    if fingerprint(source) != before:
        raise ValueError('Source changed; diagnostic invalid')
    return {'contract': VERSION, 'scope': 'private_frozen_copy_diagnostic',
            'source_sha256': before, 'source_unchanged': True,
            'workspace_count': cv['workspace_count'], 'plans_prepared': cv['projection_plans_prepared'],
            'plans_blocked': cv['projection_plans_blocked'], 'record_count': snap['integrity']['records'],
            'record_counts': cv['record_counts'], 'rows_by_form': by_form, 'dossiers': dossiers,
            'preserved_storage_table_counts': {k: v['rows'] for k, v in sorted(snap['tables'].items())},
            'sessions_to_revoke_on_restore': snap['sessions'], 'all_records_classified': True,
            'source_of_truth': 'pilot_register', 'source_backup_verified': False,
            'production_authorized': False, 'postgresql_executed': False, 'rows_migrated': 0,
            'required_next_gates': ['separate_rehearsals', 'field_value_and_custom_mapping',
                'frozen_backup_and_restore', 'physical_postgresql_and_rls', 'exact_target_readback',
                'delta_and_rollback', 'business_acceptance_and_written_authorization']}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    subs = p.add_subparsers(dest='mode', required=True)
    a = subs.add_parser('map'); a.add_argument('--output', type=Path, required=True)
    a = subs.add_parser('diagnose'); a.add_argument('--source', type=Path, required=True)
    a.add_argument('--output', type=Path, required=True); a.add_argument('--offline-copy', action='store_true')
    args = p.parse_args()
    try:
        if args.mode == 'map':
            result = mapping()
            write_private_report(args.output, result)
        else:
            if not args.offline_copy or not args.output.is_absolute() or args.output.is_symlink():
                raise ValueError('Frozen copy acknowledgement and private absolute output required')
            parent = private_dir(args.output.parent)
            out = parent / args.output.name
            if out.exists() or out.is_symlink():
                raise FileExistsError('Output already exists')
            result = diagnose(args.source)
            write_private_report(out, result)
        return 0
    except Exception as exc:
        print(json.dumps({'status': 'blocked', 'error_type': type(exc).__name__, 'production_authorized': False}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
