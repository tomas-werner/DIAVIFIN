"""V5 preparation: generate deterministic read-only Neon structural checks.
No database connection, no migration, no approval. Existing RC22 inventory is
used as the reference; runtime SQL must be tested separately on PostgreSQL.
"""
import argparse
import csv
import json
import re
from pathlib import Path
from collections import Counter
from tools.audit_cloud7 import build_inventory
from tools.reconcile_catalog_rc22 import contract, literal
from backend.grid_query import catalog
from backend.legacy_normalization import ALIASES

ROOT = Path(__file__).resolve().parents[1]
VERSION = 'diavifin.v5.structural-preflight.v1'


def expected_type(definition):
    token = definition.split()[0].lower()
    if token == 'timestamptz':
        return 'timestamp with time zone'
    if re.fullmatch(r'char\(\d+\)', token):
        return 'character' + token[4:]
    if re.fullmatch(r'varchar\(\d+\)', token):
        return 'character varying' + token[7:]
    if re.fullmatch(r'(bigint|smallint|integer|text|date|boolean|jsonb|name|xid8|numeric\(\d+,\d+\)|core\.[a-z_]+)', token):
        return token
    raise ValueError('Unrecognized type: ' + token)


def inventory():
    inv = build_inventory()
    report = inv.report()
    if report['errors']:
        raise ValueError('Reference schema contains errors')
    tables = sorted(inv.tables)
    columns = sorted((t, c, expected_type(d), bool(re.search(r'\b(?:NOT NULL|PRIMARY KEY)\b', d, re.I)))
                     for t in tables for c, d in inv.tables[t]['columns'].items())
    fks = sorted(set((child, tuple(cols), parent, tuple(refs)) for child, cols, parent, refs in inv.fks))
    keys = sorted(set((t, tuple(k)) for t in tables for k in inv.tables[t]['keys']))
    views = sorted(inv.views)
    cat = contract()
    counts = Counter(m['frontend_form'] for m in cat['mappings'])
    added = {row[0] for row in cat['new_forms']}
    forms = []
    for f in catalog()['forms']:
        code = f['code']; target = ALIASES.get(code, code)
        forms.append({'form_code': code, 'label': f['label'], 'family': f['family'],
                      'target_table': target, 'fields': counts[code],
                      'sql_catalog_seed': 'missing' if target in added else 'present',
                      'runtime_acceptance': 'not_validated',
                      'read_proof': '', 'write_or_readonly_proof': '', 'permission_proof': '',
                      'migration_proof': '', 'business_signoff': ''})
    assert len(forms) == cat['summary']['frontend_forms']
    assert sum(f['fields'] for f in forms) == cat['summary']['frontend_fields']
    assert len(columns) == report['columns'] and len(fks) == report['foreign_keys']
    return {'contract': VERSION, 'baseline_build': '4.0-rc22', 'target_release': '5.0',
            'reference': {'tables': len(tables), 'columns': len(columns), 'foreign_keys': len(fks),
                          'unique_key_shapes': len(keys), 'views': len(views), 'schemas': len(inv.schemas),
                          'forms': len(forms), 'form_fields': sum(f['fields'] for f in forms)},
            'schemas': sorted(inv.schemas), 'tables': tables, 'columns': columns,
            'foreign_keys': fks, 'keys': keys, 'views': views, 'forms': forms,
            'runtime_verified': False, 'production_authorized': False}


def sql_value(value):
    if isinstance(value, (tuple, list)):
        return 'ARRAY[' + ','.join(literal(x) for x in value) + ']::text[]'
    return literal(value)


def cte(name, cols, rows):
    if not rows:
        raise ValueError('Expected non-empty inventory')
    return name + '(' + ','.join(cols) + ') AS (VALUES\n' + ',\n'.join('  (' + ','.join(sql_value(x) for x in r) + ')' for r in rows) + '\n)'


HEADER = '''-- DIAVIFIN V5.0 PREPARATION / RC22 baseline. READ ONLY.
-- Execute on an authorized Neon branch, preferably an isolated recipe.
-- Catalog metadata only; no business rows, no credentials, no DDL or DML.
-- Requires PostgreSQL 15+; all expected objects derived from the RC22 source.
-- This is not a migration or a certification of RLS, triggers or financial correctness.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path = pg_catalog;
SET LOCAL standard_conforming_strings = on;
SET LOCAL statement_timeout = '60s';
SET LOCAL lock_timeout = '5s';
'''


def structural_sql(inv):
    expected = [cte('expected_schemas', ['schema_name'], [(s,) for s in inv['schemas']]),
                cte('expected_tables', ['table_name'], [(t,) for t in inv['tables']]),
                cte('expected_columns', ['table_name','column_name','column_type','must_not_null'], inv['columns']),
                cte('expected_fk', ['child','child_columns','parent','parent_columns'], inv['foreign_keys']),
                cte('expected_key', ['table_name','key_columns'], inv['keys']),
                cte('expected_views', ['view_name'], [(v,) for v in inv['views']])]
    return HEADER + 'WITH\n' + ',\n'.join(expected) + ''',
actual_tables AS (
 SELECT c.oid,n.nspname||'.'||c.relname AS table_name
 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 JOIN expected_schemas s ON s.schema_name=n.nspname
 WHERE c.relkind IN ('r','p')
), actual_columns AS (
 SELECT t.table_name,a.attname::text AS column_name,format_type(a.atttypid,a.atttypmod) AS column_type,a.attnotnull AS not_null
 FROM actual_tables t JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum>0 AND NOT a.attisdropped
), actual_fk AS (
 SELECT t.table_name AS child, ARRAY(SELECT a.attname::text FROM unnest(c.conkey) WITH ORDINALITY k(num,ord) JOIN pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=k.num ORDER BY k.ord) AS child_columns,
        n.nspname||'.'||p.relname AS parent, ARRAY(SELECT a.attname::text FROM unnest(c.confkey) WITH ORDINALITY k(num,ord) JOIN pg_attribute a ON a.attrelid=c.confrelid AND a.attnum=k.num ORDER BY k.ord) AS parent_columns,
        c.convalidated AS validated
 FROM pg_constraint c JOIN actual_tables t ON t.oid=c.conrelid
 JOIN pg_class p ON p.oid=c.confrelid JOIN pg_namespace n ON n.oid=p.relnamespace
 WHERE c.contype='f'
), actual_key AS (
 SELECT DISTINCT t.table_name, ARRAY(SELECT a.attname::text FROM unnest(i.indkey::smallint[]) WITH ORDINALITY k(num,ord) JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=k.num WHERE k.ord<=i.indnkeyatts ORDER BY k.ord) AS key_columns
 FROM pg_index i JOIN actual_tables t ON t.oid=i.indrelid
 WHERE i.indisunique AND i.indisvalid AND i.indisready AND i.indpred IS NULL AND i.indexprs IS NULL
), actual_views AS (
 SELECT n.nspname||'.'||c.relname AS view_name FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 JOIN expected_schemas s ON s.schema_name=n.nspname WHERE c.relkind IN ('v','m')
), issues(severity,check_name,object_name,expected,actual) AS (
 SELECT 'BLOCK','schema_missing',e.schema_name,'present','absent' FROM expected_schemas e WHERE NOT EXISTS(SELECT 1 FROM pg_namespace n WHERE n.nspname=e.schema_name)
 UNION ALL SELECT 'BLOCK','table_missing',e.table_name,'present','absent' FROM expected_tables e WHERE NOT EXISTS(SELECT 1 FROM actual_tables a WHERE a.table_name=e.table_name)
 UNION ALL SELECT 'BLOCK','column_missing',e.table_name||'.'||e.column_name,e.column_type,'absent' FROM expected_columns e WHERE NOT EXISTS(SELECT 1 FROM actual_columns a WHERE (a.table_name,a.column_name)=(e.table_name,e.column_name))
 UNION ALL SELECT 'BLOCK','type_mismatch',e.table_name||'.'||e.column_name,e.column_type,a.column_type FROM expected_columns e JOIN actual_columns a USING(table_name,column_name) WHERE e.column_type<>a.column_type
 UNION ALL SELECT 'BLOCK','declared_not_null_missing',e.table_name||'.'||e.column_name,'NOT NULL','nullable' FROM expected_columns e JOIN actual_columns a USING(table_name,column_name) WHERE e.must_not_null AND NOT a.not_null
 UNION ALL SELECT 'BLOCK','fk_missing',e.child||'('||array_to_string(e.child_columns,',')||')',e.parent||'('||array_to_string(e.parent_columns,',')||')','absent' FROM expected_fk e WHERE NOT EXISTS(SELECT 1 FROM actual_fk a WHERE (a.child,a.child_columns,a.parent,a.parent_columns)=(e.child,e.child_columns,e.parent,e.parent_columns))
 UNION ALL SELECT 'BLOCK','fk_not_validated',e.child||'('||array_to_string(e.child_columns,',')||')',e.parent||'('||array_to_string(e.parent_columns,',')||')','NOT VALID' FROM expected_fk e WHERE EXISTS(SELECT 1 FROM actual_fk a WHERE (a.child,a.child_columns,a.parent,a.parent_columns)=(e.child,e.child_columns,e.parent,e.parent_columns)) AND NOT EXISTS(SELECT 1 FROM actual_fk a WHERE (a.child,a.child_columns,a.parent,a.parent_columns)=(e.child,e.child_columns,e.parent,e.parent_columns) AND a.validated)
 UNION ALL SELECT 'BLOCK','unique_key_missing',e.table_name||'('||array_to_string(e.key_columns,',')||')','valid unique index','absent' FROM expected_key e WHERE NOT EXISTS(SELECT 1 FROM actual_key a WHERE (a.table_name,a.key_columns)=(e.table_name,e.key_columns))
 UNION ALL SELECT 'BLOCK','view_missing',e.view_name,'present','absent' FROM expected_views e WHERE NOT EXISTS(SELECT 1 FROM actual_views a WHERE a.view_name=e.view_name)
 UNION ALL SELECT 'REVIEW','extra_table',a.table_name,'not in reference','present' FROM actual_tables a WHERE NOT EXISTS(SELECT 1 FROM expected_tables e WHERE e.table_name=a.table_name)
 UNION ALL SELECT 'REVIEW','extra_column',a.table_name||'.'||a.column_name,'not in reference',a.column_type FROM actual_columns a JOIN expected_tables t USING(table_name) WHERE NOT EXISTS(SELECT 1 FROM expected_columns e WHERE (e.table_name,e.column_name)=(a.table_name,a.column_name))
 UNION ALL SELECT 'REVIEW','extra_fk',a.child||'('||array_to_string(a.child_columns,',')||')','not in reference',a.parent||'('||array_to_string(a.parent_columns,',')||')' FROM actual_fk a JOIN expected_tables t ON t.table_name=a.child WHERE NOT EXISTS(SELECT 1 FROM expected_fk e WHERE (e.child,e.child_columns,e.parent,e.parent_columns)=(a.child,a.child_columns,a.parent,a.parent_columns))
 UNION ALL SELECT 'REVIEW','pilot_present','public.pilot_records','separate normalized target','present' WHERE to_regclass('public.pilot_records') IS NOT NULL
 UNION ALL SELECT 'BLOCK','unsupported_postgresql','server_version_num','>=150000',current_setting('server_version_num') WHERE current_setting('server_version_num')::integer<150000
), counts AS (
 SELECT 'INFO'::text AS severity,'environment'::text AS check_name,'database'::text AS object_name,'authorized recipe'::text AS expected,current_database()::text AS actual
 UNION ALL SELECT 'INFO','environment','server_version','PostgreSQL 15+',current_setting('server_version')
 UNION ALL SELECT 'INFO','count','tables',(SELECT count(*)::text FROM expected_tables),(SELECT count(*)::text FROM actual_tables a JOIN expected_tables e USING(table_name))
 UNION ALL SELECT 'INFO','count','columns',(SELECT count(*)::text FROM expected_columns),(SELECT count(*)::text FROM actual_columns a JOIN expected_columns e USING(table_name,column_name))
 UNION ALL SELECT 'INFO','count','foreign_keys',(SELECT count(*)::text FROM expected_fk),(SELECT count(*)::text FROM expected_fk e WHERE EXISTS(SELECT 1 FROM actual_fk a WHERE (a.child,a.child_columns,a.parent,a.parent_columns)=(e.child,e.child_columns,e.parent,e.parent_columns) AND a.validated))
 UNION ALL SELECT 'INFO','count','unique_key_shapes',(SELECT count(*)::text FROM expected_key),(SELECT count(*)::text FROM expected_key e WHERE EXISTS(SELECT 1 FROM actual_key a WHERE (a.table_name,a.key_columns)=(e.table_name,e.key_columns)))
 UNION ALL SELECT 'INFO','count','views',(SELECT count(*)::text FROM expected_views),(SELECT count(*)::text FROM actual_views a JOIN expected_views e USING(view_name))
 UNION ALL SELECT CASE WHEN count(*) FILTER(WHERE severity='BLOCK')>0 THEN 'BLOCK' ELSE 'INFO' END,'summary','blocking_differences','0',(count(*) FILTER(WHERE severity='BLOCK'))::text FROM issues
 UNION ALL SELECT 'INFO','summary','review_differences','review each',(count(*) FILTER(WHERE severity='REVIEW'))::text FROM issues
 UNION ALL SELECT 'INFO','summary','production_authorized','false','false'
)
SELECT * FROM counts UNION ALL SELECT * FROM issues
ORDER BY severity,check_name,object_name,expected,actual;
ROLLBACK;
'''


def permissions_sql(inv):
    return HEADER + 'WITH ' + cte('expected_tables', ['table_name'], [(t,) for t in inv['tables']]) + '''
SELECT e.table_name, current_user::text AS tested_role, c.oid IS NOT NULL AS table_present,
       c.relrowsecurity AS rls_enabled, c.relforcerowsecurity AS rls_forced,
       has_table_privilege(current_user,c.oid,'SELECT') AS can_select,
       has_table_privilege(current_user,c.oid,'INSERT') AS can_insert,
       has_table_privilege(current_user,c.oid,'UPDATE') AS can_update,
       has_table_privilege(current_user,c.oid,'DELETE') AS can_delete,
       (SELECT count(*) FROM pg_policy p WHERE p.polrelid=c.oid) AS policy_count,
       'INVENTORY_ONLY_NOT_PERMISSION_TEST'::text AS conclusion
FROM expected_tables e LEFT JOIN pg_class c ON c.oid=to_regclass(e.table_name)
ORDER BY e.table_name;
ROLLBACK;
'''


def generate(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    inv = inventory()
    (out/'00_DIAGNOSTIC_PHYSIQUE_NEON.sql').write_text(structural_sql(inv), encoding='utf-8')
    (out/'01_INVENTAIRE_DROITS_RLS.sql').write_text(permissions_sql(inv), encoding='utf-8')
    (out/'02_REFERENCE_STRUCTURE.json').write_text(json.dumps(inv, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    with (out/'03_RECETTE_115_FORMULAIRES.csv').open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(inv['forms'][0]), delimiter=';')
        w.writeheader(); w.writerows(inv['forms'])
    return inv['reference']


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    print(json.dumps(generate(a.output), indent=2))


if __name__ == '__main__':
    main()
