from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Q-Vera"
    environment: str = "development"
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://qtesthub:qtesthub@localhost:5432/qtesthub"
    # Owner-privileged connection used only to run Alembic migrations
    # (ADR-006: the runtime app role has UPDATE/DELETE revoked on audit_logs
    # and cannot alter schema). Falls back to database_url for local dev.
    migration_database_url: str | None = None

    # ADR-067: a second, narrowly-scoped runtime connection for tenant-less
    # login's identity-resolution lookup (POST /auth/identify). The
    # `users` table is RLS-scoped with FORCE ROW LEVEL SECURITY, so the
    # ordinary app role (bound by `database_url`) cannot look up a user by
    # email alone before any tenant is known -- this role is granted
    # BYPASSRLS, but SELECT-only on `users`/`tenants`, nothing else, and is
    # used by a dedicated engine reserved exclusively for that one lookup
    # (see app/core/db.py's identify_engine). Never used for anything
    # authenticated or state-changing.
    identify_database_url: str = (
        "postgresql+psycopg://qtesthub_identify:qtesthub_identify@localhost:5432/qtesthub"
    )

    session_cookie_name: str = "qth_session"
    # Idle window: a session unused for this long is ended (C10). The absolute limit below is
    # separate; an active user is not signed out by this, only an abandoned browser is.
    session_ttl_minutes: int = 60
    session_absolute_ttl_hours: int = 24

    # Multiplies the per-minute sign-in/MFA rate limits (app/core/rate_limit.py
    # `scaled`). Dev/e2e only; production must leave it at 1.
    auth_rate_limit_multiplier: int = 1

    # Temporary per-account lockout after repeated wrong passwords. The counter
    # resets on a successful login, a password reset, or when the lock expires.
    login_max_failed_attempts: int = 5
    login_lockout_minutes: int = 15

    # Background job reliability. A job that fails with an unexpected error is retried
    # (only job types that are safe to repeat, see job_service) up to this many attempts
    # with exponential backoff; a job stuck "running" longer than job_stale_minutes (the
    # worker died) is requeued or failed by the reaper.
    job_max_attempts: int = 3
    job_retry_backoff_seconds: int = 30
    job_stale_minutes: int = 60

    # Notification emails are sent after the database transaction commits, on a small
    # thread pool, so a slow mail server never holds a request or a transaction open.
    # False sends them inline right after the commit (used by the test suite).
    email_async: bool = True

    # Finished background jobs lose their input payload (e.g. uploaded CSV text) and
    # tenant-export archives are deleted after this many days. 0 = keep forever.
    job_retention_days: int = 14

    # New service tokens expire after this many days (0 = never expire).
    service_token_ttl_days: int = 90

    # Self-service signups allowed across ALL callers per hour (a global cap on
    # top of the per-IP limit, so a botnet cannot mint unlimited tenants). 0 = off.
    signup_max_per_hour: int = 30
    # ADR-216: a self-service signup must confirm its email address (emailed link) before the
    # first admin can sign in. Tests turn this off; the dev and production stacks
    # leaves it on. Invited and admin-created users are never affected.
    signup_require_email_verification: bool = True
    # Lifetimes of the emailed single-use links.
    password_reset_ttl_minutes: int = 30
    email_verification_ttl_hours: int = 48
    # Public address of the web app (https://app.example.com), used to build absolute links in
    # emails. Empty = relative paths, which only work if the mail client knows the host.
    app_base_url: str = ""

    # ADR-011: MFA delivery mode. "simulated" logs/returns the code instead of
    # sending it through a real provider; only ever used outside production.
    mfa_delivery_mode: str = "simulated"

    # SMTP settings for "real" MFA delivery mode (ADR-032). Unused in
    # "simulated" mode. smtp_host empty means "not configured" -- real mode
    # fails loudly rather than silently not sending the code.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from_email: str = "no-reply@qtesthub.local"
    smtp_use_tls: bool = True

    # Local-dev default: browsers treat localhost and 127.0.0.1 as different
    # origins, so both are allowed. validate_for_production() still rejects
    # these defaults, so a production deploy must set CORS_ALLOW_ORIGINS.
    cors_allow_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # ADR-012: attachment bytes live on disk, never as DB blobs. Matches the
    # `qtesthub_attachments` volume already mounted at this path in
    # docker-compose.yml; falls back to a local dir for tests/bare-metal dev.
    attachments_dir: str = "/data/attachments"
    attachment_max_bytes: int = 10 * 1024 * 1024

    # ADR-035: CSV bulk import limits. max_rows matches the spec's "maximum
    # 2,000 test cases per batch" rule; max_bytes is a generous ceiling for
    # a CSV of that size (long step cells included), not a tight budget.
    csv_import_max_bytes: int = 5 * 1024 * 1024
    csv_import_max_rows: int = 2000

    # ADR-120: standard preview/commit import (csv + xlsx).
    import_file_max_bytes: int = 10 * 1024 * 1024
    import_max_rows: int = 20_000
    import_max_columns: int = 60
    import_zip_max_uncompressed_bytes: int = 100 * 1024 * 1024
    import_session_ttl_minutes: int = 30
    import_async_threshold: int = 2000
    import_session_max_bytes: int = 40 * 1024 * 1024

    # ADR-116 / ADR-117: when True, failing a step (verdict `fail`) needs a non-blank
    # `actual_result`. On by default now that the Execution Console asks for it;
    # set REQUIRE_ACTUAL_RESULT_ON_FAIL=false for API clients that do not send the
    # field yet. Blocking a case already needs a reason.
    require_actual_result_on_fail: bool = True

    # AI/SaaS vision roadmap Phase 3 (ADR-045): Fernet key used to encrypt
    # tenant-supplied AI provider API keys at rest. Empty means "not
    # configured" -- saving a key fails loudly rather than storing it
    # unencrypted (same fail-loud convention as smtp_host). ADR-084: may be a
    # comma-separated list for key rotation -- first key encrypts, all decrypt.
    ai_credential_encryption_key: str = ""

    # ADR-085 (GAP-01): HMAC key that signs audit-chain checkpoints. It must live
    # OUTSIDE the database (env / secret manager): the signature only protects
    # anything while the DB owner cannot read this key. Empty in dev/test falls
    # back to a public, dev-only constant; production refuses to boot without a
    # real key (validate_for_production).
    audit_checkpoint_hmac_key: str = ""
    # The worker writes checkpoints on this cadence (0 disables the worker loop;
    # `python -m scripts.audit_checkpoint` from cron works either way).
    audit_checkpoint_interval_seconds: float = 3600.0
    # ADR-228: local AI model server (Ollama), replacing Gemini. The model runs on the
    # organization's own server, so no API key and no document leaves it. Docker
    # Compose runs it as the `ollama` service.
    local_ai_base_url: str = "http://ollama:11434"
    # Chosen by the Phase 0 benchmark (docs/product-expansion/AI_MODEL_BENCHMARK.md).
    local_ai_model: str = "qwen3:4b"
    # ADR-235: a smaller, faster model for capabilities marked model_tier = "fast" in their
    # agent file (e.g. "qwen3:1.7b"). Empty: every capability uses local_ai_model. Both models
    # must fit in memory at once (OLLAMA_MAX_LOADED_MODELS=2), or each switch reloads one.
    local_ai_fast_model: str = ""
    # ADR-236: optional external models (free tiers), used only for test case and defect tasks
    # of organizations that switched on "Allow external AI". Empty key: provider not used.
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    cloudflare_account_id: str = ""
    cloudflare_api_token: str = ""
    cloudflare_model: str = "@cf/openai/gpt-oss-120b"
    openrouter_api_key: str = ""
    # Must end in ":free"; any other id is ignored, so it can never be billed.
    openrouter_model: str = "z-ai/glm-5.3:free"
    # Provider:task pairs that passed the quality check (scripts/ai_eval_external.py), e.g.
    # "groq:generate_test_cases,groq:review_test_case". Empty: no external model is used.
    ai_external_approved: str = ""
    ai_external_timeout_seconds: float = 60.0
    # Free allowances per UTC day (2026-12-30). Check them against your own account.
    groq_daily_requests: int = 100
    groq_daily_tokens: int = 200_000
    cloudflare_daily_neurons: int = 10_000
    openrouter_daily_requests: int = 50
    # Context window (prompt + answer) in tokens. Larger costs RAM and speed on CPU.
    local_ai_num_ctx: int = 4096
    # Upper bound on answer length for test case generation (the longest answer).
    local_ai_max_output_tokens: int = 1500
    local_ai_temperature: float = 0.2
    # qwen3 is a thinking model; `think: false` skips its long hidden reasoning (minutes on
    # CPU). Models without a thinking mode accept and ignore the flag (checked). None = not sent.
    local_ai_think: bool | None = False
    # One model call. CPU inference writes a few tokens a second (ADR-228 has the measured
    # times); since ADR-229 calls run in the worker, not in a web request, so the limit can
    # cover a cold model load plus the longest answer.
    ai_request_timeout_seconds: float = 300.0
    # Measured: 3 cases take ~100 s on this CPU. Kept at 3 so a run stays a couple of minutes.
    ai_max_cases_per_request: int = 3
    # ADR-229: a whole AI run (all its steps). Checked between steps; must stay well below
    # job_stale_minutes so the stale-job reaper never races a live run.
    ai_execution_timeout_seconds: float = 900.0
    # A run still waiting in the queue after this long is marked expired (the user has
    # likely moved on, and the queue must not keep growing behind a slow model).
    ai_execution_queue_expiry_minutes: int = 30
    # Steps, inputs and results of finished runs are purged after this many days (0 = keep).
    ai_execution_retention_days: int = 90
    # The worker's AI lane: one run at a time on CPU. Off = AI runs share the main job loop.
    ai_worker_lane_enabled: bool = True
    # ADR-230: knowledge base. Upload limit, page limit, and how far a DOCX may expand when
    # unzipped (zip-bomb guard). Chunks are about this many characters.
    # Below the proxies' 20 MB request limit (client_max_body_size), with room for the form.
    ai_knowledge_max_bytes: int = 15 * 1024 * 1024
    ai_knowledge_max_pages: int = 500
    ai_knowledge_docx_max_unzipped_bytes: int = 100 * 1024 * 1024
    ai_knowledge_chunk_chars: int = 1200
    # ADR-231: long workflows (BRD to drafts) run in turns. A turn starts no new model call
    # after this many seconds; the run then goes to the back of the AI queue so other
    # people's tasks run in between. Turn plus one model call (ai_request_timeout_seconds)
    # stays within ai_execution_timeout_seconds, which still bounds each turn.
    ai_workflow_turn_seconds: float = 600.0
    # The whole workflow, queue waits included.
    ai_workflow_max_hours: float = 8.0
    # BRD workflow: requirements extracted per run, and BRD text per model call (the
    # model's context is local_ai_num_ctx tokens, about four characters each).
    ai_brd_max_requirements: int = 60
    ai_brd_batch_chars: int = 2400
    # ADR-232: model calls a document validation run may make to look for fields that the
    # label search missed (each 40-140 s on CPU), across all its documents.
    ai_document_model_calls: int = 6
    # ADR-233: how long an AI-suggested change may wait for an editor before it expires.
    ai_approval_ttl_hours: int = 24
    # ADR-234: documents uploaded only to be validated (customer data) are deleted after
    # this many days; 0 keeps them.
    ai_validation_doc_retention_days: int = 30

    # Phase 9 (ADR-051): mirrors ADR-032's MFA simulated/real delivery
    # pattern. "simulated" (default outside production) records the
    # in-app notification only; "real" also emails it via the same SMTP
    # settings MFA already uses.
    notification_email_delivery_mode: str = "simulated"

    # Tier 0 / ADR-052: explicit SQLAlchemy pool tuning. Defaults match
    # SQLAlchemy's own built-in defaults (pool_size=5, max_overflow=10,
    # pool_timeout=30) so dev/test behavior is unchanged; a prod deployment
    # sets these via env vars sized to its expected concurrency.
    db_pool_size: int = 5
    db_max_overflow: int = 10
    db_pool_timeout: int = 30
    # Recycle connections periodically so a managed Postgres (which may
    # silently drop idle connections) never hands back a dead one.
    db_pool_recycle_seconds: int = 1800
    # ADR-113: per-statement ceiling (ms) applied to every pooled app connection so a
    # runaway query cannot hold a connection (and a worker) indefinitely. 0 disables.
    # Exports/verify-chain stream in short statements, so 30 s is generous.
    db_statement_timeout_ms: int = 30000
    db_pool_pre_ping: bool = True
    # ADR-113: seconds a read-only report result (dashboard summary, report
    # aggregates, ...) is reused in-process; invalidated on writes, hard-capped at
    # 60. 0 disables the cache.
    report_cache_ttl_seconds: float = 20.0

    # Tier 0 / ADR-052: optional Sentry error monitoring. Empty (the
    # default) means "not configured" -- sentry_sdk.init is simply skipped,
    # matching the existing fail-quiet-when-unset convention used for
    # ai_credential_encryption_key/smtp_host being empty.
    sentry_dsn: str = ""

    # Stage 2 (5.1): GET /api/v1/metrics (Prometheus text format). Empty = the endpoint does
    # not exist (404). When set, a scraper must send it as `Authorization: Bearer <token>`.
    # The reverse proxies never forward this path; Prometheus scrapes the API directly.
    metrics_token: str = ""

    # Tier 0 / ADR-052: platform-admin brute-force lockout (mirrors the
    # spirit of MFA's attempt_count, applied to the HTTP Basic plane since
    # a full session+MFA replacement was deliberately deferred -- see
    # ADR-052).
    platform_admin_max_failed_logins: int = 5
    platform_admin_lockout_minutes: int = 15

    # ADR-074: Platform Admin session + TOTP MFA (supersedes the HTTP Basic
    # plane described above). A distinct cookie name keeps a tenant session
    # from ever being read as a platform session and vice versa.
    platform_session_cookie_name: str = "qth_platform_session"
    platform_session_absolute_ttl_hours: int = 24
    # ADR-083: session hardening. Idle expiry, optional IP binding (off by default
    # because mobile / VPN users change address) and the step-up freshness window
    # for sensitive actions. The User-Agent binding is always on.
    platform_session_idle_minutes: int = 1440
    platform_session_bind_ip: bool = False
    platform_step_up_minutes: int = 5
    # The password-verified, pre-MFA session is short-lived: it only has to
    # survive the time it takes to type a 6-digit code.
    platform_pre_mfa_ttl_minutes: int = 10
    platform_mfa_max_failed_attempts: int = 5
    platform_mfa_issuer: str = "Q-Vera"
    # ADR-080: a first-time authenticator enrolment also needs a one-time code
    # that the creating admin hands over separately from the password.
    platform_enrolment_code_ttl_hours: int = 24
    # ADR-081: validity of an admin-issued one-time password-reset code.
    platform_password_reset_code_ttl_hours: int = 24

    # ADR-186: optional malware scan of uploads through a ClamAV daemon (clamd). Empty host
    # = no scan (dev/test). With a host set, an infected file is always refused; if the
    # scanner cannot be reached the upload is refused too unless the scan is fail-open.
    malware_scan_host: str = ""
    malware_scan_port: int = 3310
    malware_scan_timeout_seconds: float = 10.0
    malware_scan_fail_open: bool = False
    # ADR-216: when true (the production compose sets it), production refuses to start without
    # a scanner host or with the scan fail-open, so uploads are never silently unscanned.
    malware_scan_required: bool = False

    # Tier 1 / ADR-053: pluggable attachment storage backend. "local" (the
    # default, unchanged dev/test behavior) writes under attachments_dir;
    # "s3" targets AWS S3 or any S3-compatible endpoint (MinIO, DO Spaces)
    # via s3_endpoint_url.
    storage_backend: str = "local"
    s3_bucket: str = ""
    s3_region: str = "us-east-1"
    s3_endpoint_url: str = ""
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""

    # Tier 1 / ADR-053: tenant user-invite token lifetime.
    user_invite_ttl_hours: int = 72

    # Tier 1 / ADR-053: DB-backed background job queue (no Redis/Celery in
    # the approved stack -- see ADR-053). The worker polls for queued jobs
    # at this interval when none are available.
    worker_poll_interval_seconds: float = 2.0

    # Tier 4 / ADR-054: only trust X-Forwarded-For for IP-allowlist
    # enforcement (PV-11.3) when a reverse proxy is actually in front of
    # the app (Tier 0's deploy/nginx/reverse-proxy.conf) -- a client can
    # set this header itself, so blindly trusting it with no proxy in
    # front would let anyone spoof their way past an allowlist. False by
    # default (dev/test, no proxy): the raw connection IP is used instead.
    trust_proxy_headers: bool = False
    # Number of proxies in front of the app that each append to X-Forwarded-For.
    # The client IP is the entry that many places from the right. 1 = a single
    # proxy (e.g. only the `web` container); the shipped docker-compose.prod.yml
    # has two (edge `proxy` -> `web`), so it sets 2.
    trusted_proxy_count: int = 1

    @property
    def sentry_enabled(self) -> bool:
        return bool(self.sentry_dsn)


_DEV_DATABASE_URL = "postgresql+psycopg://qtesthub:qtesthub@localhost:5432/qtesthub"
_DEV_IDENTIFY_DATABASE_URL = (
    "postgresql+psycopg://qtesthub_identify:qtesthub_identify@localhost:5432/qtesthub"
)
_DEV_CORS_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


class InsecureProductionConfigError(RuntimeError):
    """Raised at startup, not request time -- a misconfigured production
    deployment must fail to boot rather than silently run insecurely."""


def validate_for_production(settings: Settings) -> None:
    """Deployment-hardening pass: the many ``${VAR:?...}`` guards in
    docker-compose.prod.yml already refuse to start a container with an
    unset required variable, but that only helps when this exact compose
    file is used. This is the same check at the application layer, so an
    operator running the image any other way (a different orchestrator,
    bare `uvicorn`, a forgotten override) still can't boot an insecure
    production instance. Skipped only when ENVIRONMENT is development/test -- dev/test
    must never trip this.
    """
    # Fail closed: only the explicit local environments skip the checks, so a
    # typo or alias such as "prod" or "staging" is validated like production.
    if settings.environment.strip().lower() in {"development", "test"}:
        return

    problems: list[str] = []

    # Simulated MFA delivery returns the one-time code directly in the
    # /auth/login response body (ADR-011) -- exactly what "simulated" is
    # for in dev/test. Left on in production, every login response would
    # hand the attacker the MFA code needed to complete it.
    if settings.mfa_delivery_mode == "simulated":
        problems.append(
            "MFA_DELIVERY_MODE=simulated returns one-time codes directly in API "
            "responses -- set MFA_DELIVERY_MODE=real and configure SMTP_* for production."
        )

    # Real delivery with no SMTP host would fail every MFA email at login time.
    if settings.mfa_delivery_mode == "real" and not settings.smtp_host.strip():
        problems.append(
            "MFA_DELIVERY_MODE=real requires SMTP_HOST to be set -- without it no "
            "MFA code can be delivered and nobody can sign in."
        )

    # Simulated email returns the email-verification and invite tokens in the
    # signup and invite responses, so anyone could verify an address they do not own.
    if settings.notification_email_delivery_mode != "real":
        problems.append(
            "NOTIFICATION_EMAIL_DELIVERY_MODE must be real in production -- simulated "
            "returns verification and invite tokens in API responses; configure SMTP_*."
        )
    elif not settings.smtp_host.strip():
        problems.append(
            "NOTIFICATION_EMAIL_DELIVERY_MODE=real requires SMTP_HOST to be set -- without "
            "it no verification, invite or recovery email can be delivered."
        )

    if settings.database_url == _DEV_DATABASE_URL:
        problems.append(
            "DATABASE_URL is still the insecure local-dev default "
            "(qtesthub:qtesthub@localhost) -- set a real DATABASE_URL."
        )

    if settings.identify_database_url == _DEV_IDENTIFY_DATABASE_URL:
        problems.append(
            "IDENTIFY_DATABASE_URL is still the insecure local-dev default "
            "(qtesthub_identify:qtesthub_identify@localhost) -- this role has "
            "BYPASSRLS, so a weak/default password here is a real credential "
            "exposure -- set a real IDENTIFY_DATABASE_URL."
        )

    if not settings.cors_allow_origins or set(settings.cors_allow_origins) <= set(
        _DEV_CORS_ORIGINS
    ):
        problems.append(
            "CORS_ALLOW_ORIGINS is unset or still the local-dev default "
            "(http://localhost:5173) -- set it to your real frontend origin(s)."
        )
    if "*" in settings.cors_allow_origins:
        problems.append(
            "CORS_ALLOW_ORIGINS includes '*', which is rejected by browsers anyway when "
            "credentials are allowed and would be unsafe even if it weren't -- "
            "list explicit origins."
        )

    # ADR-074: platform-admin TOTP secrets are encrypted at rest with the
    # same Fernet key as AI credentials. An empty/invalid key would make
    # every platform sign-in fail at runtime -- refuse to boot instead.
    if not settings.ai_credential_encryption_key:
        problems.append(
            "AI_CREDENTIAL_ENCRYPTION_KEY is unset -- it also encrypts platform-admin "
            "MFA secrets (ADR-074); generate one with Fernet.generate_key()."
        )
    else:
        # ADR-084: the value may be a comma-separated rotation list (first key
        # encrypts, all decrypt). Every entry must be a valid key; the message
        # names the position only, never a key value.
        from app.core.crypto import CredentialEncryptionError, parse_keys

        try:
            parse_keys(settings.ai_credential_encryption_key)
        except CredentialEncryptionError as exc:
            problems.append(f"{exc} -- it also encrypts platform-admin MFA secrets.")

    # ADR-085: the checkpoint signing key is the real tamper protection for the
    # audit chains, so it must be set, long, and not reused from another secret.
    key = settings.audit_checkpoint_hmac_key
    if not key:
        problems.append(
            "AUDIT_CHECKPOINT_HMAC_KEY is unset -- it signs audit-chain checkpoints "
            '(ADR-085); generate one with `python -c "import secrets; '
            'print(secrets.token_urlsafe(48))"`.'
        )
    elif len(key) < 32:
        problems.append("AUDIT_CHECKPOINT_HMAC_KEY must be at least 32 characters (ADR-085).")
    else:
        other_secrets = [
            *settings.ai_credential_encryption_key.split(","),
            settings.smtp_password,
            settings.s3_secret_access_key,
        ]
        reused = any(s and s.strip() == key for s in other_secrets) or any(
            key in url
            for url in (
                settings.database_url,
                settings.identify_database_url,
                settings.migration_database_url or "",
            )
        )
        if reused:
            problems.append(
                "AUDIT_CHECKPOINT_HMAC_KEY must differ from every other secret "
                "(encryption key, SMTP/S3 credentials, database passwords) (ADR-085)."
            )

    if settings.auth_rate_limit_multiplier != 1:
        problems.append(
            "AUTH_RATE_LIMIT_MULTIPLIER must be 1 in production -- it loosens the "
            "sign-in and MFA rate limits and exists only for dev/e2e stacks."
        )

    # ADR-083: a zero/negative idle window would lock everyone out, an absurd one
    # (> 24 h, i.e. longer than a day) makes the idle timeout meaningless. Same
    # bounds for the step-up window.
    if not 1 <= settings.platform_session_idle_minutes <= 1440:
        problems.append(
            "PLATFORM_SESSION_IDLE_MINUTES must be between 1 and 1440 -- it is the "
            "Platform Admin idle timeout (ADR-083)."
        )
    if not 1 <= settings.platform_step_up_minutes <= 1440:
        problems.append(
            "PLATFORM_STEP_UP_MINUTES must be between 1 and 1440 -- it is how long a "
            "TOTP step-up stays valid for sensitive Platform Admin actions (ADR-083)."
        )

    if settings.malware_scan_required:
        if not settings.malware_scan_host.strip():
            problems.append(
                "MALWARE_SCAN_HOST must be set when MALWARE_SCAN_REQUIRED is true -- uploads "
                "would otherwise go unscanned (ADR-216)."
            )
        if settings.malware_scan_fail_open:
            problems.append(
                "MALWARE_SCAN_FAIL_OPEN must be false when MALWARE_SCAN_REQUIRED is true -- "
                "a scanner outage would let infected files through (ADR-216)."
            )

    if problems:
        raise InsecureProductionConfigError(
            "Refusing to start with ENVIRONMENT=production and insecure configuration:\n"
            + "\n".join(f"  - {p}" for p in problems)
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
