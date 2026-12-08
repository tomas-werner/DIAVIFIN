"""Full cloud recipe static cross-layer audit; no connection to a database.

The old RC31.2 inventory is intentionally retained as a historical contract.
This audit adds migrations 025/026, relationship types and key ordering, and
publishes the complete relationship graph as machine-readable JSON.
"""
import argparse
import ast
from collections import Counter
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.audit_rc304 import MIGRATIONS
from tools.audit_rc312 import audit as cross_layer_audit
from tools.audit_schema import Inventory
from backend.release import RELEASE
from backend import asset_projection as asset_projection, migration_readback as migration_readback, import_projection as import_projection, treasury_projection as treasury_projection, analysis_projection as analysis_projection
from backend.import_followup import catalog_contract
from backend import identity_migration, reference_migration, document_migration, review_migration, accounting_cutover_preflight, intercompany_migration, report_snapshot_migration, normalized_journal_rehearsal, analysis_basis_rehearsal, combined_transaction_rehearsal, global_transaction_rehearsal, federated_transaction_rehearsal

BASELINE = (*MIGRATIONS, 'migrations/022_legacy_normalization_RC311.sql',
            'migrations/023_journal_analytic_RC321D.sql',
            'migrations/024_budget_grain_RC321E.sql',
            'migrations/025_cloud4_transaction_recipe.sql')
INDEX_MIGRATION = 'migrations/026_cloud7_relation_indexes.sql'
PRIORITY_TABLES = frozenset({
    'core.company_access', 'accounting.journal_entry', 'accounting.journal_line',
    'operations.invoice', 'operations.invoice_line', 'treasury.bank_statement',
    'treasury.bank_transaction', 'treasury.payment', 'planning.budget_line',
    'ledger_projection.entry', 'ledger_projection.line', 'cloud4.submission',
})


def build_inventory(include_indexes=True):
    inventory = Inventory()
    for relative in (*BASELINE, *((INDEX_MIGRATION,) if include_indexes else ())):
        inventory.feed(ROOT / 'database' / relative)
    return inventory


def covered(table, columns):
    """Equality predicates on all FK columns can use any permutation of a full prefix."""
    return any(len(key) >= len(columns) and set(key[:len(columns)]) == set(columns)
               for key in table['indexes'])


def declared_type(declaration):
    # The repository uses simple identifiers and optional precision modifiers.
    # This is a conservative text comparison, not PostgreSQL cast resolution.
    match = re.match(r'([a-zA-Z_]+)(\s*\([^)]*\))?', declaration)
    if not match:
        return None
    name = match[1].lower()
    return {'bigserial': 'bigint', 'serial': 'integer', 'smallserial': 'smallint',
            'int': 'integer', 'int8': 'bigint', 'int4': 'integer'}.get(name, name)


def relation_details(inventory):
    details = []
    errors = []
    for source, columns, target, referenced in inventory.fks:
        if source not in inventory.tables or target not in inventory.tables:
            continue  # base inventory reports unresolved tables
        src, dst = inventory.tables[source], inventory.tables[target]
        if any(c not in src['columns'] for c in columns) or any(c not in dst['columns'] for c in referenced):
            continue
        pairs = list(zip(columns, referenced))
        types = [(declared_type(src['columns'][a]), declared_type(dst['columns'][b])) for a, b in pairs]
        if any(a is None or a != b for a, b in types):
            errors.append(f'FK type review: {source}{columns} -> {target}{referenced}')
        shared_company = 'company_id' in src['columns'] and 'company_id' in dst['columns']
        if shared_company and ('company_id', 'company_id') not in pairs:
            errors.append(f'FK company key alignment: {source}{columns} -> {target}{referenced}')
        details.append({'source': source, 'columns': list(columns), 'target': target,
                        'referenced_columns': list(referenced), 'column_types': [list(t) for t in types],
                        'company_scoped': shared_company and ('company_id', 'company_id') in pairs,
                        'full_index_prefix': covered(src, columns),
                        'priority': source in PRIORITY_TABLES and len(columns) > 1})
    duplicates = [str(key) for key, count in Counter(inventory.fks).items() if count > 1]
    return details, errors, duplicates


def source_checks():
    """Conservative lint: report exact duplicates, not speculative dead code."""
    duplicates = []
    counts = Counter()
    for folder in ('backend', 'tools'):
        for path in sorted((ROOT / folder).glob('*.py')):
            tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
            counts[folder] += 1
            seen_imports = set()
            definitions = Counter(n.name for n in tree.body
                                  if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))
            for name, count in definitions.items():
                if count > 1:
                    duplicates.append(f'{path.relative_to(ROOT)}: repeated top-level definition {name}')
            for node in tree.body:
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    key = ast.dump(node, include_attributes=False)
                    if key in seen_imports:
                        duplicates.append(f'{path.relative_to(ROOT)}:{node.lineno}: repeated import')
                    seen_imports.add(key)
            for node in ast.walk(tree):
                if isinstance(node, ast.Dict):
                    keys = Counter(k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str))
                    for name, count in keys.items():
                        if count > 1:
                            duplicates.append(f'{path.relative_to(ROOT)}:{node.lineno}: repeated dictionary key {name}')
    return {'files': dict(counts), 'exact_duplicates': duplicates}


def audit(include_private=False):
    cross = cross_layer_audit(include_private=include_private)
    before = build_inventory(False)
    after = build_inventory()
    relations, relationship_errors, duplicates = relation_details(after)
    before_relations, _, _ = relation_details(before)
    # V4 import routes materialize these links in the pilot; verify their counterparts
    # in the normalized SQL contract without claiming a production cutover.
    import_refs = {
        'operations.party': {'account_id': 'accounting.account'},
        'operations.fixed_asset': {'account_id': 'accounting.account', 'supplier_id': 'operations.party'},
        'operations.asset_movement': {'asset_id': 'operations.fixed_asset', 'period_id': 'core.period'},
        'treasury.bank_statement': {'bank_account_id': 'treasury.bank_account', 'period_id': 'core.period'},
        'treasury.bank_transaction': {'statement_id': 'treasury.bank_statement', 'party_id': 'operations.party'},
        'imports.batch': {'period_id': 'core.period'},
        'operations.invoice': {'party_id': 'operations.party', 'period_id': 'core.period'},
        'operations.invoice_line': {'invoice_id': 'operations.invoice', 'account_id': 'accounting.account'},
        'operations.invoice_due': {'invoice_id': 'operations.invoice'},
        'treasury.payment': {'party_id': 'operations.party', 'period_id': 'core.period', 'bank_account_id': 'treasury.bank_account', 'cash_account_id': 'treasury.cash_account', 'bank_transaction_id': 'treasury.bank_transaction'},
        'treasury.reconciliation': {'bank_transaction_id': 'treasury.bank_transaction', 'journal_line_id': 'accounting.journal_line'},
        'treasury.bank_account': {'account_id': 'accounting.account'},
        'accounting.journal_line': {'entry_id': 'accounting.journal_entry', 'account_id': 'accounting.account'},
        'operations.payment_allocation': {'invoice_id': 'operations.invoice', 'payment_id': 'treasury.payment', 'invoice_due_id': 'operations.invoice_due'},
    }
    import_relations = []
    for table, fields in import_refs.items():
        for field, target in fields.items():
            declared = (table, ('company_id', field), target, ('company_id', 'id')) in after.fks
            import_relations.append({'source': table, 'column': field, 'target': target, 'company_scoped_fk': declared})
            if not declared:
                relationship_errors.append(f'Missing V4 import FK: {table}.{field}')
    # Fiscal target is a separate contract: documentary register is derived,
    # and does not populate a tax return or eligibility record.
    fiscal_refs = {
        'tax.vat_detail': {'invoice_line_id': 'operations.invoice_line', 'payment_id': 'treasury.payment', 'period_id': 'core.period'},
        'tax.return_header': {'obligation_id': 'tax.obligation', 'period_id': 'core.period'},
    }
    fiscal_relations = []
    for table, fields in fiscal_refs.items():
        for field, target in fields.items():
            declared = (table, ('company_id', field), target, ('company_id', 'id')) in after.fks
            fiscal_relations.append({'source': table, 'column': field, 'target': target, 'company_scoped_fk': declared})
            if not declared:
                relationship_errors.append(f'Missing V4 fiscal FK: {table}.{field}')
    migration_relations = []
    for table, refs in {**asset_projection.REFERENCES, **import_projection.REFERENCES, **treasury_projection.REFERENCES, **analysis_projection.REFERENCES}.items():
        required = (asset_projection.FIELDS.get(table) or import_projection.FIELDS.get(table) or treasury_projection.FIELDS.get(table) or analysis_projection.FIELDS[table]) | set(refs) | {'id','company_id'}
        if table not in analysis_projection.IMMUTABLE_CONFIG: required |= {'source_type','validation_status','deleted_at'}
        missing = required - set(after.tables[table]['columns'])
        if missing: relationship_errors.append(f'RC11 missing columns: {table}: {sorted(missing)}')
        for field,target in refs.items():
            declared = (table, ('company_id',field), target, ('company_id','id')) in after.fks
            migration_relations.append({'source':table,'column':field,'target':target,'company_scoped_fk':declared})
            if not declared: relationship_errors.append(f'RC11 missing FK: {table}.{field}')
    for source, cols, target, refs in (
        ('workflow.mission', ('company_id','fiscal_year_id'), 'core.fiscal_year', ('company_id','id')),
        ('workflow.task', ('company_id','fiscal_year_id','mission_id'), 'workflow.mission', ('company_id','fiscal_year_id','id')),
    ):
        declared = (source, cols, target, refs) in after.fks
        migration_relations.append({'source':source,'column':cols[-1],'target':target,'company_scoped_fk':declared})
        if not declared: relationship_errors.append(f'RC22 mission FK missing: {source}.{cols[-1]}')
    # Separate identity-bound rehearsal is not a unified business projection.
    worklog = identity_migration.FORM
    if not set(identity_migration.COLS) <= set(after.tables[worklog]['columns']):
        relationship_errors.append('RC22 identity-bound work-log columns absent')
    for cols,target,refs in (
        (('company_id','fiscal_year_id','task_id'),'workflow.task',('company_id','fiscal_year_id','id')),
        (('company_id','fiscal_year_id'),'core.fiscal_year',('company_id','id')),
        (('collaborator_id',),'core.app_user',('id',)),
        (('company_id','source_document_id'),'documents.document',('company_id','id')),
    ):
        declared = (worklog,cols,target,refs) in after.fks
        migration_relations.append({'source':worklog,'column':cols[-1],'target':target,'declared_fk':declared,'company_scoped_fk':declared and 'company_id' in cols})
        if not declared: relationship_errors.append(f'RC22 work-log FK missing: {cols[-1]}')
    document = document_migration.FORM
    if not set(document_migration.COLS) <= set(after.tables[document]['columns']):
        relationship_errors.append('RC22 document metadata columns absent')
    for cols,target,refs in (
        (('company_id','period_id'),'core.period',('company_id','id')),
        (('company_id',),'core.company',('id',)),
        (('uploaded_by',),'core.app_user',('id',)),
    ):
        declared = (document,cols,target,refs) in after.fks
        migration_relations.append({'source':document,'column':cols[-1],'target':target,'declared_fk':declared,'company_scoped_fk':declared and 'company_id' in cols})
        if not declared: relationship_errors.append(f'RC22 document FK missing: {cols[-1]}')
    review = review_migration.FORM
    if not set(review_migration.COLS) <= set(after.tables[review]['columns']):
        relationship_errors.append('RC22 review event columns absent')
    for cols,target,refs in ((('company_id',),'core.company',('id',)),(('actor_id',),'core.app_user',('id',))):
        declared = (review,cols,target,refs) in after.fks
        migration_relations.append({'source':review,'column':cols[-1],'target':target,'declared_fk':declared,'company_scoped_fk':False})
        if not declared: relationship_errors.append(f'RC22 review FK missing: {cols[-1]}')
    # Dependency preflight is read-only and does not increase migration coverage.
    for table, fields in ((accounting_cutover_preflight.BASIS, accounting_cutover_preflight.BASIS_FIELDS), (accounting_cutover_preflight.RECON, accounting_cutover_preflight.RECON_FIELDS)):
        if not fields <= set(after.tables[table]['columns']):
            relationship_errors.append(f'RC22 accounting preflight columns absent: {table}')
    for table, cols, target, refs in (
        ('accounting.analysis_basis', ('company_id','period_id','balance_snapshot_id'), 'accounting.balance_snapshot', ('company_id','period_id','id')),
        ('accounting.analysis_basis', ('company_id','period_id','statement_snapshot_id'), 'accounting.statement_snapshot', ('company_id','period_id','id')),
        ('accounting.analysis_basis', ('selected_by',), 'core.app_user', ('id',)),
        ('treasury.reconciliation', ('company_id','bank_transaction_id'), 'treasury.bank_transaction', ('company_id','id')),
        ('treasury.reconciliation', ('company_id','journal_line_id'), 'accounting.journal_line', ('company_id','id')),
        ('treasury.reconciliation', ('company_id','source_document_id'), 'documents.document', ('company_id','id')),
    ):
        declared = (table, cols, target, refs) in after.fks
        migration_relations.append({'source':table,'column':cols[-1],'target':target,'declared_fk':declared,'company_scoped_fk':declared and 'company_id' in cols})
        if not declared: relationship_errors.append(f'RC22 accounting preflight FK missing: {table}.{cols[-1]}')
    intercompany = intercompany_migration.FORM
    if not set(intercompany_migration.COLS) <= set(after.tables[intercompany]['columns']):
        relationship_errors.append('RC22 intercompany columns absent')
    for cols,target,refs in (
        (('company_id',),'core.company',('id',)),
        (('counterparty_company_id',),'core.company',('id',)),
        (('company_id','period_id'),'core.period',('company_id','id')),
        (('currency_code',),'reference.currency',('code',)),
        (('company_id','source_document_id'),'documents.document',('company_id','id')),
    ):
        declared = (intercompany,cols,target,refs) in after.fks
        migration_relations.append({'source':intercompany,'column':cols[-1],'target':target,'declared_fk':declared,'company_scoped_fk':declared and len(cols)>1 and 'company_id' in cols})
        if not declared: relationship_errors.append(f'RC22 intercompany FK missing: {cols[-1]}')
    if ('intercompany_org',intercompany,'core.check_related_organization') not in after.triggers:
        relationship_errors.append('RC22 intercompany organization trigger absent')
    report_snapshot = report_snapshot_migration.FORM
    if not set(report_snapshot_migration.COLS) <= set(after.tables[report_snapshot]['columns']):
        relationship_errors.append('RC22 report snapshot columns absent')
    for cols,target,refs in (
        (('company_id',),'core.company',('id',)),
        (('company_id','period_id'),'core.period',('company_id','id')),
        (('company_id','scenario_id'),'planning.scenario',('company_id','id')),
        (('company_id','export_document_id'),'documents.document',('company_id','id')),
        (('approved_by',),'core.app_user',('id',)),
    ):
        declared = (report_snapshot,cols,target,refs) in after.fks
        migration_relations.append({'source':report_snapshot,'column':cols[-1],'target':target,'declared_fk':declared,'company_scoped_fk':declared and len(cols)>1 and 'company_id' in cols})
        if not declared: relationship_errors.append(f'RC22 report snapshot FK missing: {cols[-1]}')
    if ('freeze_snapshot',report_snapshot,'workflow.freeze_snapshot') not in after.triggers:
        relationship_errors.append('RC22 report snapshot immutability trigger absent')
    for table in (*global_transaction_rehearsal.TABLES,*global_transaction_rehearsal.ANCHORS):
        if table not in after.tables:relationship_errors.append('RC22 global transaction table missing: '+table)
    for table in (*federated_transaction_rehearsal.TABLES,*federated_transaction_rehearsal.ANCHORS,*federated_transaction_rehearsal.SELECTION_TABLES,*federated_transaction_rehearsal.SELECTION_DEPENDENCIES):
        if table not in after.tables:relationship_errors.append('RC22 federated transaction table missing: '+table)
    # The rollback-only journal replay targets the actual normalized table
    # declarations (the SQLite fixture is not PostgreSQL certification).
    if not set(analysis_basis_rehearsal.COLS) <= set(after.tables[analysis_basis_rehearsal.BASIS]['columns']):
        relationship_errors.append('RC22 analysis selection columns absent')
    for trig,table,func in (('check_basis','accounting.analysis_basis','accounting.check_analysis_basis'),('freeze_mapping_on_basis','accounting.analysis_basis','accounting.freeze_mapping_on_basis')):
        if (trig,table,func) not in after.triggers:relationship_errors.append('RC22 analysis selection guard absent: '+trig)
    for table, cols in ((normalized_journal_rehearsal.ENTRY, normalized_journal_rehearsal.ENTRY_COLS),
                        (normalized_journal_rehearsal.LINE, normalized_journal_rehearsal.LINE_COLS),
                        (normalized_journal_rehearsal.RECON, normalized_journal_rehearsal.RECON_COLS)):
        if not set(cols) <= set(after.tables[table]['columns']):
            relationship_errors.append(f'RC22 normalized journal rehearsal columns absent: {table}')
    for table, cols, target, refs in (
        ('accounting.journal_entry', ('company_id','journal_id'), 'accounting.journal', ('company_id','id')),
        ('accounting.journal_entry', ('company_id','period_id'), 'core.period', ('company_id','id')),
        ('accounting.journal_line', ('company_id','entry_id'), 'accounting.journal_entry', ('company_id','id')),
        ('accounting.journal_line', ('company_id','account_id'), 'accounting.account', ('company_id','id')),
        ('accounting.journal_line', ('company_id','project_id'), 'core.project', ('company_id','id')),
        ('accounting.journal_line', ('company_id','cost_center_id'), 'core.cost_center', ('company_id','id')),
        ('accounting.journal_line', ('company_id','establishment_id'), 'core.establishment', ('company_id','id')),
    ):
        declared = (table, cols, target, refs) in after.fks
        migration_relations.append({'source':table,'column':cols[-1],'target':target,'declared_fk':declared,'company_scoped_fk':declared})
        if not declared: relationship_errors.append(f'RC22 normalized journal FK missing: {table}.{cols[-1]}')
    for table in migration_readback.TABLES:
        required = migration_readback.NULL_FIELDS.get(table,set()) | analysis_projection.USER_FIELDS.get(table,set()) | analysis_projection.NULL_TARGET.get(table,set())
        if table not in analysis_projection.IMMUTABLE_CONFIG and (table in migration_readback.SOFT_DELETE or table in ('workflow.task','accounting.journal',*asset_projection.TABLES, *import_projection.TABLES, *treasury_projection.TABLES, *analysis_projection.TABLES)):
            required = required | {'deleted_at','source_document_id','created_by','updated_by'}
        if not required <= set(after.tables[table]['columns']):
            relationship_errors.append(f'RC11 readback columns absent: {table}')
    contracts = catalog_contract()
    for spec in contracts:
        if spec['sql_target'] not in after.tables:
            relationship_errors.append(f"RC16 missing declared target: {spec['form']}")
    if len(contracts) != cross['catalog']['forms'] or len({x['form'] for x in contracts}) != len(contracts):
        relationship_errors.append('RC16 catalog coverage mismatch')
    cloud4_functions={'cloud4.submit','cloud4.inspect','cloud4.amend','cloud4.validate_lines','cloud4.decide','cloud4.close_period'}
    if not cloud4_functions <= after.functions:
        relationship_errors.append('RC22 cloud4 journal function absent')
    checks = source_checks()
    previous_uncovered = sum(not r['full_index_prefix'] for r in before_relations)
    uncovered = [r for r in relations if not r['full_index_prefix']]
    remaining_priority = [r for r in uncovered if r['priority']]
    inventory = after.report()
    errors = [*cross['errors'], *inventory['errors'], *relationship_errors,
              *duplicates, *checks['exact_duplicates']]
    if not cross['structural_checks_passed']:
        errors.append('Historical cross-layer contracts failed')
    if remaining_priority:
        errors.append('Priority composite FK index coverage incomplete')
    return {'version': '3.0 RC32.5A-cloud7',
            'build': RELEASE,
            'scope': 'Static SQL declarations, pilot metadata, Python/JS syntax and literal API contracts; no PostgreSQL execution',
            'normalized_sql': inventory, 'pilot_tables': cross['pilot_tables'],
            'catalog': cross['catalog'], 'api': cross['api'], 'bridge': cross['bridge'],
            'frontend': cross['frontend'], 'backend': cross['backend'],
            'migration_rc11': {'business_tables_checked': len(migration_readback.TABLES), 'asset_relations':migration_relations, 'production_cutover':False},
            'form_coverage_rc16': {'forms': list(contracts), 'projection_contracts': dict(Counter(x['projection'] for x in contracts)), 'full_migration':False},
            'separate_rehearsals_rc22': {'global_reference_forms':list(reference_migration.TABLES), 'identity_bound_form':worklog,'document_metadata_form':document, 'review_history_form':review, 'intercompany_form':intercompany,'report_snapshot_form':report_snapshot,'historical_report_results_recomputed':False,'report_embedded_ids_remapped':False,'intercompany_scope_legally_verified':False,'intercompany_eliminations_generated':False, 'read_only_accounting_preflight_forms':[accounting_cutover_preflight.BASIS,accounting_cutover_preflight.RECON], 'preflight_is_migration':False, 'preflight_only_forms':[accounting_cutover_preflight.BASIS], 'analysis_basis_synthetic_sql_rehearsal':analysis_basis_rehearsal.BASIS, 'analysis_basis_source_selection_migrated':False, 'analysis_basis_synthetic_approvals_only':True, 'normalized_draft_rehearsal_forms':[normalized_journal_rehearsal.ENTRY,normalized_journal_rehearsal.LINE,normalized_journal_rehearsal.RECON], 'normalized_draft_rehearsal_rollback_only':True, 'normalized_journal_posting_migrated':False, 'historical_authorization_verified':False, 'approval_replayed':False, 'document_storage_and_acl_migrated':False,
                'unified_candidates':sum(x['projection']!='preserve_only' for x in contracts),
                'forms_with_conditional_path':sum(x['projection']!='preserve_only' for x in contracts)+len(reference_migration.TABLES)+6,
                'forms_with_technical_rehearsal_or_conditional_path':sum(x['projection']!='preserve_only' for x in contracts)+len(reference_migration.TABLES)+7,
                'identity_and_acl_migration_complete':False,'postgresql_executed':False,'production_authorized':False},
            'combined_transaction_rehearsal_rc22': {'tables':list(combined_transaction_rehearsal.TABLES),'rollback_only':True,'global_components_included':False,'official_selection_included':False,'production_authorized':False},
            'global_transaction_rehearsal_rc22': {'tables':list(global_transaction_rehearsal.TABLES),'anchor_tables':list(global_transaction_rehearsal.ANCHORS),'rollback_only':True,'phase1_combined_included':False,'official_selection_included':False,'production_authorized':False},
            'federated_transaction_rehearsal_rc22': {'tables':list(federated_transaction_rehearsal.TABLES),'anchor_tables':list(federated_transaction_rehearsal.ANCHORS),'rollback_only':True,'primary_sealed_anchor_reused':True,'secondary_anchors_synthetic':True,'official_selection_included':False,'selection_inventory_read_only':True,'selection_target_must_be_empty':True,'synthetic_selection_test_tables':list(federated_transaction_rehearsal.SELECTION_TABLES),'synthetic_selection_shared_savepoint':True,'historical_approvals_migrated':False,'production_authorized':False},
            'normalized_journal_commands_rc22': {'functions':sorted(cloud4_functions),'scope':'disposable_postgresql_recipe_only','amendment_declared':True,'http_exposed':False,'production_authorized':False,'physical_sql_test_required':True},
            'relationships': relations, 'import_center_relationships': import_relations, 'fiscal_register_relationships': fiscal_relations, 'source_checks': checks,
            'index_review': {'before_uncovered': previous_uncovered, 'after_uncovered': len(uncovered),
                             'priority_remaining': len(remaining_priority),
                             'new_indexes': inventory['explicit_indexes'] - before.report()['explicit_indexes'],
                             'uncovered_by_schema': dict(sorted(Counter(r['source'].split('.')[0] for r in uncovered).items()))},
            'errors': errors, 'static_checks_passed': not errors,
            'postgresql_executed': False, 'production_authorized': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--private-mpi', action='store_true')
    args = parser.parse_args()
    report = audit(include_private=args.private_mpi)
    payload = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
    if args.output:
        with args.output.open('x', encoding='utf-8') as file:
            file.write(payload)
    else:
        print(payload, end='')
    return int(not report['static_checks_passed'])


if __name__ == '__main__':
    raise SystemExit(main())
