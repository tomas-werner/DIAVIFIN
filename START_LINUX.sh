#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
export DIAVIFIN_DEPLOYMENT_MODE=local
.venv/bin/python -m backend.preflight --require-runtime
exec .venv/bin/python -m backend.cloud_start
