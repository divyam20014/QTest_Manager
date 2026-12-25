#!/usr/bin/env bash
# Stage 2, 5.2 (IN5): the one entry point to schedule.
#
# Runs the database backup and the attachments backup (each encrypts and copies off the host
# when BACKUP_ENCRYPTION_PASSPHRASE / BACKUP_S3_BUCKET are set; see db_backup.sh and
# attachments_backup.sh). One failing does not skip the other. Only when BOTH succeed is the
# time written to $BACKUP_DIR/.last_success, which backup_check.sh reads, so "the job runs"
# and "a good backup exists" cannot be confused. Exits non-zero if either failed.
#
# BACKUP_SKIP_ATTACHMENTS=true: skip the attachments archive (use it when STORAGE_BACKEND=s3:
# the files are already in a bucket, which has its own versioning/replication).
# BACKUP_DB_SCRIPT / BACKUP_FILES_SCRIPT: override the two scripts (used by the tests).
#
# Schedule it with deploy/backup/ (cron or systemd timer); see
# docs/PRODUCTION_DEPLOYMENT_GUIDE.md section 5.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
DB_SCRIPT="${BACKUP_DB_SCRIPT:-${SCRIPT_DIR}/db_backup.sh}"
FILES_SCRIPT="${BACKUP_FILES_SCRIPT:-${SCRIPT_DIR}/attachments_backup.sh}"

mkdir -p "$BACKUP_DIR"
export BACKUP_DIR

failed=0
echo "== database backup =="
"$DB_SCRIPT" || { echo "Database backup FAILED" >&2; failed=1; }

if [ "${BACKUP_SKIP_ATTACHMENTS:-false}" = "true" ]; then
    echo "== attachments backup skipped (BACKUP_SKIP_ATTACHMENTS=true) =="
else
    echo "== attachments backup =="
    "$FILES_SCRIPT" || { echo "Attachments backup FAILED" >&2; failed=1; }
fi

if [ "$failed" -ne 0 ]; then
    echo "Backup run FAILED; $BACKUP_DIR/.last_success was not updated." >&2
    exit 1
fi

echo "$(date -u +%s) $(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$BACKUP_DIR/.last_success"
echo "Backup run complete."
