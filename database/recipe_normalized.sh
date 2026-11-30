#!/usr/bin/env bash
# Disposable test DB only. Never points to a production database by default.
set -euo pipefail
cd "$(dirname "$0")"
case "${PGDATABASE:-}" in diavifin_test_*) ;; *) echo 'A fresh diavifin_test_* database is required.' >&2; exit 2;; esac
# The foundation must be installed into a clean database; do not overwrite anything.
count="$(psql -X -v ON_ERROR_STOP=1 -Atc "SELECT count(*) FROM pg_namespace WHERE nspname IN ('core','accounting','operations','configuration','workflow','reporting')")"
[ "$count" = '0' ] || { echo 'Database already contains DIAVIFIN schemas.' >&2; exit 3; }
psql -X -v ON_ERROR_STOP=1 -f DIAVIFIN_database.sql
psql -X -v ON_ERROR_STOP=1 -f DIAVIFIN_test.sql
psql -X -v ON_ERROR_STOP=1 -f migrations/0002_collaboration_DRAFT.sql
psql -X -v ON_ERROR_STOP=1 -f migrations/0002_collaboration_test.sql
psql -X -v ON_ERROR_STOP=1 -f migrations/009_reporting_dashboard.sql
psql -X -v ON_ERROR_STOP=1 -f migrations/010_group_review.sql
echo 'SQL foundation and proposed normalized migrations executed in disposable test DB.'
