#!/usr/bin/env bash
# Fresh disposable PostgreSQL only; test creates two synthetic company logins.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${DIAVIFIN_TEST_DATABASE_URL:?Explicit disposable PostgreSQL connection required}"
[ "${DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST:-0}" = 1 ] || { echo 'Explicit synthetic test opt-in required.' >&2; exit 2; }
# Ensure psql and SQLAlchemy target exactly the same server/database/user.
python - <<'PY'
import os
from sqlalchemy.engine import make_url
u=make_url(os.environ['DIAVIFIN_TEST_DATABASE_URL'])
assert u.drivername=='postgresql+psycopg' and (u.database or '').startswith('diavifin_test_')
assert u.database==os.environ['PGDATABASE'] and u.host==os.environ['PGHOST'] and str(u.port or 5432)==os.environ.get('PGPORT','5432') and u.username==os.environ['PGUSER'] and u.password==os.environ['PGPASSWORD']
PY
bash database/recipe_normalized.sh
python tests/test_commercial_projection_rc21.py
