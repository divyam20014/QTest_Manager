# Q-Vera — Production Deployment Guide

Written for: whoever is deploying Q-Vera to a real environment for the first
time (an ops/platform engineer, not a Q-Vera end user). Produced as part of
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
| `ollama` | local AI model server (ADR-228; CPU, one model and one request at a time) | only other containers (no host port) |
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
     credentials and Platform Admin MFA secrets permanently
     undecryptable. It may be a comma-separated list for rotation: see section 5a.
   - `AUDIT_CHECKPOINT_HMAC_KEY` (ADR-085) — signs the audit-chain checkpoints.
     Generate with:
     ```
     python -c "import secrets; print(secrets.token_urlsafe(48))"
     ```
     At least 32 characters and different from every other secret. Keep it in
     your secrets manager, **not** in the database or in a backup stored with it:
     the protection exists only while a database administrator cannot read this
     key. `api` and `worker` both need the same value. The application refuses
     to start in production without it. Changing it makes every earlier
     checkpoint fail `signature_invalid`, so export the checkpoints first and
     keep the old key to verify them; there is no rotation procedure yet.
   - `CORS_ALLOW_ORIGINS` — the exact origin(s) your frontend is served from,
     as a JSON array string, e.g. `["https://app.example.com"]`.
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

**Platform Admin MFA (ADR-074).** Sign-in to `/platform-admin` needs the admin's password *and* a code from an authenticator app; HTTP Basic is no longer accepted. Seed the first admin without `--totp-secret` (that flag is refused when `ENVIRONMENT=production`); the seed script prints a **one-time enrolment code** (ADR-080, shown once, valid `PLATFORM_ENROLMENT_CODE_TTL_HOURS` hours, default 24). Sign in at `/platform-admin` straight away, enter that code, enrol an authenticator, and store the 10 recovery codes safely. Pass the enrolment code to any other person separately from their password. Platform MFA secrets are encrypted with `AI_CREDENTIAL_ENCRYPTION_KEY`: the application now refuses to start in production if it is unset or not a valid Fernet key, and **rotating it makes stored MFA secrets unreadable** (reset each admin with `python -m scripts.reset_platform_admin_mfa --email ...`, which prints a fresh one-time enrolment code, and have them re-enrol). The platform session cookie is `Secure` and `SameSite=Strict`, so the console and the API must be served over HTTPS from the same site (for example `app.example.com` and `api.example.com`), and `CORS_ALLOW_ORIGINS` must list the console origin exactly (it is also checked as the allowed `Origin` for state-changing platform requests).

**Platform Admin session hardening (ADR-083).** Migration `d6f0b4c8e2a3` adds `ua_hash` and `step_up_at` to `platform_sessions` (run `alembic upgrade head`; sessions that exist during the upgrade skip the User-Agent check until they expire). Settings: `PLATFORM_SESSION_IDLE_MINUTES` (default 30; the application refuses to start in production outside 1..1440), `PLATFORM_STEP_UP_MINUTES` (default 5; same bounds) and `PLATFORM_SESSION_BIND_IP` (default `false`; set `true` only if admins have stable addresses, otherwise a mobile or VPN address change signs them out; behind a proxy set `TRUST_PROXY_HEADERS` correctly or every request looks like the proxy's address). The User-Agent binding is always on and there is no setting that disables step-up. Watch the platform audit trail for `session_binding_failed` (possible cookie theft), `session_idle_expired`, `step_up_failed` and `session_revoked`.

**Platform Admin password change and reset (ADR-081).** Admins change their own password in the console (current password plus a fresh authenticator code); another admin can force a reset, which ends the target's sessions, blocks their old password and issues a one-time reset code valid `PLATFORM_PASSWORD_RESET_CODE_TTL_HOURS` hours (default 24). Migration `b4d8f2a6c1e9` adds `password_reset_code_hash` / `password_reset_code_expires_at` to `platform_admins` (run `alembic upgrade head`). The two endpoints are limited to 5-10 requests per minute per IP and `AUTH_RATE_LIMIT_MULTIPLIER` must stay 1 in production (already enforced). Never log or relay reset codes in the same channel as a password. WebAuthn is not supported.

**Local AI model (ADR-228).** The AI features run on the `ollama` container, not on an outside AI service, so no API key is needed and no document leaves the server. After the first `up -d`, install the model once (it is kept in the `qtesthub_ollama` volume):

```bash
docker compose -f docker-compose.prod.yml exec ollama ollama pull "$LOCAL_AI_MODEL"
```

Size the host for it: the container is capped at `OLLAMA_MEM_LIMIT` (default 5g) and `OLLAMA_CPUS` (default 3). On CPU a 3-4B model writes a few tokens per second.

**Optional fast model (ADR-235).** Set `LOCAL_AI_FAST_MODEL` (for example `qwen3:1.7b`) and the capabilities marked `model_tier = "fast"` in their agent file use it: the Copilot's questions and status reports, requirement change impact, root-cause suggestions and premium explanations. Each was measured as good as `qwen3:4b` on its evaluation and about twice as fast. Leave it empty to run everything on `LOCAL_AI_MODEL` (the default). When you set it:
- pull the model too: `docker compose -f docker-compose.prod.yml exec ollama ollama pull "$LOCAL_AI_FAST_MODEL"`;
- set `OLLAMA_MAX_LOADED_MODELS=2` and raise `OLLAMA_MEM_LIMIT` to about `6g`, because both models must stay loaded (measured 5.5 GB for `qwen3:4b` plus `qwen3:1.7b`). With one model allowed, every switch reloads a model, 40–120 s on CPU, which is slower than not using the fast model at all;
- check **Settings › AI features**, which shows whether the fast model is installed. If it is missing, those capabilities fall back to `LOCAL_AI_MODEL` and each run records why.

Keep the host's own memory free: when the operating system runs short and pages the model out, a call slows from about a minute to several (measured in `docs/product-expansion/AI_PERFORMANCE.md`).

**AI runs in the worker (ADR-229).** An AI request returns at once; the `worker` container runs it on its own AI lane, one run at a time, and the screen follows its progress. No proxy timeout needs raising. Settings:
- `AI_REQUEST_TIMEOUT_SECONDS` (300): one model call.
- `AI_EXECUTION_TIMEOUT_SECONDS` (900): a whole run, or one turn of a long workflow. Keep it well below `JOB_STALE_MINUTES`.
- `AI_EXECUTION_QUEUE_EXPIRY_MINUTES` (30): a run still queued after this is expired.
- `AI_EXECUTION_RETENTION_DAYS` (90): finished runs and their steps are purged after this.
- `AI_WORKER_LANE_ENABLED` (true): set false to run AI jobs on the main job loop.

Agent definitions ship in the image (`backend/app/services/ai/agents/*.toml`); the API and the worker refuse to start if one is malformed. Admins switch agents off or pin a version on the AI page.

**Knowledge documents (ADR-230).** Uploaded documents are stored through the same storage backend as attachments (local volume or S3) and count towards the plan's storage allowance; back them up with the attachments. Text extraction runs in the `worker` main loop (no model needed). Settings:
- `AI_KNOWLEDGE_MAX_BYTES` (15728640, 15 MB): largest document. Keep it below the proxies' `client_max_body_size` (20 MB).
- `AI_KNOWLEDGE_MAX_PAGES` (500): longest PDF.
- `AI_KNOWLEDGE_DOCX_MAX_UNZIPPED_BYTES` (104857600, 100 MB): zip-bomb guard for Word files.
- `AI_KNOWLEDGE_CHUNK_CHARS` (1200): passage size for search.
If you raise it, raise `client_max_body_size` in both nginx configurations too.

**Optional external AI models (ADR-236).** Test case writing, test case review and defect analysis can use a free external model before the local one. Everything else always stays on your server. Nothing is sent until all three steps are done:
1. Set a key in `.env`: `GROQ_API_KEY`, or `CLOUDFLARE_ACCOUNT_ID` with `CLOUDFLARE_API_TOKEN`, or `OPENROUTER_API_KEY`. For Groq, also switch on Zero Data Retention in its Data Controls.
2. Run the quality check for that provider in the api container: `python -m scripts.ai_eval_external --provider groq`. It sends invented fixtures only. Copy the pairs it prints into `AI_EXTERNAL_APPROVED`, then recreate `api` and `worker`.
3. An organization's admin switches on **Allow external AI** in Settings, AI features.

The daily allowances (`GROQ_DAILY_REQUESTS`, `GROQ_DAILY_TOKENS`, `CLOUDFLARE_DAILY_NEURONS`, `OPENROUTER_DAILY_REQUESTS`) are shared by every organization on the server. When one is used up, or a provider fails, the call goes to the next provider and then to the local model. Changing a provider's model means running step 2 again.

**BRD workflow (ADR-231).** Turning a BRD into drafts takes minutes per page on CPU, so it runs in turns: each turn works up to `AI_WORKFLOW_TURN_SECONDS`, then the run goes to the back of the AI queue so other people's AI requests are not held up. Settings:
- `AI_WORKFLOW_TURN_SECONDS` (600): one turn. Keep it below `AI_EXECUTION_TIMEOUT_SECONDS`.
- `AI_WORKFLOW_MAX_HOURS` (8): a whole workflow; past it the run ends with what it made.
- `AI_BRD_MAX_REQUIREMENTS` (60): requirements drafted from one BRD.
- `AI_BRD_BATCH_CHARS` (2400): BRD text sent per model call. Keep it within the model's context (4,096 tokens for the default model).

**Insurance validation (ADR-232).** Premium checks and document field comparison are plain code and take under a second; the model only writes an optional explanation (one call) or looks for document fields the labels missed. Setting:
- `AI_DOCUMENT_MODEL_CALLS` (6): AI field searches allowed in one document validation run. Each takes 1–2 minutes on CPU; set 0 to switch the AI search off.

**Defect analysis and Copilot reports (ADR-233).** A defect analysis and a status report are one model call each (about 45–115 s on CPU); everything else is code. The worker's sweep starts due scheduled reports every 15 minutes, on the AI lane, and their notifications are emailed only in real email mode (`NOTIFICATION_EMAIL_DELIVERY_MODE=real` with SMTP set). Setting:
- `AI_APPROVAL_TTL_HOURS` (24): how long a suggested change to a defect may wait for approval before it expires.

**AI retention, analytics and baselines (ADR-234).** The worker's daily sweep deletes documents uploaded only to be validated, with their stored files. Setting:
- `AI_VALIDATION_DOC_RETENTION_DAYS` (30): days a document to validate is kept; 0 keeps them.

To record baselines for AI › Analytics, run the evaluation scripts against the production database on a quiet machine, for example `python -m scripts.ai_eval_copilot --record` (also `ai_eval_brd`, `ai_eval_insurance`). Each takes 5–30 minutes on CPU and writes only to `ai_eval_runs`. Sizing and measured timings: `docs/product-expansion/AI_PERFORMANCE.md`.

Check readiness in the admin console (Settings, AI features, Model status) or with `GET /api/v1/ai/status`. Tenants still switch AI on themselves; with the model missing, AI requests fail with a clear message and nothing else is affected.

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
docker compose -f docker-compose.prod.yml run --rm migrate su app -s /bin/sh -c "alembic downgrade -1"
```
Run it through the `migrate` service: it is the only service that holds the database
owner credentials (the `api` container deliberately does not).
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

**Schedule it (Stage 2, 5.2).** `scripts/backup_all.sh` is the one entry point to
schedule: it runs the database and the attachments backup (one failing does not skip
the other) and writes `$BACKUP_DIR/.last_success` only when **both** succeeded.
`scripts/backup_check.sh [hours]` (default 30) reads that file and exits 1 when the
last good backup is older than the limit (2 if there never was one), so a job that
ran but failed, or did not run at all, is noticed. Ready-made schedules are in
`deploy/backup/`: `qtesthub-backup.cron` (cron.d) or the `qtesthub-backup*.service` /
`.timer` pairs (systemd), both running at 02:15 with the freshness check at 08:00.
Put the settings in `/etc/qtesthub/backup.env` (template: `backup.env.example`), a
file that holds only backup settings and not the application's `.env`. With
`STORAGE_BACKEND=s3` set `BACKUP_SKIP_ATTACHMENTS=true`. The cron and systemd files
were not run on a real host; try one run by hand (`sudo -u qtesthub` ...) before
relying on the timer. The scripts must be executable: Git keeps that, but a copy made on
Windows may lose it, and the run then stops with "Permission denied"; fix it with
`chmod +x scripts/*.sh deployment/scripts/*.sh`. Do a restore drill into a scratch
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
2g/2, 256m/0.5, 256m/0.5). Size them to the host; a container that hits its
memory limit is killed and restarted.

There is no object storage layer yet (attachment files live on a Docker
volume, see `ADR-012`/the implementation audit's finding #3) — the
attachments tar backup above is the only durable copy today; losing the
`qtesthub_attachments` volume without a recent tar backup loses uploaded
files (not database rows, which reference them by path).

## 5a. Rotating `AI_CREDENTIAL_ENCRYPTION_KEY` (ADR-084)

The Fernet key encrypts Platform Admin TOTP secrets at rest
(`platform_admins.mfa_secret_encrypted`). It also encrypted tenant Gemini API keys
until ADR-228 replaced Gemini with a local model and dropped that column.
`AI_CREDENTIAL_ENCRYPTION_KEY` accepts a
**comma-separated list**: the first key encrypts, every key decrypts. Rotation is
therefore zero-downtime: add the new key in front, re-encrypt, drop the old key.
Production startup rejects a malformed or empty entry (the error names the
position, never a key value).

1. **Back up first.** Take a database backup (section 5) and keep a copy of the
   current key in your secrets manager.
2. **Generate the new key**:
   `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
3. **Deploy `NEW,OLD`** (new key first, no spaces needed) to the api and worker
   services and restart them. Existing data keeps working; new writes use `NEW`.
4. **Dry run** (writes nothing; reports per column how many values exist, how many
   are already on the new key, how many need rotating, how many are undecryptable):
   `docker compose -f docker-compose.prod.yml exec api python -m scripts.rotate_encryption_key`
5. **Apply** (one transaction, all or nothing; idempotent, safe to re-run):
   `docker compose -f docker-compose.prod.yml exec api python -m scripts.rotate_encryption_key --apply`
   The script refuses to start if any value cannot be decrypted by any configured
   key (exit code 2, counts only). Add the missing old key and retry.
6. **Verify** the old key is no longer needed:
   `docker compose -f docker-compose.prod.yml exec api python -m scripts.rotate_encryption_key --verify`
   Exit 0 means every value decrypts with the first key alone.
7. **Deploy `NEW` only** and restart. Keep the old key in the secrets manager for
   as long as your backups from before step 5 are retained: restoring such a backup
   needs the old key.

**If the key is lost** (every key that encrypted the data): Platform Admin MFA
secrets become unreadable, so those admins cannot pass MFA; recover them with
`docker compose exec api python -m scripts.reset_platform_admin_mfa --email <email>`
(or Reset MFA from another admin). Tenant AI provider keys
cannot be recovered and must be re-entered by the tenant administrator. Nothing else
is affected.

**Cadence:** rotate at least annually, whenever someone with access to the key
leaves, and immediately if the key may have been exposed. The scripts never print a
key, a secret or a ciphertext; do not paste keys into tickets or chat.

## 5b. Audit-chain checkpoints (ADR-085, GAP-01)

The `worker` service writes an HMAC-signed checkpoint for every tenant's audit
chain and for the platform audit chain every `AUDIT_CHECKPOINT_INTERVAL_SECONDS`
(default 3600; `0` turns the worker loop off). A scope with no new events since
its last checkpoint is skipped, so the run is cheap. A scope whose chain already
fails verification is refused and logged as
`security_event=audit_checkpoint_not_written`: alert on it.

Run it by hand, or from cron instead of (or as well as) the worker:

```
docker compose -f docker-compose.prod.yml exec -T api python -m scripts.audit_checkpoint --dry-run
docker compose -f docker-compose.prod.yml exec -T api python -m scripts.audit_checkpoint
docker compose -f docker-compose.prod.yml exec -T api python -m scripts.audit_checkpoint --scope platform
docker compose -f docker-compose.prod.yml exec -T api python -m scripts.audit_checkpoint --scope tenant:<uuid>
```

It prints one line per scope (`created`, `unchanged`, `would_create`, `refused`)
and exits 1 if any scope was refused or failed. Checkpoints are also available on
demand from the Audit Logs page and the Platform Admin Audit tab.

**Sizing the verify call (ADR-087).** Chain verification streams rows (flat memory, about 16 s per 100,000 events on a slow dev laptop, linear in log size) and holds one API request for that time; raise your proxy timeout accordingly for very large tenants, or use `GET /audit-logs/verify-chain?since_checkpoint=true`. Measure on your own hardware with `python -m scripts.audit_chain_loadtest` (run from `backend/` against a non-production Postgres; it creates and drops its own database and refuses `ENVIRONMENT=production`).

**Export off the box.** The checkpoints protect the audit trail only against
someone who cannot also change the checkpoint store. Periodically download
`GET /api/v1/audit-logs/checkpoints/export` (per tenant, as a tenant admin) and
`GET /api/v1/platform/audit-events/checkpoints/export` (as a platform admin) and
keep the files where the database administrator cannot modify them, ideally an
object-lock/WORM bucket. This is what exposes deletion of the newest checkpoints.
Nothing does this automatically yet (KNOWN_GAPS GAP-01).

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
  Lines for a signed-in request also carry `tenant_id` and `user_id` (ids only), and
  anything shaped like an email address is replaced with `[email]` (ADR-223).
- **Metrics:** `GET /api/v1/ops/metrics` (Prometheus text format) is off until you set
  `METRICS_TOKEN` in `.env` (e.g. `openssl rand -hex 32`); it then needs
  `Authorization: Bearer <that value>`. The reverse proxies refuse the path, so run
  Prometheus on the same Docker network and scrape `api:8000` directly; see
  `deploy/prometheus/prometheus.example.yml` and the alert rules in
  `deploy/prometheus/qtesthub-alerts.yml` (API down, 5xx rate, p95 latency, database pool
  nearly full or overflowing). It reports the numbers of all API workers together. The
  background `worker` is not measured yet.
- **Error monitoring:** optional Sentry integration, off by default. Set
  `SENTRY_DSN` in `.env` to enable; leave blank to skip entirely (no
  behavior change, no extra outbound network calls).

## 7a. Startup configuration validation (deployment-hardening pass)

With `ENVIRONMENT=production`, the `api` container refuses to start (with a
clear error listing every problem at once, not just the first) if:

- `MFA_DELIVERY_MODE` is still `simulated` — that mode returns the one-time
  code directly in the `/auth/login` response body, which is correct for
  dev/test and a critical leak in production.
- `MFA_DELIVERY_MODE=real` but `SMTP_HOST` is empty — no MFA email could be sent, so nobody could sign in.
- `DATABASE_URL` is still the hardcoded local-dev default.
- `CORS_ALLOW_ORIGINS` is unset, still the local-dev default, or `*`.
- `AUDIT_CHECKPOINT_HMAC_KEY` is unset, shorter than 32 characters, or equal to another secret (ADR-085).

This is a second, application-level check alongside the `${VAR:?...}` guards
already in `docker-compose.prod.yml` — it also catches a deployment that runs
the image some other way (a different orchestrator, a manual `docker run`).
See `app/core/config.py::validate_for_production`.

**Security-event logging**: failed tenant logins, MFA lockouts, platform-admin
lockouts, IP-allowlist rejections, and rate-limit trips each emit a
`security_event=...` JSON log line (in addition to the generic per-request
access log) — grep your log aggregator for `security_event` to build an
alert on repeated auth failures.

**Session rotation**: the session cookie's value changes when MFA
verification succeeds (not just an in-place flag flip on the same row) — a
pre-MFA session id can never be replayed to reach an authenticated state.
See `docs/deployment/SECURITY_CONFIGURATION.md` for the full security posture.

## 7a. Client IP behind the proxies (ADR-212)

Rate limits, tenant IP allowlists and audit logs need the real client address.
`docker-compose.prod.yml` sets `TRUST_PROXY_HEADERS=true` and
`TRUSTED_PROXY_COUNT=2`: two proxies append to `X-Forwarded-For` (the edge
`proxy`, then `web`), and the edge **overwrites** whatever the client sent, so
the client is the second entry from the right. If you put another reverse
proxy, load balancer or CDN in front of `proxy`, raise `TRUSTED_PROXY_COUNT` by
one for each; if you remove one, lower it. Set `TRUST_PROXY_HEADERS=false`
only when nothing sits in front of the API. Keep the count exact: too small
gives a proxy's address (everyone shares a rate-limit bucket), and too large can
fall back to an earlier, client-influenced entry when the header is shorter than
the count.

Other values the compose file now passes through to `api` and `worker`:
`STORAGE_BACKEND`, `S3_*`, `SMTP_USE_TLS`, `USER_INVITE_TTL_HOURS`. Optional
tuning, all with defaults: `LOGIN_MAX_FAILED_ATTEMPTS` (5),
`LOGIN_LOCKOUT_MINUTES` (15), `SERVICE_TOKEN_TTL_DAYS` (90, 0 = never),
`SIGNUP_MAX_PER_HOUR` (30, 0 = off), `JOB_RETENTION_DAYS` (14, 0 = keep).
Container logs rotate at 10 MB x 5 files per service.

## 7b. Background worker behaviour (ADR-213)

The `worker` container runs two threads: the job loop (imports, exports) and a
sweep thread (stale-job reaper every 60 s, SLA breaches every 5 min, report
schedules every 15 min, allocation reminders and job retention hourly, audit
checkpoints per `AUDIT_CHECKPOINT_INTERVAL_SECONDS`). Each sweep takes a
Postgres advisory lock, so you can run **more than one `worker` replica** and
every sweep still runs on exactly one of them; only the job loop is shared
(rows are claimed with `FOR UPDATE SKIP LOCKED`).

- **Retries.** A tenant or repository export that fails unexpectedly is retried
  up to `JOB_MAX_ATTEMPTS` (3) with delays of 30 s, 60 s, ... (`JOB_RETRY_BACKOFF_SECONDS`).
  Imports are never retried; the user starts them again.
- **Crashed worker.** A job still `running` after `JOB_STALE_MINUTES` (60) is
  requeued (exports) or failed (imports). Set this above your longest legitimate
  job; a very large export that takes longer than an hour needs a higher value.
- **Statement timeout.** `WORKER_DB_STATEMENT_TIMEOUT_MS` defaults to 30 minutes
  (0 = none); the API's own limit stays 30 s.
- **Email.** Notification emails are sent after the commit on a background pool
  (`EMAIL_ASYNC=true`). A failed delivery is logged (`email delivery failed`)
  and never fails the user's action, so watch the logs for it. "Real" delivery
  mode with no `SMTP_HOST` still fails the request, as before.
- **What to watch in the logs:** `requeued stale job`, `failed stale job`,
  `background job failed`, `scheduled report failed`, `email delivery failed`.

## 8. Connection pooling & scaling notes

`WEB_CONCURRENCY` (default 4), `DB_POOL_SIZE` and `DB_MAX_OVERFLOW` (both
default 6, ADR-212) control the backend's
SQLAlchemy connection pool per `api` container/process. If you scale `api`
to multiple replicas (the defaults give 4 workers x 12 = 48 connections per
replica, plus the worker and identify pools), remember Postgres's own `max_connections` must
accommodate `(pool_size + max_overflow) × replica_count` plus headroom for
`psql`/migration/backup connections — size `max_connections` accordingly or
lower the per-replica pool settings.

This deployment has no horizontal autoscaling config (Tier 1 added the
background job queue itself — see the `worker` row in §1's table; scaling
that beyond one replica would need the job-claim query's `FOR UPDATE SKIP
LOCKED` pattern re-verified under concurrency, not just more replicas) — both
are tracked as separate, later roadmap items, not part of this guide.

## 8a. Container hardening and shutdown (Stage 2, 5.2; ADR-224)

`docker-compose.prod.yml` starts the Python containers with a read-only root
filesystem (`read_only: true`, plus a 256 MB `/tmp` tmpfs), every Linux capability
dropped, and `no-new-privileges`. `api` and `worker` start as root only long enough
to fix the owner of `/data/attachments` (they keep `CHOWN`, `DAC_OVERRIDE`, `FOWNER`,
`SETUID`, `SETGID` for that), then drop to the unprivileged `app` user with
`exec setpriv`; `migrate` keeps only `SETUID`/`SETGID`. `db` is locked down the same
way; `web` and `proxy` have `no-new-privileges` only, and `clamav` is unchanged. The
app can write only to `/tmp` and to the volumes you mount; anything else fails with
"read-only file system". If a feature you add needs another writable path, add a
tmpfs or a volume for it, do not drop `read_only`.

Because each process is started with `exec`, uvicorn (and the worker) is PID 1 and
gets `SIGTERM` from `docker stop` directly: the API shuts down in about a second, and
the worker finishes the job it is on and exits (a job still running after Docker's
grace period, 10 s by default, is killed and requeued by the stale-job reaper;
raise it with `stop_grace_period:` if you run very long exports).

`CORS_ALLOW_ORIGINS` must be a JSON list, `["https://app.example.com"]`; a bare URL
stops the app at startup with a settings error.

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
