#!/usr/bin/env bash
# Runs manage.py on the server as the univault user, with the settings from /etc/univault/univault.env.
# --migrate-role switches to the univault_migrate database role for migrations (SR-15).
# Usage: sudo univault-manage check --deploy   |   sudo univault-manage --migrate-role migrate
set -euo pipefail

APP_DIR="/srv/univault/app"
VENV_PY="/srv/univault/venv/bin/python"
ENV_FILE="/etc/univault/univault.env"

if [[ $EUID -ne 0 ]]; then
    echo "Please run with sudo: sudo univault-manage <command>" >&2
    exit 1
fi
if [[ $# -eq 0 ]]; then
    sed -n '/^# Usage/,/^# What/p' "$0" | sed 's/^# \{0,1\}//' | head -n -1
    exit 2
fi

# Load the site's environment (KEY='value' lines).
set -a
# shellcheck disable=SC1090
. "${ENV_FILE}"
set +a

if [[ "${1}" == "--migrate-role" ]]; then
    shift
    export DB_USER="univault_migrate"
    read -r -s -p "Password for PostgreSQL role univault_migrate: " DB_PASSWORD
    echo
    export DB_PASSWORD
fi

export HOME="/srv/univault"
export PYTHONDONTWRITEBYTECODE=1
cd "${APP_DIR}"

# Drop root privileges: run as user univault, group univault. The environment
# set above is kept (setpriv does not reset it).
exec setpriv --reuid=univault --regid=univault --init-groups -- \
    "${VENV_PY}" manage.py "$@"
