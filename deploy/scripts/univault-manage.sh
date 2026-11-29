#!/usr/bin/env bash
# =============================================================================
# UniVault - run Django "manage.py" commands safely on the server
#
# Goes on the server as:  /usr/local/sbin/univault-manage   (root:root, mode 755)
# Implements: SR-15 (migrations run as the schema-owner role univault_migrate,
#   the website itself only ever uses univault_app) and keeps secrets out of
#   shell history and process lists.
#
# Usage (always with sudo):
#   sudo univault-manage check --deploy
#   sudo univault-manage collectstatic --noinput
#   sudo univault-manage createsuperuser
#   sudo univault-manage --migrate-role migrate        # asks for the univault_migrate password
#   sudo univault-manage --migrate-role showmigrations
#
# What it does: loads /etc/univault/univault.env (same settings as the running
# site), optionally swaps the database login to univault_migrate, then runs
# manage.py as the unprivileged "univault" user (never as root).
#
# Assumption: the Django settings read the database login from the DB_USER and
# DB_PASSWORD environment variables (as listed in univault.env.example).
# =============================================================================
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
