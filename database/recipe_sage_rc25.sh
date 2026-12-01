#!/usr/bin/env bash
# Disposable PostgreSQL instance only. Creates synthetic fixtures and short-lived roles.
set -euo pipefail
cd "$(dirname "$0")/.."
[ "${DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST:-0}" = 1 ] || { echo 'Explicit disposable recipe opt-in required.' >&2; exit 2; }
: "${PGHOST:?Set disposable PGHOST}" "${PGPORT:?Set disposable PGPORT}" "${PGUSER:?Set migration administrator PGUSER}" "${PGPASSWORD:?Set synthetic password}" "${PGDATABASE:?Set disposable PGDATABASE}"
case "$PGDATABASE" in diavifin_test_*) ;; *) echo 'Disposable database required.' >&2; exit 2;; esac
# Require test driver before making any change.
python -c 'import psycopg'
bash database/recipe_normalized.sh
python tests/test_sage_security_rc25.py
