"""RC11: exact independent re-read of mapped normalized recipe business rows.
No writes, no migration of unmapped source fields or production authorization.
The caller must hold a consistent target transaction and rebuild the source plan.
"""
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from sqlalchemy import text
from . import normalized_bridge as b, legacy_normalization as legacy
from .normalized_read import SOFT_DELETE
from . import asset_projection as assets, import_projection as imports, treasury_projection as treasury, analysis_projection as analysis

# Explicit target-only fields deliberately left empty in the recipe. No user,
# document, contract or approval may be silently manufactured by migration.
NULL_FIELDS = {
    'accounting.statement_snapshot': {'approved_by', 'approved_at', 'source_document_id', 'created_by'},
    'accounting.balance_snapshot': {'approved_by', 'approved_at', 'source_document_id', 'created_by'},
    'operations.invoice': {'contract_id'},
    'operations.invoice_line': {'item_id'},
    'workflow.mission': {'coordinator_id', 'created_by', 'updated_by', 'deleted_at'},
    'workflow.task': {'mission_id', 'assigned_to', 'source_document_id', 'period_id', 'collaborator_id'},
}
TABLES = (*b.TABLES, *legacy.ALIASES.values(), 'accounting.journal', *assets.TABLES, *imports.TABLES, *treasury.TABLES, *analysis.TABLES)
REFERENCE_TABLES = frozenset(('core.company', 'core.fiscal_year', 'core.period', 'accounting.account', 'accounting.journal'))


def expected_values(row, ids, company, organization, links):
    table = row['table']
    values = {k: None for k in NULL_FIELDS.get(table, ())}
    if table not in analysis.IMMUTABLE_CONFIG and (table in SOFT_DELETE or table in ('workflow.task', 'accounting.journal', *assets.TABLES, *imports.TABLES, *treasury.TABLES, *analysis.TABLES)):
        values.update(deleted_at=None, source_document_id=None, created_by=None, updated_by=None)
    values.update({k: None for k in b.OPTIONAL_REFERENCES.get(table, ())})
    values.update({k: None for k in assets.OPTIONAL.get(table, ())})
    values.update({k: None for k in imports.OPTIONAL.get(table, ())})
    values.update({k: None for k in treasury.OPTIONAL.get(table, ())})
    values.update({k: None for k in analysis.OPTIONAL.get(table, set()) | analysis.USER_FIELDS.get(table, set()) | analysis.NULL_TARGET.get(table, set())})
    values.update(row['values'])
    values.update({k: ids[sid] for k, sid in row['references'].items()})
    if table == 'core.company':
        values.update(organization_id=organization, group_id=ids.get(links['group_source_id']),
                      local_sector_id=ids.get(links['local_sector_source_id']))
    elif table == 'core.company_group':
        values['organization_id'] = organization
    else:
        values['company_id'] = company
    if table == 'accounting.journal':
        values.update(source_type='import', validation_status='draft')
    if table == 'accounting.balance_line':
        net = values['opening_debit'] - values['opening_credit'] + values['movement_debit'] - values['movement_credit']
        values.update(closing_debit=max(net, Decimal(0)), closing_credit=max(-net, Decimal(0)))
    if table == 'accounting.adjustment':
        values['delta'] = values['adjusted_amount'] - values['original_amount']
    if table == 'operations.invoice_line':
        values.update(b.invoice_totals(values))
    return values


def equal(actual, expected):
    if isinstance(expected, Decimal):
        try:
            return actual is not None and Decimal(str(actual)) == expected
        except (ValueError, ArithmeticError):
            return False
    if isinstance(expected, datetime):
        if isinstance(actual,str):
            try: actual=datetime.fromisoformat(actual)
            except ValueError:return False
        return isinstance(actual,datetime) and actual.tzinfo is not None and actual==expected
    if isinstance(expected, date):
        return actual == expected or actual == expected.isoformat()
    return actual == expected


def business_rows(plan):
    q = plan['legacy']
    return q['base']['rows'] + q['extra'] + plan['journals'] + plan.get('assets', {}).get('rows', []) + plan.get('import_history', {}).get('rows', []) + plan.get('treasury_history', {}).get('rows', []) + plan.get('analysis_history', {}).get('rows', [])


def mapped_rows(plan):
    return business_rows(plan) + plan['analytic']['dimensions'] + plan['budget']['rows'] + plan.get('code_policy_rows', [])


def verify(conn, plan, ids, company, *, organization=None):
    """One query per mapped table, including empty tables; compare all mapped
    columns, optional NULL references, generated amounts and protected metadata.
    Analytic assignments and budgets are checked by their existing verifiers.
    """
    q = plan['legacy']
    rows = business_rows(plan)
    grouped = defaultdict(list)
    for row in rows:
        if row['table'] not in TABLES:
            raise ValueError('RC11 table non autorisee.')
        grouped[row['table']].append(row)
    actual_org = conn.execute(text('SELECT organization_id FROM core.company WHERE id=:c'), {'c': company}).scalar_one_or_none()
    if actual_org is None or (organization is not None and actual_org != organization):
        raise ValueError('RC11 organisation non reconciliee.')
    organization = actual_org
    # The combined projection is one company in a dedicated empty recipe.
    orgs = conn.execute(text('SELECT id FROM core.organization')).scalars().all()
    companies = conn.execute(text('SELECT id FROM core.company')).scalars().all()
    if orgs != [organization] or companies != [company]:
        raise ValueError('RC11 perimetre organisation/societe divergent.')
    counts = {}
    fields_checked = 0
    for table in TABLES:
        expected = {ids[r['source_id']]: expected_values(r, ids, company, organization, q['company_links']) for r in grouped[table]}
        if table=='operations.invoice':
            for link in plan.get('markets',{}).get('links',[]):
                expected[ids[link['source_id']]]['contract_id']=ids[link['contract_source_id']]
        if len(expected) != len(grouped[table]):
            raise ValueError('RC11 identifiants cibles dupliques : ' + table)
        cols = sorted(set().union(*(v.keys() for v in expected.values()))) if expected else []
        scope = 'id' if table == 'core.company' else 'organization_id' if table == 'core.company_group' else 'company_id'
        bound = organization if scope == 'organization_id' else company
        selected = [f'CAST({k} AS TEXT) AS {k}' if k in (imports.JSON_FIELDS.get(table, set()) | analysis.JSON_FIELDS.get(table, set())) else k for k in cols]
        historical_filter = " AND id NOT IN (SELECT batch_id FROM accounting.sage_batch WHERE company_id=:scope)" if table == imports.BATCH and plan.get("historical_sage",{}).get("batches") else ""
        actual = conn.execute(text(f'SELECT {",".join(["id", *selected])} FROM {table} WHERE {scope}=:scope{historical_filter}'), {'scope': bound}).mappings().all()
        got = {r['id']: r for r in actual}
        if len(got) != len(actual) or set(got) != set(expected):
            raise ValueError('RC11 identifiants SQL divergents : ' + table)
        for rid, wanted in expected.items():
            for field, value in wanted.items():
                if not (imports.equal_json(got[rid][field], value) if field in (imports.JSON_FIELDS.get(table, set()) | analysis.JSON_FIELDS.get(table, set())) else equal(got[rid][field], value)):
                    raise ValueError('RC11 contenu SQL divergent : ' + table + '.' + field)
                fields_checked += 1
        counts[table] = len(expected)
    return {'scope': 'mapped_base_and_legacy_recipe_only', 'tables_checked': len(counts),
            'rows_checked': sum(counts.values()), 'fields_checked': fields_checked,
            'rows_by_table': counts, 'reference_rows_verified': sum(counts[t] for t in REFERENCE_TABLES),
            'unmapped_rows_certified': False, 'production_authorized': False}
