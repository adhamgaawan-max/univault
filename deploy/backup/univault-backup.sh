#!/usr/bin/env bash
# =============================================================================
# UniVault - daily PostgreSQL backup (pg_dump, custom format)
#
# Goes on the server as:  /usr/local/sbin/univault-backup.sh  (root:root, 755)
# Run by:                 univault-backup.service (as the "postgres" user),
#                         triggered daily by univault-backup.timer.
#                         Manual run:  sudo systemctl start univault-backup.service
# Implements: SR-23 (daily backups, 14-day retention, private permissions, logged).
#
# Output:  /var/backups/univault/univault-YYYYmmdd-HHMMSS.dump  (mode 600)
#          + .sha256 checksum file (mode 600)
# Log:     /var/log/univault-backup/backup.log  and the systemd journal
#          (journalctl -u univault-backup.service)
#
# The backup directory must exist and belong to postgres:
#   sudo install -d -o postgres -g postgres -m 700 /var/backups/univault
#
# Remember: some fields are encrypted with FIELD_ENCRYPTION_KEY. That key is
# NOT in the dump - keep it safely elsewhere or a restore is useless.
# =============================================================================
set -Eeuo pipefail
umask 077          # every file this script creates is private (600)

DB_NAME="${DB_NAME:-univault}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/univault}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
LOG_DIR="${LOGS_DIRECTORY:-/var/log/univault-backup}"   # LOGS_DIRECTORY is set by systemd
LOG_FILE="${LOG_DIR}/backup.log"
TMP_FILE=""

log() {
    local msg
    msg="$(date '+%Y-%m-%d %H:%M:%S %Z') [univault-backup] $*"
    echo "${msg}"                                   # -> systemd journal
    echo "${msg}" >> "${LOG_FILE}" 2>/dev/null || true
}

on_error() {
    log "ERROR: backup FAILED at line $1"
    [[ -n "${TMP_FILE}" ]] && rm -f "${TMP_FILE}"
    exit 1
}
trap 'on_error $LINENO' ERR

if [[ "$(id -un)" != "postgres" ]]; then
    echo "Run this via 'sudo systemctl start univault-backup.service' (it must run as postgres)." >&2
    exit 1
fi

mkdir -p "${LOG_DIR}" 2>/dev/null || true

if [[ ! -d "${BACKUP_DIR}" || ! -w "${BACKUP_DIR}" ]]; then
    log "ERROR: ${BACKUP_DIR} does not exist or is not writable by $(id -un)"
    exit 1
fi

STAMP="$(date '+%Y%m%d-%H%M%S')"
OUT_FILE="${BACKUP_DIR}/univault-${STAMP}.dump"
TMP_FILE="${OUT_FILE}.partial"

log "Starting backup of database '${DB_NAME}' to ${OUT_FILE}"

# Custom format (-Fc): compressed, and lets pg_restore restore selectively.
pg_dump --format=custom --no-password --dbname="${DB_NAME}" --file="${TMP_FILE}"

# Sanity check: pg_restore must be able to read the archive's table of contents.
pg_restore --list "${TMP_FILE}" > /dev/null

mv "${TMP_FILE}" "${OUT_FILE}"
TMP_FILE=""
chmod 600 "${OUT_FILE}"
( cd "${BACKUP_DIR}" && sha256sum "$(basename "${OUT_FILE}")" > "$(basename "${OUT_FILE}").sha256" )
chmod 600 "${OUT_FILE}.sha256"

SIZE="$(du -h "${OUT_FILE}" | cut -f1)"
log "Backup OK: ${OUT_FILE} (${SIZE})"

# Retention: delete backups older than RETENTION_DAYS days (only after a NEW
# backup has succeeded, so we never delete the last good copy by accident).
DELETED="$(find "${BACKUP_DIR}" -maxdepth 1 -type f \
            \( -name 'univault-*.dump' -o -name 'univault-*.dump.sha256' \) \
            -mtime +"$((RETENTION_DAYS - 1))" -print -delete | wc -l)"
log "Retention: removed ${DELETED} file(s) older than ${RETENTION_DAYS} days"

COUNT="$(find "${BACKUP_DIR}" -maxdepth 1 -type f -name 'univault-*.dump' | wc -l)"
log "Backups now kept: ${COUNT}"
