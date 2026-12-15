"""Compact read-only catalogue proof for an isolated PostgreSQL recipe.

The expected signatures are derived from the current source contract. An
operator's JSON observation is not an authenticated database attestation.
"""
import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from tools import v5_form_contract


def record(*values):
    parts = [str(x).lower() if isinstance(x, bool) else str(x) for x in values]
    if any(x is None for x in values) or any('\x1f' in x or '\n' in x for x in parts):
        raise ValueError('Non-canonical catalogue value')
    return '\x1f'.join(parts)


def expected(contract):
    groups = defaultdict(list)
    keys = set()
    for form in contract['forms']:
        table, family = form['sql_form'], form['family']
        schema, name = table.split('.')
        groups['forms'].append(record(table, schema, name, family, True))
        if form['seed_missing']:
            groups['disabled_forms'].append(table)
        for field in form['fields']:
            key = (table, field['sql_field'])
            if key in keys:
                raise ValueError('Duplicate physical field identity')
            keys.add(key)
            line = record(*key, field['sql_type'], field['sql_not_null'],
                          field['expected_input_type'], field['expected_required'],
                          field['expected_readonly'], field['expected_order'],
                          field['expected_display_mode'])
            groups['fields'].append(line)
            groups[family].append(line)
            if field['seed_missing']:
                groups['historical_readonly_fields'].append(record(*key, True))
    if (len(groups['forms']), len(keys), len(groups), len(groups['disabled_forms']),
            len(groups['historical_readonly_fields'])) != (115, 1645, 24, 8, 52):
        raise ValueError('Unexpected catalogue coverage')
    return {scope: {'records': len(lines), 'signature': hashlib.sha256(
        '\n'.join(sorted(lines)).encode('utf-8')).hexdigest()}
        for scope, lines in sorted(groups.items())}


def sql(contract):
    expected(contract)
    pairs = [(f['sql_form'], x['sql_field']) for f in contract['forms']
             for x in f['fields'] if x['seed_missing']]
    def literal(value):
        return "'" + value.replace("'", "''") + "'"
    values = ',\n'.join('(' + literal(a) + ',' + literal(b) + ')' for a, b in pairs)
    return """WITH locked_fields(form_code,field_name) AS (VALUES
""" + values + """
), forms AS (
 SELECT d.code,d.family_code::text AS family,d.target_schema,d.target_table,d.enabled,
        (l.form_code IS NOT NULL) AS has_family
 FROM configuration.form_definition d LEFT JOIN configuration.form_family_link l
 ON l.form_code=d.code AND l.family_code=d.family_code
), field_records AS (
 SELECT f.family,concat_ws(chr(31),f.code,ff.field_name,
        coalesce(format_type(a.atttypid,a.atttypmod),'MISSING'),
        coalesce(a.attnotnull::text,'MISSING'),ff.input_type,ff.required::text,
        ff.read_only::text,ff.sort_order::text,ff.display_mode) AS record
 FROM configuration.form_field ff LEFT JOIN forms f ON ff.form_code=f.code
 LEFT JOIN pg_namespace n ON n.nspname=f.target_schema
 LEFT JOIN pg_class c ON c.relnamespace=n.oid AND c.relname=f.target_table AND c.relkind IN ('r','p')
 LEFT JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname=ff.field_name AND a.attnum>0 AND NOT a.attisdropped
), records AS (
 SELECT 'forms' AS scope,concat_ws(chr(31),code,target_schema,target_table,family,has_family::text) AS record FROM forms
 UNION ALL SELECT 'fields',record FROM field_records
 UNION ALL SELECT family,record FROM field_records
 UNION ALL SELECT 'disabled_forms',code FROM forms WHERE NOT enabled
 UNION ALL SELECT 'historical_readonly_fields',concat_ws(chr(31),l.form_code,l.field_name,coalesce(f.read_only::text,'MISSING'))
 FROM locked_fields l LEFT JOIN configuration.form_field f USING(form_code,field_name)
)
SELECT scope,count(*) AS records,encode(sha256(convert_to(string_agg(record,chr(10) ORDER BY record COLLATE "C"),'UTF8')),'hex') AS signature
FROM records WHERE left(current_database(),14)='diavifin_test_'
GROUP BY scope ORDER BY scope;
"""


def verify(contract, rows):
    reference = expected(contract)
    if not isinstance(rows, list) or len(rows) != len(reference):
        raise ValueError('Incomplete catalogue observation')
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'scope', 'records', 'signature'}:
            raise ValueError('Invalid observation columns')
        scope = row['scope']
        if not isinstance(scope, str) or scope in seen or scope not in reference:
            raise ValueError('Invalid or duplicate observation scope')
        seen.add(scope)
        target = reference[scope]
        count = row['records']
        if type(count) not in (int, str) or str(count) != str(target['records']) or row['signature'] != target['signature']:
            raise ValueError('Catalogue mismatch: ' + scope)
    return {'scopes_matched': len(seen), 'forms': 115, 'fields': 1645,
            'locked_forms': 8, 'historical_readonly_fields': 52,
            'source': 'operator_supplied_observation', 'runtime_verified': False,
            'production_authorized': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--sql', type=Path, help='Create a new SQL file')
    mode.add_argument('--observations', type=Path, help='JSON array of complete SELECT results')
    args = parser.parse_args()
    contract = v5_form_contract.build()
    if args.sql:
        with args.sql.open('x', encoding='utf-8') as out:
            out.write(sql(contract))
    else:
        if args.observations.stat().st_size > 100_000:
            raise ValueError('Observation too large')
        print(json.dumps(verify(contract, json.loads(args.observations.read_text(encoding='utf-8'))), indent=2))


if __name__ == '__main__':
    main()
