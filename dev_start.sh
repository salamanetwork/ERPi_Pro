#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ./dev_env.sh
dev_load
dev_database
"$DEV_PYTHON" manage.py migrate --check || dev_fail "Inspect pending migrations with migrate --plan."
[[ -f frontend/dist/index.html ]] || dev_fail "Run bash dev_check.sh --frontend from the repository root."
exec "$DEV_PYTHON" manage.py runserver 127.0.0.1:8001
