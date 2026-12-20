#!/usr/bin/env bash
# Tier 0 / ADR-052: file/attachment backup.
#
# Attachment bytes live on disk (ADR-012), not in the database, and there is
# no object storage layer yet (per the audit's finding #3) -- this backs up
# the attachments volume as a tar archive alongside the DB dump produced by
# db_backup.sh. Run both on the same schedule so a restore has a
# point-in-time-consistent pair; a DB restore that references attachment
# rows newer than the attachments tar (or vice versa) will have dangling
# references/orphan files, which is cosmetic (missing download, not data
# loss) but worth keeping in sync regardless.
#
# Required: ATTACHMENTS_DIR (host path) or ATTACHMENTS_VOLUME (docker volume name, e.g.
# qtesthub-prod_qtesthub_attachments). Encryption and the S3 copy work as in db_backup.sh. BACKUP_DIR
# defaults to ./backups.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=backup_common.sh
. "${SCRIPT_DIR}/backup_common.sh"

BACKUP_DIR="${BACKUP_DIR:-./backups}"
mkdir -p "$BACKUP_DIR"
umask 077

TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/attachments_${TIMESTAMP}.tar.gz"

if [ -n "${ATTACHMENTS_VOLUME:-}" ]; then
    # Named-volume mode (docker-compose.prod.yml): the volume is called
    # <project>_qtesthub_attachments, i.e. qtesthub-prod_qtesthub_attachments.
    echo "Archiving docker volume ${ATTACHMENTS_VOLUME} -> ${OUT_FILE}"
    docker run --rm -v "${ATTACHMENTS_VOLUME}:/data:ro" alpine:3.20 tar -czf - -C /data . > "$OUT_FILE"
else
    : "${ATTACHMENTS_DIR:?Set ATTACHMENTS_DIR (host path) or ATTACHMENTS_VOLUME (docker volume name)}"
    if [ ! -d "$ATTACHMENTS_DIR" ]; then
        echo "ATTACHMENTS_DIR does not exist: $ATTACHMENTS_DIR" >&2
        exit 1
    fi
    echo "Archiving ${ATTACHMENTS_DIR} -> ${OUT_FILE}"
    tar -czf "$OUT_FILE" -C "$ATTACHMENTS_DIR" .
fi
[ -s "$OUT_FILE" ] || { echo "Archive is empty: $OUT_FILE" >&2; rm -f "$OUT_FILE"; exit 1; }
echo "Backup complete: $OUT_FILE ($(du -h "$OUT_FILE" | cut -f1))"
finalize_backup "$OUT_FILE"

RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
find "$BACKUP_DIR" \( -name 'attachments_*.tar.gz' -o -name 'attachments_*.tar.gz.enc' \) -mtime "+${RETENTION_DAYS}" -print -delete
