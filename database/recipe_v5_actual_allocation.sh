#!/usr/bin/env bash
# Called only by the isolated RC301 orchestrator. Never use a cloud DSN.
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "${PGHOST:-}" = 127.0.0.1 && "${PGUSER:-}" = diavifin_test &&
   "${PGDATABASE:-}" = diavifin_test_actual_allocation &&
   "${DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST:-}" = 1 &&
   "${DIAVIFIN_RECIPE_NO_DOTENV:-}" = 1 &&
   "${PGPASSWORD:-}" =~ ^[0-9a-f]{48}$ &&
   "${PGPORT:-}" =~ ^[0-9]{4,5}$ ]] || { echo 'Dedicated local V5 recipe required' >&2; exit 2; }
prefix="postgresql+psycopg://${PGUSER}:${PGPASSWORD}@127.0.0.1:${PGPORT}/"
[[ "${DIAVIFIN_TEST_DATABASE_URL:-}" = "${prefix}diavifin_test_actual_allocation" &&
   "${DIAVIFIN_ALLOCATION_PROJECTION_TEST_URL:-}" = "${prefix}diavifin_test_allocation_projection" &&
   "${DIAVIFIN_ALLOCATION_NORMALIZED_TEST_URL:-}" = "${prefix}diavifin_test_allocation_normalized" ]] || { echo 'Recipe URL mismatch' >&2; exit 2; }
q=(psql -X -q -At -v ON_ERROR_STOP=1)
[[ "$("${q[@]}" -c "SELECT current_database()||'|'||current_user")" = 'diavifin_test_actual_allocation|diavifin_test' ]]
[[ "$("${q[@]}" -c "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")" = 0 ]]
# CREATE fails if a secondary target already exists. Never drop an individual DB.
"${q[@]}" -c 'CREATE DATABASE diavifin_test_allocation_projection'
"${q[@]}" -c 'CREATE DATABASE diavifin_test_allocation_normalized'
"${q[@]}" -d diavifin_test_allocation_projection -f database/migrations/027_allocation_evidence_projection_TEST.sql
(
 export PGDATABASE=diavifin_test_allocation_normalized
 bash database/recipe_normalized.sh
 for migration in 019_ledger_bridge_RC26 020_integrity_RC261 021_business_relations_RC262 022_legacy_normalization_RC311 023_journal_analytic_RC321D 024_budget_grain_RC321E 028_normalized_allocation_candidates_TEST; do
   "${q[@]}" -f "database/migrations/$migration.sql"
 done
)
python tests/test_budget_actual_after_approval_v5.py
# Confirm that both independent physical targets were populated, not skipped.
[[ "$("${q[@]}" -d diavifin_test_allocation_projection -c "SELECT count(*) FROM allocation_projection.snapshot WHERE receipt_count=4 AND active_debit=60 AND active_credit=0")" = 1 ]]
[[ "$("${q[@]}" -d diavifin_test_allocation_normalized -c "SELECT count(*) FROM allocation_candidate.manifest WHERE receipt_count=1 AND line_count=1 AND active_debit=60 AND active_credit=0")" = 1 ]]
[[ "$("${q[@]}" -d diavifin_test_allocation_normalized -c "SELECT count(*) FROM allocation_candidate.receipt WHERE validation_status='draft'")" = 1 ]]
[[ "$("${q[@]}" -d diavifin_test_allocation_normalized -c "SELECT count(*) FROM accounting.journal_entry")" = 0 ]]
echo 'PASS isolated V5 source, documentary target and normalized candidate target'
