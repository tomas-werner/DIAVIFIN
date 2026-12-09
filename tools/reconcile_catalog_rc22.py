"""RC22: deterministic catalogue metadata reconciliation, no live database connection.
Generate separate diagnostic, rollback simulation and installation scripts for a
verified disposable normalized PostgreSQL database. No business DDL or writes.
"""
import argparse
import json
from pathlib import Path
from collections import Counter
from tools.audit_schema import parts
from tools.audit_cloud7 import build_inventory
from backend.grid_query import catalog
from backend.legacy_normalization import ALIASES

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = 'diavifin.rc22.catalog-metadata.v1'


def literal(value):
    if type(value) is bool:
        return 'true' if value else 'false'
    if type(value) is int:
        return str(value)
    if not isinstance(value, str) or '\x00' in value:
        raise ValueError('Invalid SQL literal')
    return "'" + value.replace("'", "''") + "'"


def values(rows):
    return ',\n'.join('    ('+', '.join(literal(x) for x in row)+')' for row in rows)


def sql_seeds():
    commands = parts((ROOT/'database/DIAVIFIN_database.sql').read_text(encoding='utf-8'))
    def extract(table):
        statement, = [s for s in commands if s.startswith('INSERT INTO configuration.'+table+'(')]
        return [parts(s[1:-1], ',', True) for s in parts(statement.split('VALUES',1)[1], ',', True)]
    forms = {r[0].strip("'"): r for r in extract('form_definition')}
    fields = {(r[0].strip("'"),r[1].strip("'")):r for r in extract('form_field')}
    return forms, fields


def contract():
    existing_forms, existing_fields = sql_seeds()
    inventory = build_inventory()
    if inventory.report()['errors']:
        raise ValueError('Physical schema inventory contains errors')
    forms, fields, new_forms, new_fields, mappings = [], [], [], [], []
    for form in catalog()['forms']:
        source = form['code']; target = ALIASES.get(source, source)
        schema, table = target.split('.')
        if target not in inventory.tables:
            raise ValueError('No physical table: '+target)
        if target in existing_forms:
            old = existing_forms[target]
            if (old[3].strip("'"),old[4].strip("'")) != (schema,table):
                raise ValueError('Existing definition mismatch')
        else:
            # Metadata is documentary, not an authorization or a CRUD adapter.
            new_forms.append((target,form['family'],form['label'],schema,table,'both',1,False))
        forms.append((target,schema,table))
        order = max((int(row[6]) for (code,_),row in existing_fields.items() if code==target), default=0)
        for f in form['fields']:
            key = f['key']; physical = 'job_function' if (source,key)==('local.collaborator','function') else key
            if physical not in inventory.tables[target]['columns']:
                raise ValueError('No physical column: '+target+'.'+physical)
            fields.append((target,physical,schema,table))
            mappings.append({'frontend_form':source,'frontend_field':key,'sql_form':target,'sql_field':physical,'table':target})
            if (target,physical) not in existing_fields:
                order += 1
                mode = f.get('mode','detail')
                if mode not in {'essential','detail','expert'}:
                    raise ValueError('Invalid display mode')
                settings = json.dumps(f.get('settings',{}), ensure_ascii=False, sort_keys=True, separators=(',',':'))
                new_fields.append((target,physical,f['label'],f['type'],bool(f.get('required',False)),True,order,mode,settings))
    if len(set(forms))!=len(forms) or len({r[:2] for r in fields})!=len(fields):
        raise ValueError('Duplicate target mapping')
    if not set(existing_forms)<=set(r[0] for r in forms) or not set(existing_fields)<=set(r[:2] for r in fields):
        raise ValueError('Unexpected seeded rows')
    return {'contract':CONTRACT,'forms':forms,'fields':fields,'new_forms':new_forms,'new_fields':new_fields,
            'mappings':mappings,'summary':{'frontend_forms':len(forms),'frontend_fields':len(fields),
              'seeded_forms':len(existing_forms),'seeded_fields':len(existing_fields),'missing_forms':len(new_forms),
              'missing_fields':len(new_fields),'missing_fields_by_form':dict(Counter(r[0] for r in new_fields)),
              'new_forms_enabled':False,'new_fields_read_only':True,'new_primary_family_links':len(new_forms),'physical_schema_changed':False}}


HEADER = """-- DIAVIFIN RC22 - metadata only. PostgreSQL 15+ UTF8.
-- Verify Neon branch independently: disposable normalized recipe ONLY.
-- No business rows, identities, permissions or production cutover.
"""
GUARD = """SET LOCAL search_path = pg_catalog, public;
SET LOCAL standard_conforming_strings = on;
SET LOCAL statement_timeout = '60s';
SET LOCAL lock_timeout = '5s';
DO $guard$ BEGIN
 IF current_database() !~ '^diavifin_test_[a-z0-9_]{1,40}$'
    OR current_setting('server_version_num')::integer < 150000
    OR current_setting('server_encoding') <> 'UTF8'
    OR to_regclass('public.pilot_records') IS NOT NULL
    OR to_regclass('public.pilot_workspaces') IS NOT NULL
    OR to_regclass('configuration.form_definition') IS NULL
    OR to_regclass('configuration.form_field') IS NULL
    OR to_regclass('configuration.form_preference') IS NULL
    OR to_regclass('configuration.form_family_link') IS NULL
    OR to_regclass('cloud4.submission') IS NULL THEN
  RAISE EXCEPTION 'STOP: normalized disposable recipe required';
 END IF;
END $guard$;
"""


def expected_ctes(c):
    return ('expected_forms(code,target_schema,target_table) AS (VALUES\n'+values(c['forms'])+'),\n'
            'expected_fields(form_code,field_name,target_schema,target_table) AS (VALUES\n'+values(c['fields'])+')')


def diagnostic(c):
    common = expected_ctes(c)
    return HEADER+'BEGIN READ ONLY;\n'+GUARD+f"""WITH {common},
checks(metric,total) AS (
 SELECT 'expected_forms',count(*) FROM expected_forms
 UNION ALL SELECT 'expected_fields',count(*) FROM expected_fields
 UNION ALL SELECT 'missing_forms',count(*) FROM expected_forms e LEFT JOIN configuration.form_definition d USING(code) WHERE d.code IS NULL
 UNION ALL SELECT 'wrong_form_target',count(*) FROM expected_forms e JOIN configuration.form_definition d USING(code) WHERE (d.target_schema,d.target_table) IS DISTINCT FROM (e.target_schema,e.target_table)
 UNION ALL SELECT 'missing_fields',count(*) FROM expected_fields e LEFT JOIN configuration.form_field f USING(form_code,field_name) WHERE f.form_code IS NULL
 UNION ALL SELECT 'missing_physical_columns',count(*) FROM expected_fields e LEFT JOIN information_schema.columns p ON p.table_schema=e.target_schema AND p.table_name=e.target_table AND p.column_name=e.field_name WHERE p.column_name IS NULL
 UNION ALL SELECT 'unexpected_form_codes',count(*) FROM configuration.form_definition d LEFT JOIN expected_forms e USING(code) WHERE e.code IS NULL
 UNION ALL SELECT 'unexpected_field_keys',count(*) FROM configuration.form_field f LEFT JOIN expected_fields e USING(form_code,field_name) WHERE e.form_code IS NULL
 UNION ALL SELECT 'missing_primary_family_links',count(*) FROM configuration.form_definition d LEFT JOIN configuration.form_family_link l ON l.form_code=d.code AND l.family_code=d.family_code WHERE l.form_code IS NULL
), details(kind,object_name,detail) AS (
 SELECT 'form',e.code,e.target_schema||'.'||e.target_table FROM expected_forms e LEFT JOIN configuration.form_definition d USING(code) WHERE d.code IS NULL OR (d.target_schema,d.target_table) IS DISTINCT FROM (e.target_schema,e.target_table)
 UNION ALL SELECT 'field',e.form_code,e.field_name FROM expected_fields e LEFT JOIN configuration.form_field f USING(form_code,field_name) WHERE f.form_code IS NULL
)
SELECT 'metric' AS kind,metric AS object_name,NULL::text AS detail,total FROM checks
UNION ALL SELECT kind,object_name,detail,NULL::bigint FROM details
ORDER BY 1 DESC,2,3;
ROLLBACK;
"""


def change(c, commit=False):
    # Install only the explicitly identified baseline delta. No overwrites of
    # existing metadata, and no wildcard enabling of forms. Reject unexpected
    # states rather than inventing a repair. Lock before rechecking.
    forms,fields = values(c['new_forms']),values(c['new_fields'])
    return HEADER+'BEGIN;\n'+GUARD+f"""LOCK TABLE configuration.form_definition, configuration.form_field, configuration.form_family_link IN SHARE ROW EXCLUSIVE MODE;
CREATE TEMP TABLE rc22_expected_forms(code text PRIMARY KEY,target_schema text,target_table text) ON COMMIT DROP;
INSERT INTO pg_temp.rc22_expected_forms VALUES
{values(c['forms'])};
CREATE TEMP TABLE rc22_expected_fields(form_code text,field_name text,target_schema text,target_table text,PRIMARY KEY(form_code,field_name)) ON COMMIT DROP;
INSERT INTO pg_temp.rc22_expected_fields VALUES
{values(c['fields'])};
CREATE TEMP TABLE rc22_add_forms(code text PRIMARY KEY,family_code char(2),label text,target_schema text,target_table text,entry_mode text,schema_version integer,enabled boolean) ON COMMIT DROP;
INSERT INTO pg_temp.rc22_add_forms VALUES
{forms};
CREATE TEMP TABLE rc22_add_fields(form_code text,field_name text,label text,input_type text,required boolean,read_only boolean,sort_order integer,display_mode text,settings_text text,PRIMARY KEY(form_code,field_name)) ON COMMIT DROP;
INSERT INTO pg_temp.rc22_add_fields VALUES
{fields};
DO $check$ BEGIN
 IF EXISTS(SELECT 1 FROM pg_temp.rc22_expected_fields e LEFT JOIN information_schema.columns p ON p.table_schema=e.target_schema AND p.table_name=e.target_table AND p.column_name=e.field_name WHERE p.column_name IS NULL)
 OR EXISTS(SELECT 1 FROM pg_temp.rc22_expected_forms e LEFT JOIN configuration.form_definition d USING(code) LEFT JOIN pg_temp.rc22_add_forms a USING(code) WHERE (d.code IS NULL AND a.code IS NULL) OR (d.code IS NOT NULL AND (d.target_schema,d.target_table) IS DISTINCT FROM (e.target_schema,e.target_table)))
 OR EXISTS(SELECT 1 FROM configuration.form_definition d LEFT JOIN pg_temp.rc22_expected_forms e USING(code) WHERE e.code IS NULL)
 OR EXISTS(SELECT 1 FROM configuration.form_field f LEFT JOIN pg_temp.rc22_expected_fields e USING(form_code,field_name) WHERE e.form_code IS NULL)
 OR EXISTS(SELECT 1 FROM pg_temp.rc22_expected_fields e LEFT JOIN configuration.form_field f USING(form_code,field_name) LEFT JOIN pg_temp.rc22_add_fields a USING(form_code,field_name) WHERE f.form_code IS NULL AND a.form_code IS NULL)
 OR EXISTS(SELECT 1 FROM pg_temp.rc22_add_forms a JOIN configuration.form_definition d USING(code) WHERE (d.family_code,d.label,d.target_schema,d.target_table,d.entry_mode,d.schema_version,d.enabled) IS DISTINCT FROM (a.family_code,a.label,a.target_schema,a.target_table,a.entry_mode,a.schema_version,a.enabled))
 OR EXISTS(SELECT 1 FROM pg_temp.rc22_add_fields a JOIN configuration.form_field f USING(form_code,field_name) WHERE (f.label,f.input_type,f.required,f.read_only,f.sort_order,f.display_mode,f.settings) IS DISTINCT FROM (a.label,a.input_type,a.required,a.read_only,a.sort_order,a.display_mode,a.settings_text::jsonb))
 OR EXISTS(SELECT 1 FROM pg_temp.rc22_add_fields a JOIN configuration.form_field f ON f.form_code=a.form_code AND f.sort_order=a.sort_order WHERE f.field_name<>a.field_name)
 OR EXISTS(SELECT 1 FROM configuration.form_definition d LEFT JOIN configuration.form_family_link l ON l.form_code=d.code AND l.family_code=d.family_code LEFT JOIN pg_temp.rc22_add_forms a ON a.code=d.code WHERE l.form_code IS NULL AND a.code IS NULL)
 THEN RAISE EXCEPTION 'STOP: incompatible catalogue or incomplete physical schema; no automatic overwrite';
 END IF;
END $check$;
INSERT INTO configuration.form_definition(code,family_code,label,target_schema,target_table,entry_mode,schema_version,enabled)
SELECT code,family_code,label,target_schema,target_table,entry_mode,schema_version,enabled FROM pg_temp.rc22_add_forms WHERE true ON CONFLICT(code) DO NOTHING;
INSERT INTO configuration.form_field(form_code,field_name,label,input_type,required,read_only,sort_order,display_mode,settings)
SELECT form_code,field_name,label,input_type,required,read_only,sort_order,display_mode,settings_text::jsonb FROM pg_temp.rc22_add_fields WHERE true ON CONFLICT(form_code,field_name) DO NOTHING;
INSERT INTO configuration.form_family_link(form_code,family_code)
SELECT code,family_code FROM pg_temp.rc22_add_forms WHERE true ON CONFLICT(form_code,family_code) DO NOTHING;
DO $verify$ BEGIN
 IF (SELECT count(*) FROM configuration.form_definition) <> {len(c['forms'])}
 OR (SELECT count(*) FROM configuration.form_field) <> {len(c['fields'])}
 OR EXISTS(SELECT 1 FROM pg_temp.rc22_expected_fields e LEFT JOIN configuration.form_field f USING(form_code,field_name) WHERE f.form_code IS NULL)
 OR EXISTS(SELECT 1 FROM pg_temp.rc22_add_forms a LEFT JOIN configuration.form_definition d USING(code) WHERE d.code IS NULL OR d.enabled)
 OR EXISTS(SELECT 1 FROM pg_temp.rc22_add_fields a LEFT JOIN configuration.form_field f USING(form_code,field_name) WHERE f.form_code IS NULL OR NOT f.read_only)
 OR EXISTS(SELECT 1 FROM configuration.form_definition d LEFT JOIN configuration.form_family_link l ON l.form_code=d.code AND l.family_code=d.family_code WHERE l.form_code IS NULL)
 THEN RAISE EXCEPTION 'STOP: catalogue verification failed'; END IF;
END $verify$;
SELECT count(*) AS form_definitions FROM configuration.form_definition;
SELECT count(*) AS field_definitions FROM configuration.form_field;
SELECT 'Metadata only; new forms disabled; production not authorized' AS result;
"""+('COMMIT;\n' if commit else 'ROLLBACK;\n')


def generate(directory):
    c=contract(); directory.mkdir(parents=True,exist_ok=True)
    for name,sql in [('00_DIAGNOSTIC_CATALOGUE.sql',diagnostic(c)),('01_SIMULATION_CATALOGUE_ROLLBACK.sql',change(c)),('02_INSTALLATION_CATALOGUE_RECETTE.sql',change(c,True))]:
        # Standard conforming literals; no values are sourced from user inputs.
        (directory/name).write_text(sql,encoding='utf-8')
    (directory/'03_CONTRAT_CATALOGUE.json').write_text(json.dumps({k:v for k,v in c.items() if k not in {'forms','fields'}},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return c['summary']


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    print(json.dumps(generate(a.output),ensure_ascii=False,indent=2))
