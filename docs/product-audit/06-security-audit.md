# 06 · Security and multi-tenant review

**Stage 1, static review only.** Code and configuration were read; nothing was run, no database was touched, no `.env` contents were read, and **no test results back any statement here**. Spot-verified during synthesis: C7 (stale `auth/identify` entry in `tests/test_route_permissions.py:30`), C3 (`notification_email_delivery_mode` defaults to `"simulated"`, `config.py:153`), C5 (`MIGRATION_DATABASE_URL` present in `docker-compose.prod.yml`). The rest are reviewer findings with file references for re-checking.

**Not reached:** body of `platform_service`, most of the repository/allocation module, `report_schedule_service`, per-table RLS policy text in each migration (relied on the schema test, not executed). Authorization sampling was targeted, not exhaustive.

## Summary
No P0 or P1 findings. Five P2 and several P3 confirmed; most are deployment fail-open and audit-coverage gaps rather than exploitable holes in the running code paths.

## Confirmed
| ID | Sev | Finding | Where | Fix |
|---|---|---|---|---|
| C1 | P2 | **No audit event for tenant-wide export or CSV/XLSX exports.** The largest exfiltration path (ZIP of all tenant tables, `tenant.settings.manage`) is outside the audit chain. | `export_service.py` (`request_export`, `get_export_download`), `api/export.py`, `defect_export_service.py`, `api/csv_import.py`, `api/defects.py` | Record `tenant.export_requested/downloaded` and export events; add to `SENSITIVE_ACTIONS` |
| C2 | P2 | **@mentions leak comment text** to tenant users with no project access: recipients are validated by tenant only, and the full body is stored as a notification and emailed. | `comment_service.py:55-110` | Drop/ignore mentioned users failing `authorize_owner_access`, or send a body-less notice |
| C3 | P2 | **Production validator does not cover notification email mode.** With `ENVIRONMENT=production` and mode left `simulated`, `/auth/signup` and invite endpoints return verification/invite tokens in JSON, bypassing the email-verification gate. Prod compose defaults to `real`, so it needs a non-compose or edited deploy. | `core/config.py` `validate_for_production`; `api/auth.py:56-62`; `user_invite_service.py:~117` | Require `real` and an SMTP host in production |
| C4 | P2 | **`ENVIRONMENT` defaults to `development`**, and the guard is skipped for `development`/`test`. A typo or omission yields `debug_code` MFA codes in `/auth/login`, non-Secure cookies, no HSTS, and `/docs` enabled. | `config.py:7-9,~150`; `main.py:118`; `core/auth.py:347`; `api/auth.py:157` | Default to production or require it explicitly; return `debug_code` only when `environment == development` |
| C5 | P2 | **The `api` container receives the DB owner credentials** (`MIGRATION_DATABASE_URL`); runtime never reads it (only `scripts/*`). An RCE or env disclosure yields the Postgres superuser, defeating RLS and append-only audit. | `docker-compose.prod.yml` (`api.environment`) | Keep migration/role passwords on `migrate` only |
| C6 | P3 | Invite token (bearer credential) appears in access logs: `POST /users/invite/{token}/accept`; nginx logs it too. | `main.py` `log_requests` | Token in body, or redact in both layers |
| C7 | P3 | **Route-permission guard test is out of sync**: `PUBLIC_ROUTES` lists `POST /auth/identify` (gone) and omits `forgot-password`, `reset-password`, `verify-email`, `resend-verification`; set-equality test should fail at HEAD. The "open routes" control is red or unenforced. | `tests/test_route_permissions.py` | Update the list; make CI block on it |
| C8 | P3 | Logo upload accepts SVG with no sanitisation, client-supplied MIME, no magic-byte check, no malware scan; served inline to all signed-in users. Mitigated by API CSP + `nosniff`. | `settings_service.py:210-253`; `api/settings.py:106-130` | Reject or sanitise SVG; magic-byte + `scan_upload` |
| C9 | P3 | SMTP STARTTLS without certificate verification (MFA codes, reset and invite links exposed to on-path attacker). | `core/mfa.py:45`, `notification_service.py:54`, `user_invite_service.py:62`, `report_schedule_service.py:124` | `ssl.create_default_context()` |
| C10 | P3 | Tenant session id is the plaintext UUID stored in `sessions` and listed back; idle TTL (1440 min) equals absolute TTL (24 h); no UA/IP binding (platform plane has all three). `sessions` has no RLS by design (ADR-015). | `models/identity.Session`, `core/auth.py` | Store a hash of a random token; 30–60 min idle window; optional UA binding |
| C11 | P3 | Erasure leaves raw email in audit metadata (`user.created/invited/invite_accepted`); failed logins logged, not audited; `data_region` is a label only (no enforcement). | `user_erasure_service.py`, `auth_service.py` | Pseudonymise audit PII; state residency limits |
| C12 | P3 | Smaller: no password max length and up to 5 hashes per login fan-out; comment body uncapped and emailed; lockout enables targeted DoS (accepted trade-off); tenant MFA is emailed 6-digit code only (no TOTP) and one Fernet key encrypts AI credentials and platform TOTP secrets; `project_members` and `role_permissions` lack `tenant_id`/RLS; attachment `mime_type` is client-supplied (neutralised by `attachment` disposition + `nosniff`); testers get 403 not 404 on unassigned records, leaking existence within the tenant; last-admin check not race-safe. | various | Cap lengths; derive MIME from allow-list; return 404 |

## Suspected (need runtime or deeper confirmation)
| ID | Sev | Finding |
|---|---|---|
| S1 | P2 | ReportLab markup injection in the PDF compliance report: tenant name, officer name/email and section names go into `Paragraph(...)` unescaped (`core/pdf_report.py:79,87,122`). A project named `<b>` could crash report generation; worst case depends on ReportLab trusted-host/scheme config. Escape with `xml.sax.saxutils.escape`. |
| S2 | P2 | Dependency age: `fastapi==0.115.6` caps Starlette below 0.42; no lockfile/hash pinning for the transitive set; base images tag-pinned only. CI runs `pip-audit`/`npm audit` (`ci.yml:116-128`) — check its output. |
| S3 | P3 | `sanitize_markdown` regex `<\s*(script|style)\b[^>]*>.*?<\s*/\s*\1\s*>` with `re.S` may be quadratic on many unclosed `<script>` tags; 20 MB body cap on unbounded text fields. |
| S4 | P3 | General limiter (300/min) is in memory per worker (~4× with 4 workers); `auth_limiter` is in Postgres but `swallow_errors=True`, failing open if the table is unreachable (documented as deliberate). |
| S5 | P3 | `POST /ai/assistant/query` requires only sign-in; any role including testers can spend tenant AI quota. Gate by permission. |
| S6 | P3 | Prod compose lacks `read_only`, `cap_drop`, `no-new-privileges`; api/worker start as root before `su`; internal Postgres connection unencrypted; edge nginx has no `limit_req`/`client_body_timeout`. |

## Controls verified in place
**Authentication & sessions:** Argon2 hashing with dummy hash for unknown users; 12-char minimum with complexity; lockout (5 failures/15 min) with audit; tenants not revealed before the password is correct; MFA code hashed, 3-attempt cap, row-locked, session id rotated on verification; HttpOnly SameSite cookies, Secure outside development, no tokens in localStorage; single-use hashed recovery links with session revocation; admin reset forces change; deactivation/role change revokes sessions; service tokens hashed, scoped, expiring, tenant-bound; platform plane with hashed session token, UA binding, TOTP, step-up, lockouts.
**Authorization:** route-permission snapshot plus project-parameter completeness tests (C7 aside); project role overrides with 403 on conflicts; `ensure_actor_outranks`; sampled services (test cases, defects, run cases, requirements, tasks, attachments, comments, saved views, notifications, jobs, report-builder reports) apply tenant and project checks; bulk update checks per item.
**Tenant isolation:** forced RLS with a tenant key on every tenant table except four documented exceptions; schema test checks the app role; transaction-local `set_config` re-asserted after commits (fails closed); BYPASSRLS identify engine used only for tenant discovery/recovery SELECTs; worker uses the app role; platform GUC set only in `global_library_service`.
**Injection/XSS/CSRF/CORS:** all `text()` SQL parameterised (two f-strings interpolate fixed table names); no `dangerouslySetInnerHTML`; react-markdown without raw HTML, restricted link schemes; Mermaid `securityLevel: strict`; CSV/XLSX formula-injection guards; import rejects workbook formulas with zip-bomb cap; SameSite + Origin allow-list; explicit CORS origins.
**Uploads:** extension allow-list (no SVG/HTML/executables), magic-byte and text checks, 10 MB limit, quotas, ClamAV fail-closed in prod, sanitised storage keys, `Content-Disposition: attachment`, `nosniff`.
**Headers/errors/logging:** nosniff, DENY, `default-src 'none'` API CSP, no-referrer, COOP/CORP, `no-store`, HSTS outside development; generic 500; DB errors not echoed; emails masked in logs; PII masked in responses with audited reveal; audit log append-only, hash-chained with HMAC checkpoints, 150+ actions.
**Network/infra:** no SSRF surface (only a fixed Gemini URL; CI inbound only); production validator checks DB URL, CORS, Fernet key, audit HMAC key, malware scan; proxy overwrites `X-Forwarded-For`; TLS 1.2+, HSTS, strict SPA CSP; DB not exposed in prod; `.env` gitignored and never in history.

## Priority order
1. C5, C3, C4 (small config/code changes; deployment fail-open and secret exposure).
2. C1, C2 (audit gap, mention leak).
3. C7 (restore the guard test first), C9, C10.
4. S1, S2, then P3 items.

Nothing in the UX roadmap (doc 07) weakens any control above; Stage 2 changes that touch permissions (F1, project-scoped UI gating) are UI-only and leave server enforcement untouched.
