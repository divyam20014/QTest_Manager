#!/usr/bin/env bash
# Tier 0 / ADR-052: database backup.
#
# Dumps the QTestHub database with pg_dump in the custom ("-Fc") format,
# which is compressed and supports selective/parallel restore via
# pg_restore. Parameterized entirely by env vars -- no credentials are
# embedded in this script.
#
# Required env vars (typically sourced from the deployment's .env, NOT
# committed): POSTGRES_HOST, POSTGRES_PORT, POSTGRES_DB, POSTGRES_USER,
# PGPASSWORD. BACKUP_DIR defaults to ./backups.
#
# Optional: BACKUP_VIA_DOCKER=true (dump inside the compose `db` container; then only
# POSTGRES_DB and POSTGRES_USER are needed), BACKUP_ENCRYPTION_PASSPHRASE (AES-256),
# BACKUP_S3_BUCKET / BACKUP_S3_PREFIX / BACKUP_S3_ENDPOINT_URL (off-box copy).
#
# Usage: ./scripts/db_backup.sh
# Intended to be run from a cron job / scheduled task on a schedule
# appropriate to your data change rate (see docs/PRODUCTION_DEPLOYMENT_GUIDE.md
# for the recommended retention/schedule).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=backup_common.sh
. "${SCRIPT_DIR}/backup_common.sh"

: "${POSTGRES_DB:?Set POSTGRES_DB}"
: "${POSTGRES_USER:?Set POSTGRES_USER}"

BACKUP_DIR="${BACKUP_DIR:-./backups}"
mkdir -p "$BACKUP_DIR"
umask 077

TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/qtesthub_${TIMESTAMP}.dump"

if [ "${BACKUP_VIA_DOCKER:-false}" = "true" ]; then
    # Compose mode: dump from inside the db container (no host client tools, no open port).
    echo "Backing up ${POSTGRES_DB} via docker compose -> ${OUT_FILE}"
    compose_cmd exec -T db pg_dump --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" \
        --format=custom --no-owner > "$OUT_FILE"
else
    : "${POSTGRES_HOST:?Set POSTGRES_HOST (or BACKUP_VIA_DOCKER=true)}"
    : "${POSTGRES_PORT:=5432}"
    : "${PGPASSWORD:?Set PGPASSWORD (the Postgres owner role password)}"
    export PGPASSWORD
    echo "Backing up ${POSTGRES_DB}@${POSTGRES_HOST}:${POSTGRES_PORT} -> ${OUT_FILE}"
    pg_dump \
        --host="$POSTGRES_HOST" \
        --port="$POSTGRES_PORT" \
        --username="$POSTGRES_USER" \
        --dbname="$POSTGRES_DB" \
        --format=custom \
        --no-owner \
        --file="$OUT_FILE"
fi

# An empty or truncated dump must never be treated as a good backup.
[ -s "$OUT_FILE" ] || { echo "Dump is empty: $OUT_FILE" >&2; rm -f "$OUT_FILE"; exit 1; }

echo "Backup complete: $OUT_FILE ($(du -h "$OUT_FILE" | cut -f1))"
finalize_backup "$OUT_FILE"

# Retention (local copies): delete dumps older than BACKUP_RETENTION_DAYS (default 14).
# Remote copies: set a lifecycle rule on the bucket (see docs/PRODUCTION_DEPLOYMENT_GUIDE.md).
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
find "$BACKUP_DIR" \( -name 'qtesthub_*.dump' -o -name 'qtesthub_*.dump.enc' \) -mtime "+${RETENTION_DAYS}" -print -delete
