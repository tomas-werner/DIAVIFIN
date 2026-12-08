#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
.venv/bin/python -m backend.preflight --require-runtime
exec .venv/bin/python -m backend.cloud_start
