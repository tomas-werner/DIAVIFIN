#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
exec .venv/bin/python -m backend.configure_env --profile "${1:-local}"
