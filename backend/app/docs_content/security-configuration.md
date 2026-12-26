# Q-Vera — Security Configuration

What's enforced, where, and why — for whoever needs to answer "is this
secure enough to deploy" without re-reading the whole codebase.

## 1. Session security

- **Cookie flags**: `HttpOnly` (always), `SameSite=Lax` (always), `Secure`
  (whenever `ENVIRONMENT != "development"` — i.e. always in a real
  deployment). See `backend/app/core/auth.py::set_session_cookie`.
- **No signed-JWT secret to manage**: sessions are DB-backed opaque tokens
  (a `sessions` table row; the cookie value is a random 256-bit secret and only
  its SHA-256 is stored, ADR-225; looked up on every request) rather than a self-contained signed token — there is no
  server-side signing key whose compromise would forge arbitrary sessions.
- **Expiration**: an idle timeout (`SESSION_TTL_MINUTES`, default 60 (1 hour; it was
  24 hours before ADR-225) — a session not seen for this long is revoked on its next use) and an absolute
  ceiling (`SESSION_ABSOLUTE_TTL_HOURS`, default 24, set once MFA succeeds).
- **Secure logout**: `POST /auth/logout` sets `revoked_at` on the session row
  server-side (not just clearing the cookie client-side) — a captured,
  already-logged-out cookie can never be replayed.
- **Session rotation after privilege elevation** (deployment-hardening pass):
  the session identifier issued at login (pre-MFA) is **not** the same one
  used after MFA succeeds — `verify_mfa` mints a new session row and revokes
  the pre-MFA one, rather than flipping a flag on the same row. This is a
  standard session-fixation mitigation: a lower-trust, pre-authentication
  identifier can never be replayed to reach an authenticated state, even if
  it was captured (e.g. over a compromised network before TLS was in place,
  or via a shared/logged terminal) during the brief pre-MFA window. See
  `backend/tests/test_auth_flow.py::test_mfa_verification_rotates_session_id`.
- **CSRF**: not separately mitigated with a generic CSRF token, by design —
  every mutating endpoint requires a valid, non-forgeable session cookie AND
  is only reachable via this app's own JSON API (`Content-Type:
  application/json` bodies, not classic HTML form submissions), and the
  cookie is `SameSite=Lax`, which already blocks the cross-site form-POST
  pattern CSRF tokens exist to stop. Revisit if a future feature starts
  accepting `application/x-www-form-urlencoded` bodies, which would reopen
  the attack surface `SameSite=Lax` + JSON-only currently closes.
- **Platform Administration is a separate plane** (ADR-008): HTTP Basic
  against `platform_admins`, not the session mechanism above. See §3.

## 2. Rate limiting

| Scope | Limit | Where |
|---|---|---|
| `POST /auth/login` | 10/minute per IP | `app/api/auth.py` |
| `POST /auth/mfa/verify` | 10/minute per IP | `app/api/auth.py` |
| `POST /users/invite/{token}/accept` | 10/minute per IP | `app/api/users.py` |
| CSV import (`POST /test-cases/import`) | 10/minute per IP | `app/api/csv_import.py` |
| Attachment upload (3 routes) | 30/minute per IP | `app/api/attachments.py` |
| All platform routes | 60/minute per IP | `app/core/platform_auth.py` (applied at the shared `require_platform_admin` dependency, so it runs before any route body) |
| **Everything else** (deployment-hardening pass) | **300/minute per IP** | `app/core/rate_limit.py`'s `Limiter(default_limits=["300/minute"])`, applied by `SlowAPIMiddleware` to any route without its own specific limit |

Sign-in, MFA, signup, forgot/reset/verify/resend, invite accept, lead capture and
the Platform Admin sign-in endpoints use `auth_limiter`, which counts in
Postgres (`rate_limit_counters`, ADR-216), so the limit holds across all workers
and replicas. If the table is unreachable the request is allowed and the error
is logged. The 300/minute backstop and the per-route limits for imports,
uploads and the like are still counted in memory, per worker.

**Account recovery (ADR-216).** `POST /auth/forgot-password` answers the same
for every address and emails a single-use link (30 minutes, 5/minute per IP);
only the SHA-256 of the secret is stored. `POST /auth/reset-password` ends every
session of that user. An Admin reset marks the account `must_change_password`:
until the user chooses a new password the API answers 403
`password_change_required` to everything except change-password, me and logout.
A self-service signup must confirm its email address before the first Admin can
sign in (`SIGNUP_REQUIRE_EMAIL_VERIFICATION`, default on). Set `APP_BASE_URL` so
the links in these emails are absolute. `/auth/identify` no longer exists:
`/auth/login` names an organization only after the password was right.

Keyed by the resolved client IP (ADR-212: `app/core/client_ip.py`, the same
resolver as the IP allowlist, so each real client has its own bucket behind the
proxies), in-memory storage — there is no
Redis/cache layer in the approved stack (see `app/core/rate_limit.py`'s own
note). This means limits are per-process: scaling `api` horizontally to N
replicas multiplies the effective ceiling by N. Revisit with a shared
store if that becomes a real concern at your deployment's scale.

### 2a. Client IP, account lockout, CSRF (ADR-212)

- **Client IP.** `X-Forwarded-For` is honoured only with
  `TRUST_PROXY_HEADERS=true`, and the client is the entry `TRUSTED_PROXY_COUNT`
  places from the right (the shipped compose file: 2, edge proxy then `web`).
  The edge nginx overwrites the header. A client-supplied value on the left is
  never used. See section 7a of `docs/PRODUCTION_DEPLOYMENT_GUIDE.md`.
- **Per-account lockout.** 5 wrong passwords lock a tenant user for 15 minutes
  (`LOGIN_MAX_FAILED_ATTEMPTS`, `LOGIN_LOCKOUT_MINUTES`), on top of the per-IP
  limit. The response is the generic login error, and an unknown email costs
  the same hashing time. Locking is audited (`auth.account_locked`) and logged
  as `security_event=account_locked`.
- **CSRF.** The `SameSite=Lax` session cookie is backed by an `Origin` check on
  every state-changing tenant request: an `Origin` outside `CORS_ALLOW_ORIGINS`
  gets 403. Clients that send no `Origin` (scripts, CI) are unaffected.
- **Service tokens.** `<id>.<secret>` format, one hash check per request,
  90-day expiry by default, refused for a tenant that is not approved.
- **Privilege escalation.** A user can only grant or act on roles whose
  permissions they hold themselves; role changes and deactivation revoke
  sessions.

## 3. Platform Administration hardening (ADR-052)

- **Lockout**: 5 consecutive failed logins locks the account for 15 minutes
  (`PLATFORM_ADMIN_MAX_FAILED_LOGINS`/`PLATFORM_ADMIN_LOCKOUT_MINUTES`).
- **Audit attribution**: every tenant-create/status-change action records
  which platform admin performed it.
- **A full session+MFA replacement of this HTTP Basic plane was deliberately
  deferred** (ADR-052) — disproportionate given the test/frontend blast
  radius it would require. Treat platform admin credentials with
  password-manager-grade care until that follow-up phase happens.

## 4. CORS

`CORS_ALLOW_ORIGINS` (a JSON array of exact origins) — never a wildcard in
production; `validate_for_production` (§6) refuses to start if it's left at
`*` or the local-dev default when `ENVIRONMENT=production`.

## 5. Security headers

Set at the nginx layer (both `frontend/nginx.conf` and
`deploy/nginx/reverse-proxy.conf`, deployment-hardening pass):
`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
`Referrer-Policy: strict-origin-when-cross-origin`, and (edge proxy only,
once HTTPS is actually in place) `Strict-Transport-Security`. Request size
is capped at 20MB (above the 10MB application-level attachment limit, so a
legitimate upload is never cut off at the proxy layer) and proxy timeouts are
set explicitly rather than left at nginx's defaults.

## 6. Startup configuration validation (deployment-hardening pass)

`app/core/config.py::validate_for_production`, called at import time in
`app/main.py`, refuses to start (for any `ENVIRONMENT` other than `development` and `test`,
so `prod` or `staging` are checked too, ADR-212) with any of:
simulated MFA delivery (would leak one-time codes in API responses), the
hardcoded dev database URL, or an unset/wildcard/dev-default CORS origin
list. See `backend/tests/test_production_config_validation.py`.

## 7. Security-event logging (deployment-hardening pass)

In addition to the generic per-request access log line, these emit a
distinct `security_event=...` JSON log line: failed tenant login, MFA
lockout, platform-admin login failure/lockout, IP-allowlist rejection, and
any rate-limit trip. None of these ever include a password, MFA code, or
token value. Grep your log aggregator for `security_event` to build an
alert on repeated auth failures.

## 8. What was verified by running the existing test suite, not re-audited from scratch

Input validation, authorization enforcement (permission checks per route),
tenant isolation (row-level security + the application-level checks on top
of it), password hashing (bcrypt via `passlib`, see
`app/core/security.py`), and file-upload validation (size/type limits) are
all extensively covered by this project's existing design and five prior
tiers of work. This pass ran `tests/test_security_hardening.py` and
`tests/test_rls_isolation.py` to confirm they still pass rather than
re-deriving their findings — see the verification results in this pass's
final report for the actual run output.

## 8a. Backup protection (ADR-215)

Backups hold every tenant's data, so they are protected like the database: set
`BACKUP_ENCRYPTION_PASSPHRASE` and each file is AES-256 encrypted (PBKDF2, 200 000 iterations) before it
is stored or uploaded, files are created `umask 077`, and the S3 bucket should be private with versioning
and a lifecycle rule. Store the passphrase in your secrets manager, never in the bucket; losing it makes
backups unrecoverable. The scripts warn when encryption or the off-box copy is not configured.

## 9. Known, disclosed gaps (not fixed in this pass, by design)

- **IP allowlist self-lockout risk** (Tier 4): a tenant admin who excludes
  their own network from the allowlist is locked out with no *tenant-side*
  in-app recovery. **A platform-admin recovery path now exists**
  (gap-closure pass, ADR-057): `POST /platform/tenants/{id}/clear-ip-
  allowlist`, audit-logged, documented as the procedure in
  `docs/ADMINISTRATOR_GUIDE.md` §1.3/§2.2.
- **Closed by ADR-216** (formerly GAP-102): forced password change after an
  admin reset, mandatory malware scanning in production (the `clamav` service),
  rate-limit storage shared across workers, email verification at signup, an
  emailed forgot-password flow, and the `/auth/identify` disclosure. What is
  still open is in `docs/KNOWN_GAPS.md` (GAP-106).
- **No real TLS certificate** exists in this environment — HTTPS
  configuration is structurally valid but untested against a real browser.
