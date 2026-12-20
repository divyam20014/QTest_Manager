#!/usr/bin/env bash
# Tier 0 / ADR-052: database restore, pairing scripts/db_backup.sh's dumps.
#
# Restores a pg_dump custom-format (-Fc) backup into POSTGRES_DB. This is a
# DESTRUCTIVE operation against the target database -- it drops and
# recreates the target database before restoring, so run it only against a
# database you intend to overwrite (a freshly provisioned one, or one you
# have independently confirmed you want to replace).
#
# Required env vars (same as db_backup.sh): POSTGRES_HOST, POSTGRES_PORT,
# POSTGRES_DB, POSTGRES_USER, PGPASSWORD.
#
# Usage: ./scripts/db_restore.sh [--yes] /path/to/qtesthub_<timestamp>.dump[.enc]
#
# Encrypted backups (.enc) are decrypted with BACKUP_ENCRYPTION_PASSPHRASE first.
# --yes (or RESTORE_CONFIRM=<database name>) skips the typed confirmation, for runbooks and
# restore drills. BACKUP_VIA_DOCKER=true restores inside the compose `db` container (only
# POSTGRES_DB and POSTGRES_USER are needed); stop the api and worker services first.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=backup_common.sh
. "${SCRIPT_DIR}/backup_common.sh"

ASSUME_YES=false
if [ "${1:-}" = "--yes" ]; then ASSUME_YES=true; shift; fi
DUMP_FILE="${1:?Usage: db_restore.sh [--yes] <path-to-dump-file>}"
if [ ! -f "$DUMP_FILE" ]; then
    echo "Dump file not found: $DUMP_FILE" >&2
    exit 1
fi

: "${POSTGRES_DB:?Set POSTGRES_DB}"
: "${POSTGRES_USER:?Set POSTGRES_USER}"

WORK_FILE="$DUMP_FILE"
if [[ "$DUMP_FILE" == *.enc ]]; then
    : "${BACKUP_ENCRYPTION_PASSPHRASE:?Set BACKUP_ENCRYPTION_PASSPHRASE to restore an encrypted backup}"
    WORK_FILE="$(mktemp)"
    trap 'rm -f "$WORK_FILE"' EXIT
    openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 \
        -pass env:BACKUP_ENCRYPTION_PASSPHRASE -in "$DUMP_FILE" -out "$WORK_FILE"
fi

if [ "$ASSUME_YES" != "true" ] && [ "${RESTORE_CONFIRM:-}" != "$POSTGRES_DB" ]; then
    read -r -p "This will DROP and recreate database '${POSTGRES_DB}'. Type the database name to confirm: " CONFIRM
    if [ "$CONFIRM" != "$POSTGRES_DB" ]; then
        echo "Confirmation did not match. Aborting." >&2
        exit 1
    fi
fi

if [ "${BACKUP_VIA_DOCKER:-false}" = "true" ]; then
    echo "Dropping and recreating ${POSTGRES_DB} (docker compose)..."
    compose_cmd exec -T db psql --username="$POSTGRES_USER" --dbname=postgres \
        -c "DROP DATABASE IF EXISTS \"${POSTGRES_DB}\" WITH (FORCE)"
    compose_cmd exec -T db psql --username="$POSTGRES_USER" --dbname=postgres \
        -c "CREATE DATABASE \"${POSTGRES_DB}\""
    echo "Restoring from ${DUMP_FILE}..."
    compose_cmd exec -T db pg_restore --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" \
        --no-owner < "$WORK_FILE"
else
    : "${POSTGRES_HOST:?Set POSTGRES_HOST (or BACKUP_VIA_DOCKER=true)}"
    : "${POSTGRES_PORT:=5432}"
    : "${PGPASSWORD:?Set PGPASSWORD (the Postgres owner role password)}"
    export PGPASSWORD
    echo "Dropping and recreating ${POSTGRES_DB}..."
    psql --host="$POSTGRES_HOST" --port="$POSTGRES_PORT" --username="$POSTGRES_USER" --dbname=postgres \
        -c "DROP DATABASE IF EXISTS \"${POSTGRES_DB}\" WITH (FORCE)"
    psql --host="$POSTGRES_HOST" --port="$POSTGRES_PORT" --username="$POSTGRES_USER" --dbname=postgres \
        -c "CREATE DATABASE \"${POSTGRES_DB}\""
    echo "Restoring from ${DUMP_FILE}..."
    pg_restore \
        --host="$POSTGRES_HOST" \
        --port="$POSTGRES_PORT" \
        --username="$POSTGRES_USER" \
        --dbname="$POSTGRES_DB" \
        --no-owner \
        --jobs=4 \
        "$WORK_FILE"
fi

echo "Restore complete. The api container applies any newer migrations on start (the"
echo "\`migrate\` service in docker-compose.prod.yml); see docs/PRODUCTION_DEPLOYMENT_GUIDE.md."
