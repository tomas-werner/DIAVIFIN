"""RC02.2: deterministic field-level catalogue audit and CSV reconciliation.
No database connections, business data, permissions, generic SQL or write routes.
"""
import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from tools.reconcile_catalog_rc22 import contract, sql_seeds, literal
from tools.v5_rc02_audit import inventory
from tools.v5_preflight import cte
from backend.grid_query import catalog
from backend import normalized_read as reader, normalized_references as refs
from backend import normalized_commercial_references as commercial, normalized_accounting_setup as accounting

ROOT = Path(__file__).resolve().parents[1]
VERSION = 'diavifin.v5.rc022.form-contract.v1'
HEADERS = ('form_code','field_key','sql_form','sql_field','definition_state','field_state','column_state','primary_link_state','extra_fields','extra_forms')
STATES = {
    'definition_state': {'ok','missing','target_mismatch','family_mismatch','unsafe_enabled'},
    'field_state': {'ok','missing','input_type_mismatch','required_mismatch','readonly_mismatch','order_mismatch','display_mode_mismatch'},
    'column_state': {'ok','missing','type_mismatch','nullability_mismatch'},
    'primary_link_state': {'ok','missing'},
}


def build():
    c=contract(); inv=inventory(); _, seeds=sql_seeds()
    columns={(t,k):(ty,nn) for t,k,ty,nn in inv['columns']}
    new_forms={x[0] for x in c['new_forms']}; new_fields={(x[0],x[1]):x for x in c['new_fields']}
    forms={f['code']:f for f in catalog()['forms']}
    grouped=defaultdict(list); divergences=[]
    for m in c['mappings']:
        f=forms[m['frontend_form']]; src=next(x for x in f['fields'] if x['key']==m['frontend_field'])
        key=(m['sql_form'],m['sql_field']); is_new=key in new_fields
        if is_new:
            row=new_fields[key]; typ,req,ro,order,mode=row[3:8]
        else:
            row=seeds[key]; typ,req,ro,order,mode=row[3].strip("'"),row[4]=='true',row[5]=='true',int(row[6]),row[7].strip("'")
            for k,old,front in [('required',req,bool(src.get('required'))),('readonly',ro,bool(src.get('readonly')))]:
                if old!=front:divergences.append({'form':f['code'],'field':src['key'],'property':k,'historical_sql':old,'frontend':front})
        dtype,nn=columns[(m['table'],m['sql_field'])]
        t=m['table']; col=m['sql_field']
        write=set()
        if t in refs.FORMS:write={'code','name'}|({'establishment_id','cost_center_id'} if t=='core.project' else set())
        if t in commercial.FIELDS:write=set(commercial.FIELDS[t])
        if t in accounting.WRITE_FORMS:write=set(accounting.ACCOUNT_FIELDS if t==accounting.ACCOUNT else accounting.JOURNAL_FIELDS)
        grouped[f['code']].append({'key':src['key'],'label':src['label'],'sql_field':col,'sql_type':dtype,'sql_not_null':nn,'seed_missing':is_new,
          'expected_input_type':typ,'expected_required':req,'expected_readonly':ro,'expected_order':order,'expected_display_mode':mode,
          'historical_http_read_column':col in reader.COLUMNS.get(t,()),'v5_draft_create_column':col in write})
    result=[]
    for code,f in forms.items():
        rows=grouped[code]; t=next(m['table'] for m in c['mappings'] if m['frontend_form']==code)
        services=[]
        if t in reader.COLUMNS:services.append({'name':'backend.normalized_read','actions':['historical_http_read']})
        if t in refs.FORMS:services.append({'name':'backend.normalized_references','actions':['list','create_draft','rename_draft']})
        if t in commercial.FIELDS:services.append({'name':'backend.normalized_commercial_references','actions':['list','create_draft','rename_draft']})
        if t in accounting.FORMS:services.append({'name':'backend.normalized_accounting_setup','actions':['list']+(['create_draft','rename_draft'] if t in accounting.WRITE_FORMS else (['calendar_diagnostic'] if t==accounting.YEAR else []))})
        result.append({'form_code':code,'label':f['label'],'family':f['family'],'sql_form':t,'seed_missing':t in new_forms,'fields':rows,'explicit_services':services,'runtime_verified':False})
    stats={'forms':len(result),'fields':sum(len(f['fields']) for f in result),'missing_forms':sum(f['seed_missing'] for f in result),
           'missing_fields':sum(x['seed_missing'] for f in result for x in f['fields']),
           'historical_http_read_forms':sum(any(s['name']=='backend.normalized_read' for s in f['explicit_services']) for f in result),
           'explicit_service_forms':sum(bool(f['explicit_services']) for f in result),
           'draft_create_forms':sum(any('create_draft' in s['actions'] for s in f['explicit_services']) for f in result),
           'historical_http_read_fields':sum(x['historical_http_read_column'] for f in result for x in f['fields']),
           'draft_create_fields':sum(x['v5_draft_create_column'] for f in result for x in f['fields']),
           'frontend_metadata_divergences':len(divergences)}
    if (stats['forms'],stats['fields'],stats['missing_forms'],stats['missing_fields'])!=(115,1645,8,52):raise ValueError('Unexpected reference totals')
    return {'contract':VERSION,'summary':stats,'forms':result,'known_frontend_divergences':divergences,'physical_postgresql_verified':False,'production_authorized':False}


def diagnostic(c):
    rows=[]
    for f in c['forms']:
        schema,table=f['sql_form'].split('.')
        for x in f['fields']:
            rows.append((f['form_code'],x['key'],f['sql_form'],x['sql_field'],schema,table,f['family'],f['seed_missing'],x['sql_type'],x['sql_not_null'],x['expected_input_type'],x['expected_required'],x['expected_readonly'],x['expected_order'],x['expected_display_mode']))
    exp=cte('expected',['form_code','field_key','sql_form','sql_field','schema_name','table_name','family','must_be_disabled','sql_type','not_null','input_type','required','read_only','sort_order','display_mode'],rows)
    return '''-- RC02.2: metadata only; run AFTER the cumulative structural diagnostic.
-- PostgreSQL 15+, authorized isolated recipe branch, no business rows.
-- If configuration tables are absent, STOP and resolve the structural audit.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path = pg_catalog;
SET LOCAL standard_conforming_strings = on;
SET LOCAL statement_timeout = '60s';
SET LOCAL lock_timeout = '5s';
WITH
'''+exp+''',
expected_forms AS (SELECT DISTINCT sql_form FROM expected),
extra_forms AS (
 SELECT count(*) AS n FROM configuration.form_definition d
 LEFT JOIN expected_forms e ON e.sql_form=d.code WHERE e.sql_form IS NULL
), extra_fields AS (
 SELECT f.form_code,count(*) AS n FROM configuration.form_field f
 LEFT JOIN expected e ON e.sql_form=f.form_code AND e.sql_field=f.field_name
 WHERE e.sql_form IS NULL GROUP BY f.form_code
), physical AS (
 SELECT n.nspname::text AS schema_name,t.relname::text AS table_name,a.attname::text AS column_name,
        format_type(a.atttypid,a.atttypmod) AS sql_type,a.attnotnull AS not_null
 FROM pg_class t JOIN pg_namespace n ON n.oid=t.relnamespace
 JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum>0 AND NOT a.attisdropped
 WHERE t.relkind IN ('r','p')
)
SELECT e.form_code,e.field_key,e.sql_form,e.sql_field,
 CASE WHEN d.code IS NULL THEN 'missing'
      WHEN (d.target_schema,d.target_table) IS DISTINCT FROM (e.schema_name,e.table_name) THEN 'target_mismatch'
      WHEN d.family_code::text IS DISTINCT FROM e.family THEN 'family_mismatch'
      WHEN e.must_be_disabled AND d.enabled THEN 'unsafe_enabled' ELSE 'ok' END AS definition_state,
 CASE WHEN f.form_code IS NULL THEN 'missing'
      WHEN f.input_type IS DISTINCT FROM e.input_type THEN 'input_type_mismatch'
      WHEN f.required IS DISTINCT FROM e.required THEN 'required_mismatch'
      WHEN f.read_only IS DISTINCT FROM e.read_only THEN 'readonly_mismatch'
      WHEN f.sort_order IS DISTINCT FROM e.sort_order THEN 'order_mismatch'
      WHEN f.display_mode IS DISTINCT FROM e.display_mode THEN 'display_mode_mismatch' ELSE 'ok' END AS field_state,
 CASE WHEN p.column_name IS NULL THEN 'missing'
      WHEN p.sql_type IS DISTINCT FROM e.sql_type THEN 'type_mismatch'
      WHEN p.not_null IS DISTINCT FROM e.not_null THEN 'nullability_mismatch' ELSE 'ok' END AS column_state,
 CASE WHEN l.form_code IS NULL THEN 'missing' ELSE 'ok' END AS primary_link_state,
 coalesce(x.n,0) AS extra_fields, a.n AS extra_forms
FROM expected e
LEFT JOIN configuration.form_definition d ON d.code=e.sql_form
LEFT JOIN configuration.form_field f ON f.form_code=e.sql_form AND f.field_name=e.sql_field
LEFT JOIN configuration.form_family_link l ON l.form_code=e.sql_form AND l.family_code::text=e.family
LEFT JOIN physical p ON p.schema_name=e.schema_name AND p.table_name=e.table_name AND p.column_name=e.sql_field
LEFT JOIN extra_fields x ON x.form_code=e.sql_form
CROSS JOIN extra_forms a
ORDER BY e.form_code,e.field_key;
ROLLBACK;
'''


def reconcile(c, stream):
    expected={(f['form_code'],x['key']):(f['sql_form'],x['sql_field']) for f in c['forms'] for x in f['fields']}
    inp=csv.DictReader(stream)
    if tuple(inp.fieldnames or ())!=HEADERS:raise ValueError('Unexpected CSV columns/order; export the complete diagnostic result')
    by_form=defaultdict(list); seen=set(); extras=set()
    for row in inp:
        k=(row['form_code'],row['field_key'])
        if None in row or k in seen or expected.get(k)!=(row['sql_form'],row['sql_field']):raise ValueError('Unknown, duplicate or wrong field identity')
        seen.add(k)
        for field,values in STATES.items():
            if row[field] not in values:raise ValueError('Unexpected state')
        for field in ('extra_fields','extra_forms'):
            val=row[field]
            if not isinstance(val,str) or not val.isascii() or not val.isdecimal() or len(val)>9:raise ValueError('Invalid count')
            row[field]=int(val)
        extras.add(row['extra_forms']);by_form[k[0]].append(row)
    if seen!=set(expected) or len(extras)!=1:raise ValueError('Incomplete or inconsistent CSV')
    result=[]
    for f in c['forms']:
        code=f['form_code']; rows=by_form[code]
        if any(len({r[k] for r in rows})!=1 for k in ('definition_state','primary_link_state','extra_fields')):raise ValueError('Inconsistent per-form result')
        issues=[{k:r[k] for k in ('field_key','sql_field',*STATES)} for r in rows if any(r[k]!='ok' for k in STATES)]
        result.append({'form_code':code,'fields':len(rows),'definition_state':rows[0]['definition_state'],'primary_link_state':rows[0]['primary_link_state'],'extra_fields':rows[0]['extra_fields'],'field_state_counts':dict(Counter(r['field_state'] for r in rows)),'column_state_counts':dict(Counter(r['column_state'] for r in rows)),'issues':issues,'metadata_aligned':not issues and not rows[0]['extra_fields'],'runtime_verified':False})
    return {'contract':VERSION,'source':'operator_supplied_unverified_csv','forms':result,'summary':{'forms_reported':len(result),'fields_reported':len(seen),'forms_without_reported_discrepancies':sum(r['metadata_aligned'] for r in result),'forms_missing':sum(r['definition_state']=='missing' for r in result),'fields_missing':sum(r['field_state_counts'].get('missing',0) for r in result),'extra_forms':next(iter(extras))},'physical_postgresql_verified':False,'runtime_verified':False,'production_authorized':False}


def generate(out):
    out=Path(out);out.mkdir(parents=True,exist_ok=True);c=build()
    (out/'00_DIAGNOSTIC_FORMULAIRES.sql').write_text(diagnostic(c),encoding='utf-8')
    (out/'01_CONTRAT_FORMULAIRES.json').write_text(json.dumps(c,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return c


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--observations',type=Path);a=p.parse_args()
    if a.observations:
        if a.observations.stat().st_size>4_000_000:raise ValueError('CSV too large')
        c=build()
        with a.observations.open(encoding='utf-8-sig',newline='') as stream:r=reconcile(c,stream)
        r['source_sha256']=hashlib.sha256(a.observations.read_bytes()).hexdigest()
        with a.output.open('x',encoding='utf-8') as out:json.dump(r,out,ensure_ascii=False,indent=2);out.write('\n')
        print(json.dumps(r['summary'],ensure_ascii=False))
    else:print(json.dumps(generate(a.output)['summary'],ensure_ascii=False))
if __name__=='__main__':main()
