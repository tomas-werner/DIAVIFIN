#!/usr/bin/env bash
# GitHub-hosted CI service only. No external DSN or production database.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" = true && "${PG_SERVICE_ID:-}" =~ ^[0-9a-f]{64}$ && "${GITHUB_SHA:-}" =~ ^[0-9a-f]{40}$ ]]
cd "$(dirname "$0")/.."
[[ "$(git rev-parse HEAD)" = "$GITHUB_SHA" ]]
[[ "$(docker inspect --format '{{.Config.Image}}' "$PG_SERVICE_ID")" = postgres:16 ]]
root=/tmp/diavifin-v51-cumulative
python tools/sql_cumulative_v51.py --sha "$GITHUB_SHA" --output-dir "$root"
q=(docker exec -i "$PG_SERVICE_ID" psql -X -q -v ON_ERROR_STOP=1 -U diavifin_test -d diavifin_test_normalized_cloud4)
[[ "$("${q[@]}" -Atc "SELECT current_database()||'|'||current_user")" = 'diavifin_test_normalized_cloud4|diavifin_test' ]]
[[ "$("${q[@]}" -Atc "SELECT current_setting('server_version_num')::int BETWEEN 160000 AND 169999")" = t ]]
empty="SELECT to_regnamespace('core') IS NULL AND NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','f','S'))"
[[ "$("${q[@]}" -Atc "$empty")" = t ]]
if "${q[@]}" < "$root/installation-v51-synthetic.sql" > "$root/no-opt-in.log" 2>&1; then
  echo 'Missing opt-in was accepted' >&2; exit 1
fi
grep -F 'V5.1 isolated recipe requires explicit session opt-in' "$root/no-opt-in.log"
[[ "$("${q[@]}" -Atc "$empty")" = t ]]
opt=(docker exec -i -e 'PGOPTIONS=-c diavifin.v51_isolated_recipe=1' "$PG_SERVICE_ID" psql -X -q -v ON_ERROR_STOP=1 -U diavifin_test -d diavifin_test_normalized_cloud4)
"${opt[@]}" < "$root/installation-v51-synthetic.sql" > "$root/install.log" 2>&1 || { tail -n 25 "$root/install.log"; exit 1; }
"${q[@]}" --csv < docs/v5_rc06_1/00_DIAGNOSTIC_STRUCTURE.sql > "$root/structure.csv"
[[ "$("${q[@]}" -Atc "SELECT count(*) FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname NOT IN ('public','information_schema')")" = 20 ]]
"${q[@]}" --csv < docs/v5_rc06_1/01_DIAGNOSTIC_DROITS_RLS.sql > "$root/permissions-inventory.csv"
[[ "$("${q[@]}" -Atc "SELECT p.prosecdef AND p.proconfig @> ARRAY['search_path=pg_catalog'] AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a WHERE a.grantee=0 AND a.privilege_type='EXECUTE') FROM pg_proc p WHERE p.oid='operations.rc262_check()'::regprocedure")" = t ]]
if "${opt[@]}" < "$root/installation-v51-synthetic.sql" > "$root/reinstall.log" 2>&1; then
  echo 'Existing objects were accepted' >&2; exit 1
fi
grep -F 'Existing objects: installation refused' "$root/reinstall.log"
"${q[@]}" --csv < docs/v5_rc06_1/00_DIAGNOSTIC_STRUCTURE.sql > "$root/structure-after-refusal.csv"
cmp "$root/structure.csv" "$root/structure-after-refusal.csv"
# Complete the catalogue after the cumulative physical installation, only in this CI container.
counts_sql="SELECT (SELECT count(*) FROM configuration.form_definition)||'|'||(SELECT count(*) FROM configuration.form_field)||'|'||(SELECT count(*) FROM configuration.form_definition WHERE enabled)"
fingerprint_sql="SELECT md5((SELECT jsonb_agg(to_jsonb(d) ORDER BY code) FROM configuration.form_definition d)::text || (SELECT jsonb_agg(to_jsonb(f) ORDER BY form_code,field_name) FROM configuration.form_field f)::text || (SELECT jsonb_agg(to_jsonb(l) ORDER BY form_code,family_code) FROM configuration.form_family_link l)::text)"
[[ "$("${q[@]}" -Atc "$counts_sql")" = '107|1593|107' ]]
before_catalogue="$("${q[@]}" -Atc "$fingerprint_sql")"
[[ "$before_catalogue" =~ ^[0-9a-f]{32}$ ]]
"${q[@]}" < integrations/neutral/rc22_catalogue/01_SIMULATION_CATALOGUE_ROLLBACK.sql > "$root/catalogue-rollback.log" 2>&1 || { tail -n 25 "$root/catalogue-rollback.log"; exit 1; }
[[ "$("${q[@]}" -Atc "$fingerprint_sql")" = "$before_catalogue" ]]
cp integrations/neutral/rc22_catalogue/02_INSTALLATION_CATALOGUE_RECETTE.sql "$root/02-catalogue-v51-synthetic.sql"
"${q[@]}" < "$root/02-catalogue-v51-synthetic.sql" > "$root/catalogue-install.log" 2>&1 || { tail -n 25 "$root/catalogue-install.log"; exit 1; }
[[ "$("${q[@]}" -Atc "$counts_sql")" = '115|1645|107' ]]
after_catalogue="$("${q[@]}" -Atc "$fingerprint_sql")"
[[ "$after_catalogue" =~ ^[0-9a-f]{32}$ && "$after_catalogue" != "$before_catalogue" ]]
"${q[@]}" < "$root/02-catalogue-v51-synthetic.sql" > "$root/catalogue-replay.log" 2>&1 || { tail -n 25 "$root/catalogue-replay.log"; exit 1; }
[[ "$("${q[@]}" -Atc "$fingerprint_sql")" = "$after_catalogue" ]]
"${q[@]}" --csv < integrations/neutral/v5_rc022_forms/00_DIAGNOSTIC_FORMULAIRES.sql > "$root/form-catalogue.csv"
"${q[@]}" --csv > "$root/locked-form-permissions.csv" <<'SQL'
WITH targets AS (
 SELECT d.code,c.oid,c.relowner,c.relacl
 FROM configuration.form_definition d JOIN pg_namespace n ON n.nspname=d.target_schema
 JOIN pg_class c ON c.relnamespace=n.oid AND c.relname=d.target_table
 WHERE NOT d.enabled
), roles AS (
 SELECT oid FROM pg_roles WHERE (rolname LIKE 'diavifin%' OR rolname LIKE 'rc072_%') AND rolname<>current_user
), direct_rights AS (
 SELECT r.oid,t.oid AS target_oid FROM roles r CROSS JOIN targets t
 WHERE has_table_privilege(r.oid,t.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
 OR has_any_column_privilege(r.oid,t.oid,'SELECT,INSERT,UPDATE,REFERENCES')
), public_rights AS (
 SELECT t.oid FROM targets t CROSS JOIN LATERAL aclexplode(coalesce(t.relacl,acldefault('r',t.relowner))) a WHERE a.grantee=0
 UNION
 SELECT t.oid FROM targets t JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum>0 AND NOT a.attisdropped
 CROSS JOIN LATERAL aclexplode(a.attacl) acl WHERE acl.grantee=0
)
SELECT (SELECT count(*) FROM targets) AS locked_forms,
 (SELECT count(*) FROM configuration.form_field f JOIN targets t ON t.code=f.form_code) AS locked_fields,
 (SELECT count(*) FROM configuration.form_field f JOIN targets t ON t.code=f.form_code WHERE NOT f.read_only) AS writable_fields,
 (SELECT count(*) FROM targets WHERE relowner=(SELECT oid FROM pg_roles WHERE rolname=current_user)) AS owner_locked_tables,
 (SELECT count(*) FROM roles) AS checked_roles,
 (SELECT count(*) FROM roles CROSS JOIN targets) AS combinations,
 (SELECT count(*) FROM direct_rights) AS direct_grants,
 (SELECT count(*) FROM public_rights) AS public_grants,
 (SELECT string_agg(code,',' ORDER BY code) FROM targets) AS locked_codes;
SQL
python - <<'PY'
import csv, hashlib, json, os
from pathlib import Path
root = Path('/tmp/diavifin-v51-cumulative')
manifest = json.loads((root/'manifest.json').read_text(encoding='utf-8'))
payload = (root/'installation-v51-synthetic.sql').read_bytes()
assert manifest['commit'] == os.environ['GITHUB_SHA']
assert manifest['sql_sha256'] == hashlib.sha256(payload).hexdigest()
assert manifest['sql_bytes'] == len(payload) and manifest['source_count'] == 33
assert manifest['production_authorized'] is False
with (root/'structure.csv').open(newline='', encoding='utf-8') as f:
    reader = csv.DictReader(f)
    assert reader.fieldnames == ['severity','check_name','object_name','expected','actual']
    rows = list(reader)
assert rows and all(row['severity'] == 'INFO' for row in rows), 'Structural differences'
def one(check, name):
    found = [row for row in rows if (row['check_name'],row['object_name']) == (check,name)]
    assert len(found) == 1, (check,name)
    return found[0]
counts = {'tables':162,'columns':2507,'foreign_keys':778,'unique_key_shapes':365,'views':28}
for name, value in counts.items():
    row = one('count',name)
    assert row['expected'] == row['actual'] == str(value), name
for name in ('blocking_differences','review_differences'):
    assert one('summary',name)['actual'] == '0', name
assert one('summary','production_authorized')['actual'] == 'false'
assert one('environment','database')['actual'] == 'diavifin_test_normalized_cloud4'
assert one('environment','server_version')['actual'].startswith('16.')
with (root/'permissions-inventory.csv').open(newline='', encoding='utf-8') as f:
    permissions = list(csv.DictReader(f))
assert len(permissions) == len({row['table_name'] for row in permissions}) == counts['tables']
assert all(row['table_present'] == 't' for row in permissions)
with (root/'form-catalogue.csv').open(newline='', encoding='utf-8') as f:
    reader = csv.DictReader(f)
    assert reader.fieldnames == ['form_code','field_key','sql_form','sql_field','definition_state','field_state','column_state','primary_link_state','extra_fields','extra_forms']
    catalogue = list(reader)
assert len(catalogue) == len({(row['form_code'],row['field_key']) for row in catalogue}) == 1645
assert len({row['form_code'] for row in catalogue}) == 115
assert len({(row['sql_form'],row['sql_field']) for row in catalogue}) == 1645
assert all(all(row[k] == 'ok' for k in ('definition_state','field_state','column_state','primary_link_state')) and row['extra_fields'] == row['extra_forms'] == '0' for row in catalogue)
with (root/'locked-form-permissions.csv').open(newline='', encoding='utf-8') as f:
    locked = list(csv.DictReader(f))
assert len(locked) == 1
locks = locked[0]
print('Locked-form permission evidence:', json.dumps(locks,sort_keys=True),flush=True)
expected_locked = {'core.collaborator_directory','core.company_group','core.sector_directory',
                   'reporting.dashboard_template','reporting.group_elimination','reporting.group_package',
                   'workflow.mission','workflow.work_log'}
assert set(locks['locked_codes'].split(',')) == expected_locked
assert all(locks[k] == v for k,v in {'locked_forms':'8','locked_fields':'49','writable_fields':'0',
                                      'direct_grants':'0','public_grants':'0','owner_locked_tables':'8'}.items()), locks
assert int(locks['checked_roles']) >= 20
assert int(locks['combinations']) == 8*int(locks['checked_roles'])
proof = {'commit':manifest['commit'], 'sql_sha256':manifest['sql_sha256'],
         'scope':'isolated_postgresql16_cumulative_recipe','counts':{**counts,'schemas':20},
         'missing_opt_in_refused':True,'nonempty_reinstall_refused':True,
         'structure_unchanged_after_refusal':True,
         'rc262_trigger_security_verified':True,'permissions_inventory_only':True,
         'catalogue_forms':115,'catalogue_fields':1645,'catalogue_enabled_forms':107,
         'catalogue_rollback_verified':True,'catalogue_replay_idempotent':True,
         'catalogue_diagnostic_verified':True,
         'locked_form_direct_acl_verified':True,'locked_forms':8,'locked_readonly_fields':49,
         'checked_technical_roles':int(locks['checked_roles']),
         'excluded_ci_owner': 'diavifin_test','owner_locked_tables':int(locks['owner_locked_tables']),
         'locked_form_role_combinations':int(locks['combinations']),
         'metadata_sql_sha256':hashlib.sha256((root/'02-catalogue-v51-synthetic.sql').read_bytes()).hexdigest(),
         'physical_postgresql_verified':True,'production_authorized':False}
with (root/'physical-proof.json').open('x',encoding='utf-8') as f:
    f.write(json.dumps(proof,indent=2)+'\n')
print(json.dumps(proof,indent=2))
PY
