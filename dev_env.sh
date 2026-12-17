#!/usr/bin/env bash
# Shared bootstrap. Run through bash, never change the caller's shell.
set -euo pipefail

dev_fail() {
    echo "[ERPi] $*" >&2
    exit 1
}

dev_load() {
    local root key
    root=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
    cd "$root/erp-backbone"
    DEV_PYTHON="$root/.venv/bin/python"
    [[ -x $DEV_PYTHON ]] || dev_fail "Missing .venv/bin/python in the repository root."
    [[ -r .env ]] || dev_fail "Missing erp-backbone/.env. Restore the local development file."
    git check-ignore -q -- .env || dev_fail "erp-backbone/.env must be untracked and ignored."

    # This repository uses a trusted, Bash-compatible local environment file.
    set +x
    set -a
    source ./.env
    set +a
    for key in ERP_SECRET_KEY ERP_CUSTOMER_JWT_KEY ERP_MFA_KEY ERP_CONNECTOR_KEY ERP_DB_PASSWORD; do
        [[ -n ${!key:-} ]] || dev_fail "Missing $key. Check erp-backbone/.env."
    done
    [[ ${ERP_APP_MODE-development} == development ]] || dev_fail "Development mode required."
    [[ ${ERP_DB_HOST-127.0.0.1} == 127.0.0.1 && ${ERP_DB_PORT-5432} == 5432 &&
       ${ERP_DB_NAME-erp_backbone} == erp_backbone ]] ||
        dev_fail "Expected local erp_backbone at 127.0.0.1:5432. Check the selected environment."
    export DJANGO_SETTINGS_MODULE=backbone.settings
    export PGCONNECT_TIMEOUT=5
    echo "[ERPi] Development | $(git rev-parse --short HEAD) | 127.0.0.1:5432/erp_backbone"
}

dev_database() {
    command -v pg_isready >/dev/null || dev_fail "Install the PostgreSQL client tools."
    if ! pg_isready -h 127.0.0.1 -p 5432 -d erp_backbone -U "${ERP_DB_USER-erp_backbone}" -t 5; then
        dev_fail "Check pg_lsclusters. If the system cluster is down: sudo service postgresql start"
    fi
    "$DEV_PYTHON" manage.py shell -c '
from django.db import connection
with connection.cursor() as cursor:
    cursor.execute("SELECT current_database(), inet_server_port(), current_setting(%s)", ["server_version"])
    name, port, version = cursor.fetchone()
    if (name, port) != ("erp_backbone", 5432):
        raise SystemExit("Unexpected database connection")
    print(f"[ERPi] PostgreSQL {version} | {name} | port {port}")
'
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    dev_load
    dev_database
fi
