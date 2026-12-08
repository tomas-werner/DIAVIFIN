#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements-cloud.txt
bash CONFIGURE_LINUX.sh "${1:-local}"
.venv/bin/python -m backend.preflight --require-runtime
