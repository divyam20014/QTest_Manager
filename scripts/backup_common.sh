# Shared by db_backup.sh and attachments_backup.sh (sourced, not run).
#
# finalize_backup FILE
#   1. If BACKUP_ENCRYPTION_PASSPHRASE is set, encrypts FILE with AES-256-CBC (PBKDF2) to
#      FILE.enc and removes the plain copy. Keep the passphrase OUTSIDE the backup bucket:
#      without it the backup cannot be restored.
#   2. If BACKUP_S3_BUCKET is set, copies the result to s3://$BACKUP_S3_BUCKET/$BACKUP_S3_PREFIX
#      with the AWS CLI (BACKUP_S3_ENDPOINT_URL for MinIO / R2 / other S3-compatible stores;
#      credentials from AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY or the instance role).
#   Prints the final local path on stdout's last line via FINAL_BACKUP_FILE.
# A failed upload fails the whole script (non-zero exit) so cron / monitoring notices.

finalize_backup() {
    local file="$1"
    if [ -n "${BACKUP_ENCRYPTION_PASSPHRASE:-}" ]; then
        command -v openssl >/dev/null || { echo "openssl is required for encryption" >&2; return 1; }
        openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt \
            -pass env:BACKUP_ENCRYPTION_PASSPHRASE -in "$file" -out "${file}.enc"
        rm -f "$file"
        file="${file}.enc"
        echo "Encrypted: $file"
    else
        echo "WARNING: BACKUP_ENCRYPTION_PASSPHRASE not set; backup is stored unencrypted." >&2
    fi
    if [ -n "${BACKUP_S3_BUCKET:-}" ]; then
        command -v aws >/dev/null || { echo "aws CLI is required for BACKUP_S3_BUCKET" >&2; return 1; }
        local dest="s3://${BACKUP_S3_BUCKET}/${BACKUP_S3_PREFIX:-qtesthub/}$(basename "$file")"
        local endpoint=()
        [ -n "${BACKUP_S3_ENDPOINT_URL:-}" ] && endpoint=(--endpoint-url "$BACKUP_S3_ENDPOINT_URL")
        aws "${endpoint[@]}" s3 cp --only-show-errors "$file" "$dest"
        echo "Uploaded: $dest"
    else
        echo "WARNING: BACKUP_S3_BUCKET not set; the backup exists only on this host." >&2
    fi
    FINAL_BACKUP_FILE="$file"
}

# Compose mode: BACKUP_VIA_DOCKER=true runs pg_dump / pg_restore inside the `db` container of
# the production stack, so the host needs neither the Postgres client tools nor a published
# database port. COMPOSE_FILE defaults to docker-compose.prod.yml in the repository root.
compose_cmd() {
    docker compose -f "${COMPOSE_FILE:-docker-compose.prod.yml}" "$@"
}
