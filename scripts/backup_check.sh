#!/usr/bin/env bash
# Stage 2, 5.2 (IN5): says whether a good backup is recent enough.
#
# Usage: backup_check.sh [MAX_AGE_HOURS]      (default 30: a nightly job plus slack)
# Reads $BACKUP_DIR/.last_success, written by backup_all.sh only after a fully successful run.
# Exit 0 = fresh; 1 = STALE (a run failed or did not happen); 2 = no successful backup ever.
# Run it from cron or a monitoring agent a few hours after the backup is due.

set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-./backups}"
MAX_HOURS="${1:-30}"
STAMP="$BACKUP_DIR/.last_success"

if [ ! -s "$STAMP" ]; then
    echo "No successful backup has ever been recorded in $BACKUP_DIR (never)." >&2
    exit 2
fi

last="$(cut -d' ' -f1 "$STAMP")"
age_hours=$(( ( $(date -u +%s) - last ) / 3600 ))
if [ "$age_hours" -gt "$MAX_HOURS" ]; then
    echo "STALE: the last successful backup was ${age_hours} hours ago (limit ${MAX_HOURS})." >&2
    exit 1
fi
echo "OK: last successful backup ${age_hours} hours ago (limit ${MAX_HOURS})."
