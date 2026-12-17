#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ./dev_env.sh
mode=${1:---all}
case "$mode" in
    --all|--backend|--frontend) ;;
    *) dev_fail "Usage: bash dev_check.sh [--all|--backend|--frontend]" ;;
esac
python3 scripts/sync_version.py --check
if [[ $mode != --frontend ]]; then
    (
        dev_load
        "$DEV_PYTHON" manage.py check
        "$DEV_PYTHON" manage.py audit_modules
        dev_database
        "$DEV_PYTHON" manage.py makemigrations --check --dry-run
        "$DEV_PYTHON" manage.py migrate --check || dev_fail "Check migrate --plan and database access."
    )
fi
if [[ $mode != --backend ]]; then
    cd erp-backbone/frontend
    npm run build
fi
echo "[ERPi] Checks passed ($mode)."
