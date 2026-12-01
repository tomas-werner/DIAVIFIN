#!/usr/bin/env bash
# Disposable test DB only. Never points to a production database by default.
set -euo pipefail
cd "$(dirname "$0")"
case "${PGDATABASE:-}" in diavifin_test_*) ;; *) echo 'A fresh diavifin_test_* database is required.' >&2; exit 2;; esac
actual="$(psql -X -v ON_ERROR_STOP=1 -Atc "SELECT current_database()")"
[ "$actual" = "$PGDATABASE" ] || { echo "Database identity mismatch." >&2; exit 2; }
version="$(psql -X -v ON_ERROR_STOP=1 -Atc "SHOW server_version_num")"
[ "$version" -ge 150000 ] || { echo "RC25 requires PostgreSQL 15+." >&2; exit 2; }
# The foundation must be installed into a clean database; do not overwrite anything.
count="$(psql -X -v ON_ERROR_STOP=1 -Atc "SELECT count(*) FROM pg_namespace WHERE nspname IN ('core','reference','documents','imports','accounting','operations','treasury','tax','legal','strategy','risk','planning','valuation','sector','reporting','workflow','configuration','audit','pilot_bridge')")"
[ "$count" = '0' ] || { echo 'Database already contains DIAVIFIN schemas.' >&2; exit 3; }
pilot="$(psql -X -v ON_ERROR_STOP=1 -Atc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND left(table_name,6)='pilot_'")"
[ "$pilot" = '0' ] || { echo 'Pilot and normalized target must be separate.' >&2; exit 3; }
psql -X -v ON_ERROR_STOP=1 -f DIAVIFIN_database.sql
psql -X -v ON_ERROR_STOP=1 -f DIAVIFIN_test.sql
psql -X -v ON_ERROR_STOP=1 -f migrations/0002_collaboration_DRAFT.sql
psql -X -v ON_ERROR_STOP=1 -f migrations/0002_collaboration_test.sql
psql -X -v ON_ERROR_STOP=1 -f migrations/009_reporting_dashboard.sql
psql -X -v ON_ERROR_STOP=1 -f migrations/010_group_review.sql
psql -X -v ON_ERROR_STOP=1 -f migrations/016_normalized_integrity_RC12.sql
psql -X -v ON_ERROR_STOP=1 -f RC12_integrity_test.sql
psql -X -v ON_ERROR_STOP=1 -f migrations/017_accounting_relations_RC24.sql
psql -X -v ON_ERROR_STOP=1 -f RC24_accounting_relations_test.sql
psql -X -v ON_ERROR_STOP=1 -f migrations/018_sage_security_RC25.sql
psql -X -v ON_ERROR_STOP=1 -f DIAVIFIN_test.sql
echo 'SQL foundation and proposed normalized migrations executed in disposable test DB.'
