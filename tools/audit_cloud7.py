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
