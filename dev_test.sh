#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
source ./dev_env.sh
dev_load
dev_database
for label in "$@"; do
    [[ $label =~ ^[a-zA-Z_][a-zA-Z0-9_.]*$ ]] || dev_fail "Use Django test labels only."
done
if (( $# == 0 )); then
    # Apps under modules/ are imported as top-level Python packages.
    set -- backbone
    for app in modules/*/; do
        if [[ -f ${app}__init__.py ]]; then
            set -- "$@" "$(basename "$app")"
        fi
    done
fi
echo "[ERPi] Django test database: test_erp_backbone | labels: $*"
exec "$DEV_PYTHON" manage.py test "$@" --verbosity=1
