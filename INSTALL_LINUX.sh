#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements-cloud.txt
DIAVIFIN_DEPLOYMENT_MODE=local .venv/bin/python -m backend.preflight --require-runtime
