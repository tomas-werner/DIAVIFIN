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
proof = {'commit':manifest['commit'], 'sql_sha256':manifest['sql_sha256'],
         'scope':'isolated_postgresql16_cumulative_recipe','counts':{**counts,'schemas':20},
         'missing_opt_in_refused':True,'nonempty_reinstall_refused':True,
         'structure_unchanged_after_refusal':True,
         'rc262_trigger_security_verified':True,'permissions_inventory_only':True,
         'physical_postgresql_verified':True,'production_authorized':False}
with (root/'physical-proof.json').open('x',encoding='utf-8') as f:
    f.write(json.dumps(proof,indent=2)+'\n')
print(json.dumps(proof,indent=2))
PY
