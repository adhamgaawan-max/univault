#!/usr/bin/env bash
# =============================================================================
# UniVault - daily backup of uploaded files (materials and submissions)
#
# Goes on the server as:  /usr/local/sbin/univault-media-backup.sh  (root:root, 755)
# Run by:                 univault-media-backup.service (as the "univault" user, which owns
#                         the uploads), triggered daily by univault-media-backup.timer.
# Implements: SR-23 (the database backup alone does not include uploaded coursework).
#
# Output:  /var/backups/univault-media/media-YYYYmmdd-HHMMSS.tar.gz  (mode 600) + .sha256
# Retention: 14 days. The weekly copy off the server (see DEPLOY.md) must include this folder too.
#
# The backup directory must exist and belong to univault:
#   sudo install -d -o univault -g univault -m 700 /var/backups/univault-media
# =============================================================================
set -Eeuo pipefail
umask 077

SRC_DIR="${SRC_DIR:-/srv/univault/protected_media}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/univault-media}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"

log() { echo "$(date '+%Y-%m-%d %H:%M:%S %Z') [univault-media-backup] $*"; }
trap 'log "ERROR: media backup FAILED at line $LINENO"; exit 1' ERR

STAMP="$(date '+%Y%m%d-%H%M%S')"
OUT_FILE="${BACKUP_DIR}/media-${STAMP}.tar.gz"

log "Archiving ${SRC_DIR} to ${OUT_FILE}"
tar --create --gzip --file="${OUT_FILE}.partial" --directory="$(dirname "${SRC_DIR}")" "$(basename "${SRC_DIR}")"
tar --list --gzip --file="${OUT_FILE}.partial" > /dev/null    # sanity check: the archive can be read
mv "${OUT_FILE}.partial" "${OUT_FILE}"
( cd "${BACKUP_DIR}" && sha256sum "$(basename "${OUT_FILE}")" > "$(basename "${OUT_FILE}").sha256" )
log "Backup OK: ${OUT_FILE} ($(du -h "${OUT_FILE}" | cut -f1))"

DELETED="$(find "${BACKUP_DIR}" -maxdepth 1 -type f \( -name 'media-*.tar.gz' -o -name 'media-*.tar.gz.sha256' \) \
            -mtime +"$((RETENTION_DAYS - 1))" -print -delete | wc -l)"
log "Retention: removed ${DELETED} file(s) older than ${RETENTION_DAYS} days"
