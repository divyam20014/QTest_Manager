<!-- Synced copy of docs/PRODUCTION_DEPLOYMENT_GUIDE.md (the canonical,
     cross-referenced-elsewhere location) -- kept here too to match the
     requested docs/deployment/ layout. Edit the canonical file; re-copy here. -->

# QTestHub — Production Deployment Guide

Written for: whoever is deploying QTestHub to a real environment for the first
time (an ops/platform engineer, not a QTestHub end user). Produced as part of
Tier 0 (ADR-052) of the post-audit remediation plan.

This guide assumes Docker and Docker Compose (v2) are available on the target
host, and that you own a domain if you intend to serve HTTPS (recommended for
any real deployment).

## 1. What you're deploying

Five containers, defined in `docker-compose.prod.yml` (distinct from the
dev-focused `docker-compose.yml` at the repo root — do not use the dev file
for a real deployment):

| Service | What it is | Reachable from |
|---|---|---|
| `db` | PostgreSQL 16 | only other containers (no host port) |
| `api` | FastAPI backend | only other containers |
| `worker` | background job queue worker (Tier 1 / ADR-053 — same image as `api`, different entrypoint) | nothing (outbound DB connections only) |
| `web` | nginx serving the built frontend, proxies `/api/` to `api` | only other containers |
| `proxy` | nginx reverse proxy, TLS termination | the public internet (ports 80/443) |

Attachment storage defaults to the local `qtesthub_attachments` volume; set
`STORAGE_BACKEND=s3` (plus `S3_BUCKET`/`S3_REGION`/`S3_ENDPOINT_URL`/
`S3_ACCESS_KEY_ID`/`S3_SECRET_ACCESS_KEY`) to use AWS S3 or an S3-compatible
service instead — see `.env.example` and ADR-053.

## 2. Environment configuration

1. Copy `.env.example` (repo root) to `.env`.
2. Replace every `CHANGE_ME` placeholder with a real, randomly generated
   value. In particular:
   - `POSTGRES_PASSWORD`, `APP_DB_PASSWORD`, `IDENTIFY_DB_PASSWORD` — long
     random strings (e.g. `openssl rand -base64 32`). These are three
     **different** passwords for three different Postgres roles (ADR-006: the
     app connects as a least-privilege role, migrations run as the owner role;
     ADR-067: the tenant-less login lookup has its own role). The compose file
     refuses to start without `IDENTIFY_DB_PASSWORD`.
   - `AI_CREDENTIAL_ENCRYPTION_KEY` — generate with:
     ```
     python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
     ```
     Back this up somewhere durable outside the `.env` file itself (e.g. your
     secrets manager) — losing it makes any tenant's saved AI provider
     credentials permanently undecryptable.
   - `CORS_ALLOW_ORIGINS` — the exact origin(s) your frontend is served from,
     as a JSON array string, e.g. `["https://app.example.com"]`.
   - `APP_BASE_URL` � the public origin (e.g. `https://app.example.com`).
     Invitation, password-reset and email-confirmation links are built from it
     (ADR-216); without it the links are relative and useless in an email.
3. **Never commit `.env`.** It is already listed in `.gitignore`. Treat it as
   a secret: inject it via your platform's secret store (e.g. a Docker
   secret, a Kubernetes Secret, your cloud provider's secrets manager) rather
   than leaving a plaintext file on disk long-term, where your infrastructure
   supports that. At minimum, restrict its file permissions (`chmod 600 .env`)
   and never check it into version control, a CI log, or a support ticket.

## 3. First-time (empty environment) deployment

From the repo root, with `.env` in place:

```bash
docker compose -f docker-compose.prod.yml build
docker compose -f docker-compose.prod.yml up -d
```

This brings up `db` first (waits for its healthcheck), then the one-shot
`migrate` service (runs `alembic upgrade head` and exits — see §4), then `api`
(starts only after `migrate` succeeded, then waits for its own `/api/v1/ready`
healthcheck), then `web`, `worker` and `proxy`.

Verify:
```bash
docker compose -f docker-compose.prod.yml ps        # all healthy
curl -k https://<your-host>/api/v1/ready            # {"data":{"status":"ready"}}
curl -k https://<your-host>/                        # frontend HTML
```

Then provision your first tenant via the Platform Administration API (there
is no seeded tenant) — see `docs/ADMINISTRATOR_GUIDE.md` §1.

## 4. Database migrations

Migrations run in the one-shot `migrate` service of `docker-compose.prod.yml`
(`alembic upgrade head`); `api` and `worker` wait for it to complete
successfully, so replicas never race on a migration and a failed migration
stops the rollout (`docker compose logs migrate`). The dev compose file and a
plain `docker run` of the image still migrate on start (`backend/Dockerfile`). For a
**first deployment** this creates the full schema from scratch. For an
**upgrade** of an existing deployment:

1. **Back up first** (§5) — always, before any migration.
2. Pull the new image/code, then `docker compose -f docker-compose.prod.yml up -d --build`.
   The `migrate` service re-runs `alembic upgrade head`, which only applies
   migrations after the currently-recorded revision — already-applied
   migrations are no-ops.
3. Confirm: `docker compose -f docker-compose.prod.yml logs migrate | grep -i alembic`
   shows the upgrade completing without error, and `/api/v1/ready` returns
   `200`.

**Rolling back a migration** (only if a deployed migration must be reverted):
```bash
docker compose -f docker-compose.prod.yml run --rm api alembic downgrade -1
```
Review the specific migration's `downgrade()` function first — a downgrade
that drops a column is itself destructive to any data already written into
it since the upgrade.

## 5. Backup & restore

See `scripts/db_backup.sh`, `scripts/db_restore.sh`, and
`scripts/attachments_backup.sh` (repo root). None of these scripts embed
credentials — they read `POSTGRES_HOST`/`POSTGRES_USER`/`PGPASSWORD`/etc.
from the calling environment.

**Compose host (ADR-215).** Set `BACKUP_VIA_DOCKER=true` plus `POSTGRES_DB` and
`POSTGRES_USER`: `db_backup.sh` then dumps inside the `db` container (no host
Postgres tools, no open database port). Run from the repository root, or set
`COMPOSE_FILE`. For attachments on the local backend set
`ATTACHMENTS_VOLUME=qtesthub-prod_qtesthub_attachments` instead of a host path.

**Encryption and an off-box copy.** Set `BACKUP_ENCRYPTION_PASSPHRASE` and each
file is encrypted with AES-256 (PBKDF2) to `*.enc` before it is stored; set
`BACKUP_S3_BUCKET` (and optionally `BACKUP_S3_PREFIX`, `BACKUP_S3_ENDPOINT_URL`
for MinIO or R2) and it is copied to the bucket with the AWS CLI. Keep the
passphrase in your secrets manager, never in the bucket: without it a backup
cannot be restored. A failed upload or an empty dump makes the script exit
non-zero, so cron or monitoring notices. Both warn loudly when left unset.
Remote retention is a bucket lifecycle rule; `BACKUP_RETENTION_DAYS` (default
14) only prunes local copies.

**Recommended schedule:** a nightly `db_backup.sh` + `attachments_backup.sh`
run (cron or your platform's scheduler). Do a restore drill into a scratch
database at least quarterly.

**Restore** (`scripts/db_restore.sh [--yes] <dump-file>[.enc]`) is destructive —
it drops and recreates the target database. Stop `api` and `worker` first.
`.enc` files are decrypted with `BACKUP_ENCRYPTION_PASSPHRASE`; `--yes` (or
`RESTORE_CONFIRM=<db name>`) skips the typed confirmation for runbooks and
drills. Afterwards run `docker compose -f docker-compose.prod.yml up -d`; the
`migrate` service brings the restored schema to the current head (§4).

**Resource limits.** Every service has a memory and CPU ceiling so one runaway
container cannot starve the rest of the host: `API_MEM_LIMIT`/`API_CPUS`,
`WORKER_*`, `DB_MEM_LIMIT`/`DB_CPUS`, `WEB_*`, `PROXY_*` (defaults 1g/2, 1g/1,
2g/2, 256m/0.5, 256m/0.5), plus `CLAMAV_MEM_LIMIT`/`CLAMAV_CPUS` (2g/1.0). Size them to the host; a container that hits its
memory limit is killed and restarted.

There is no object storage layer yet (attachment files live on a Docker
volume, see `ADR-012`/the implementation audit's finding #3) — the
attachments tar backup above is the only durable copy today; losing the
`qtesthub_attachments` volume without a recent tar backup loses uploaded
files (not database rows, which reference them by path).

## 6. Reverse proxy & HTTPS

`deploy/nginx/reverse-proxy.conf` is mounted into the `proxy` service and
expects a certificate/key pair at `/etc/nginx/certs/fullchain.pem` and
`/etc/nginx/certs/privkey.pem` (point `TLS_CERT_DIR` in `.env` at the host
directory holding them — e.g. certbot's
`/etc/letsencrypt/live/<your-domain>/`).

Obtaining the certificate itself (ACME/Let's Encrypt issuance, DNS
validation, renewal automation) is domain-specific and deliberately **not**
automated by this repo — run certbot (or use your CA/cloud provider's
preferred flow) against your real domain, then point `TLS_CERT_DIR` at its
output. For a quick smoke test without a real domain/certificate yet, comment
out the `return 301 https://...` redirect and the `443` server block in
`deploy/nginx/reverse-proxy.conf`, leaving only plain port 80 — do **not**
leave a production deployment running this way.

## 7. Health checks, logging, error monitoring

- **Liveness:** `GET /api/v1/health` — process is up.
- **Readiness:** `GET /api/v1/ready` — process is up AND the database is
  reachable. Point your orchestrator's readiness probe here, not `/health`.
- **Logs:** the backend emits one JSON object per line (`timestamp`,
  `level`, `logger`, `message`, `request_id`) to stdout — point your log
  aggregator (e.g. CloudWatch, Loki, Datadog) at the container's stdout, no
  extra configuration needed. Every request gets an `X-Request-ID` (honoring
  one your proxy/client already set, generating one otherwise), echoed back
  on the response and attached to every log line emitted while handling that
  request — use it to correlate a user-reported error with your logs.
- **Error monitoring:** optional Sentry integration, off by default. Set
  `SENTRY_DSN` in `.env` to enable; leave blank to skip entirely (no
  behavior change, no extra outbound network calls).

## 7a. Startup configuration validation (deployment-hardening pass)

With `ENVIRONMENT=production`, the `api` container refuses to start (with a
clear error listing every problem at once, not just the first) if:

- `MFA_DELIVERY_MODE` is still `simulated` — that mode returns the one-time
  code directly in the `/auth/login` response body, which is correct for
  dev/test and a critical leak in production.
- `DATABASE_URL` is still the hardcoded local-dev default.
- `CORS_ALLOW_ORIGINS` is unset, still the local-dev default, or `*`.
- `MALWARE_SCAN_REQUIRED=true` (the compose default) while `MALWARE_SCAN_HOST`
  is empty, or `MALWARE_SCAN_FAIL_OPEN=true` (ADR-216).

This is a second, application-level check alongside the `${VAR:?...}` guards
already in `docker-compose.prod.yml` — it also catches a deployment that runs
the image some other way (a different orchestrator, a manual `docker run`).
See `app/core/config.py::validate_for_production`.

**Malware scanning (ADR-216).** `docker-compose.prod.yml` runs a `clamav`
service (clamd on port 3310) and `api` waits for it to be healthy. Every
attachment upload is scanned; an infected file, or a scanner that cannot be
reached, rejects the upload (scanning is required and fails closed). The first
start downloads virus signatures and can take several minutes (the healthcheck
allows 5), and clamd needs about 1-2 GB of memory. Signatures live in the
`qtesthub_clamav` volume and refresh daily. To run without it, remove the
service and set `MALWARE_SCAN_REQUIRED=false` and `MALWARE_SCAN_HOST=`;
uploads are then unscanned.

**Rate limits (ADR-216).** The sign-in, reset, signup and platform-login
limits are counted in Postgres (`rate_limit_counters`), so all API workers
share them. If Postgres is unreachable the limiter fails open.

**Security-event logging**: failed tenant logins, MFA lockouts, platform-admin
lockouts, IP-allowlist rejections, and rate-limit trips each emit a
`security_event=...` JSON log line (in addition to the generic per-request
access log) — grep your log aggregator for `security_event` to build an
alert on repeated auth failures.

**Session rotation**: the session cookie's value changes when MFA
verification succeeds (not just an in-place flag flip on the same row) — a
pre-MFA session id can never be replayed to reach an authenticated state.
See `docs/deployment/SECURITY_CONFIGURATION.md` for the full security posture.

## 8. Connection pooling & scaling notes

`WEB_CONCURRENCY` (default 4), `DB_POOL_SIZE` and `DB_MAX_OVERFLOW` (both
default 6, ADR-212) control the backend's
SQLAlchemy connection pool per `api` container/process. If you scale `api`
to multiple replicas, remember Postgres's own `max_connections` must
accommodate `(pool_size + max_overflow) × replica_count` plus headroom for
`psql`/migration/backup connections — size `max_connections` accordingly or
lower the per-replica pool settings.

This deployment has no horizontal autoscaling config (Tier 1 added the
background job queue itself — see the `worker` row in §1's table; scaling
that beyond one replica would need the job-claim query's `FOR UPDATE SKIP
LOCKED` pattern re-verified under concurrency, not just more replicas) — both
are tracked as separate, later roadmap items, not part of this guide.

## 9. Clean-environment verification checklist

Before considering a deployment "production ready," confirm, from a torn-down
state (`docker compose -f docker-compose.prod.yml down -v` — note `-v` also
deletes volumes, only do this against a throwaway/staging environment, never
a real one with data you want to keep):

- [ ] `docker compose -f docker-compose.prod.yml up -d --build` succeeds with
      no manual intervention, using only `.env` (no dev defaults, no
      hardcoded credentials in any checked-in file).
- [ ] The `migrate` service exits 0 (check `docker compose logs migrate`).
- [ ] `GET /api/v1/ready` returns 200.
- [ ] The frontend loads at `https://<host>/` and can reach the API through
      the same origin (no CORS errors in the browser console).
- [ ] A test tenant can be provisioned via the Platform Administration API
      (`docs/ADMINISTRATOR_GUIDE.md` §1) and its admin user can log in.
- [ ] `scripts/db_backup.sh` produces a dump file, and
      `scripts/db_restore.sh` successfully restores it into a fresh database
      (or run `deployment/scripts/verify_backup.sh <dump>`, which does this
      automatically against a disposable database and never touches the
      real one).
- [ ] `deployment/scripts/health_check.sh` reports all checks passing.
- [ ] Restarting every container (`docker compose -f docker-compose.prod.yml
      restart`) does not lose data — confirm a record created before the
      restart is still present after.

See `docs/deployment/` for the full deployment documentation set (assessment,
database migration, backup/restore, security configuration, administrator
and user guides) produced alongside this guide.
