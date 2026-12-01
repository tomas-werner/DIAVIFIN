#!/usr/bin/env bash
# Empty disposable PostgreSQL database only. Not a production migration.
set -euo pipefail
cd "$(dirname "$0")"
case "${PGDATABASE:-}" in diavifin_test_*) ;; *) echo 'A fresh diavifin_test_* database is required.' >&2; exit 2;; esac
count="$(psql -X -v ON_ERROR_STOP=1 -Atc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'")"
[ "$count" = '0' ] || { echo 'Public schema is not empty.' >&2; exit 3; }
count="$(psql -X -v ON_ERROR_STOP=1 -Atc "SELECT count(*) FROM pg_namespace WHERE nspname IN ('core','accounting','pilot_bridge')")"
[ "$count" = '0' ] || { echo 'Use a separate pilot database.' >&2; exit 3; }
psql -X -v ON_ERROR_STOP=1 -f pilot_schema_RC302.sql
psql -X -v ON_ERROR_STOP=1 -Atc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND left(table_name,6)='pilot_'" | grep -x 19
# Then run tests/test_records.py from the project root with a separate explicit
# DIAVIFIN_TEST_DATABASE_URL + DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1.
echo 'Canonical pilot DDL installed; API recipe remains to run.'
