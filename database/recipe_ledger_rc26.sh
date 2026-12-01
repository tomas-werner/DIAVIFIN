#!/usr/bin/env bash
# Fresh disposable target; synthetic pilot stays in a separate SQLite file.
set -euo pipefail
cd "$(dirname "$0")/.."
[ "${DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST:-0}" = 1 ] || { echo 'Explicit disposable recipe opt-in required.' >&2; exit 2; }
bash database/recipe_sage_rc25.sh
psql -X -v ON_ERROR_STOP=1 -f database/migrations/019_ledger_bridge_RC26.sql
psql -X -v ON_ERROR_STOP=1 -f database/migrations/020_integrity_RC261.sql
python tests/test_ledger_bridge_rc26.py --postgres
psql -X -v ON_ERROR_STOP=1 -f database/RC261_integrity_test.sql
python tests/test_integrity_concurrency_rc261.py
psql -X -v ON_ERROR_STOP=1 -f database/migrations/021_business_relations_RC262.sql
python tests/test_business_relations_postgres_rc262.py
