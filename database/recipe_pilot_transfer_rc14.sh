#!/usr/bin/env bash
# Disposable dedicated PostgreSQL cluster only. Tests create a runtime role.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${DIAVIFIN_TEST_DATABASE_URL:?Provide a dedicated empty PostgreSQL database URL}"
[ "${DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST:-0}" = 1 ] || { echo 'Explicit synthetic opt-in required.' >&2; exit 2; }
python tests/test_pilot_transfer_rc14.py
