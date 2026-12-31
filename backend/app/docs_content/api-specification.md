# API Specification — Planning-Phase Inventory

Scope note: this is the endpoint inventory agreed at planning time to validate module boundaries and the DB schema against real access patterns. Exact request/response bodies are finalized per-phase (in step with Pydantic schemas) and reflected here as each module is implemented — this file is a living document, not a frozen contract.

## Conventions
- Base path: `/api/v1`.
- Auth: HTTP-only session cookie, set by `/auth/login` after MFA verification.
- Response envelope: `{ "data": ..., "error": null }` on success, `{ "data": null, "error": { "code": "...", "message": "..." } }` on failure. No fake/mocked success responses (engineering principle).
- Malformed ids (path, query or body) are a `422` with `{ "data": null, "error": { "code": "validation_error", "message": "..." } }` (request validation errors use the same envelope as every other error, ADR-088); a value the database rejects is `422` with code `invalid_value`. A well-formed id that does not exist or belongs to another tenant stays `404`. Never `5xx`.
- All list endpoints are tenant-scoped automatically via session context; `tenant_id` is never a request parameter.
- Pagination: `?page=&page_size=` on all list endpoints, `{ "items": [...], "total": N }` under `data`. Test cases, defects (with `page_size`) and audit logs also accept an optional `cursor` (empty = first page) for keyset paging: the response adds `next_cursor` (body; `X-Next-Cursor` header for the audit list), `page`/`offset` are ignored, and `include_total=false` skips the count (`total = -1`) (ADR-113).
- Per-record lists without paging (comments, attachments, and the history of a test case, defect, requirement or task) return the newest `limit` rows, 500 by default, `limit` from 1 to 2,000 (422 outside that). Comments and histories are still listed oldest first, attachments newest first; the plain array under `data` is unchanged.
- Security headers (ADR-184): every response carries `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, COOP/CORP and a `default-src 'none'` CSP; `/api/*` responses are `Cache-Control: no-store`; HSTS outside development. Swagger/OpenAPI (`/docs`, `/redoc`, `/openapi.json`) exist only in development. CORS allows `GET POST PUT PATCH DELETE OPTIONS` and the headers `Content-Type, Accept, Authorization, Idempotency-Key, X-Request-ID`.
- PII masking (ADR-184): in authenticated JSON responses, fields named `email`, `*_email`, `recipient_emails`, `phone`, `mobile` (and variants) are masked (`a***@example.com`) unless they belong to the caller's own record or the caller is an Admin or holds `user.manage`.

## Operational endpoints (no auth, no tenant context)
| Method | Path | Purpose |
|---|---|---|
| GET | /health | Liveness only — always returns `{"status":"ok"}` if the process is up. |
| GET | /ops/metrics | Prometheus scrape target (request counts and latency by route template, requests in flight, database pool). 404 unless `METRICS_TOKEN` is set, then `Authorization: Bearer <token>` is required; the reverse proxies refuse the path (ADR-223). Not in the OpenAPI schema. |
| GET | /ready | Readiness — does a real `SELECT 1` against the database; 503 if unreachable (SAAS-GAP-16). Used by the `api` service's Docker healthcheck. |

## Platform Administration (no tenant context)

Step-up (ADR-083): the routes marked *Step-up required* answer **403** with error code `step_up_required` unless a TOTP or recovery code was verified on the session within `PLATFORM_STEP_UP_MINUTES` (completing MFA at sign-in counts); call `POST /platform/auth/step-up`, then repeat the request.

Authentication (ADR-074, supersedes HTTP Basic): sign in through `/platform/auth/*` (password, then authenticator code or recovery code). Every route below requires a fully authenticated (`mfa_verified`) session carried in the `qth_platform_session` HttpOnly, SameSite=Strict cookie (`Path=/api/v1/platform`); an `Authorization: Basic` header is rejected with 401. State-changing requests carrying a browser `Origin` outside `CORS_ALLOW_ORIGINS` get 403.
| Method | Path | Purpose | Role |
|---|---|---|---|
| POST | /platform/auth/login | Password step: `{email, password}` → sets the pre-MFA `qth_platform_session` cookie (stage `password_ok`, 10 min, grants no API access). Rate limited 10/min/IP; 5 wrong passwords lock the account 15 min (ADR-074) | public |
| GET | /platform/auth/me | Current platform session: `{email, stage, mfa_enrolled, recovery_codes_remaining, step_up_expires_at}` (`step_up_expires_at` is null when a step-up is needed); 401 when signed out/expired (an idle session answers 401 with code `session_idle_expired`; a User-Agent or, when enabled, IP change revokes the session with a generic 401, ADR-083) | platform session (any stage) |
| POST | /platform/auth/mfa/enroll/start | First-time setup: body `{enrolment_code}` (the one-time code issued with the account, ADR-080); returns a *pending* `{secret, otpauth_uri, issuer, account}`. Wrong/expired/absent code -> 401 `Invalid or expired enrolment code` (counted towards the MFA lockout, code not consumed); 409 once MFA is enabled | platform session (`password_ok`) |
| POST | /platform/auth/mfa/enroll/verify | `{code, enrolment_code}` re-checks the enrolment code, confirms the first authenticator code, consumes the enrolment code, enables MFA, returns the 10 single-use `recovery_codes` **once** and rotates to a fully authenticated session | platform session (`password_ok`) |
| POST | /platform/auth/mfa/verify | `{code}` (6-digit TOTP) **or** `{recovery_code}` (consumed) → fully authenticated session (token rotated). 5 wrong codes lock the account 15 min and revoke its sessions | platform session (`password_ok`, enrolled) |
| POST | /platform/auth/step-up | ADR-083: `{code}` (current TOTP, replay-protected) **or** `{recovery_code}`; stamps the session's `step_up_at` and returns `{step_up_expires_at}` (valid `PLATFORM_STEP_UP_MINUTES`, default 5). A wrong code counts toward the MFA lockout (generic 401; five failures lock the account and revoke every session). Audited `step_up_ok` / `step_up_failed`. Rate limited 10/min/IP | platform session (`mfa_verified`) |
| GET | /platform/auth/sessions | ADR-083: the caller's own live sessions: `[{id, created_at, last_seen_at, ip_address, user_agent (truncated), current}]`. Never a token or token hash | platform session (`mfa_verified`) |
| DELETE | /platform/auth/sessions/{id} | ADR-083: sign out one of YOUR sessions; returns `{revoked, current}` (revoking the current one clears the cookie). Another admin's, an unknown or an already revoked id is 404. Audited `session_revoked` | platform session (`mfa_verified`) |
| POST | /platform/auth/logout | Revokes the session and clears the cookie | any |
| POST | /platform/auth/password/change | Self-service: `{current_password, new_password, code}` **or** `{..., recovery_code}`. Needs the current password and a fresh (replay-protected) authenticator code or unused recovery code; new password follows the platform policy (422) and must differ from the current one (422). Revokes the admin's OTHER sessions and keeps this one. Wrong current password counts toward the 5-strikes/15-min lockout, wrong code toward the MFA lockout (generic 401). Rate limited 5/min/IP (ADR-081) | platform session (`mfa_verified`) |
| POST | /platform/auth/password/reset | Complete an admin-issued reset: `{email, reset_code, new_password, code \| recovery_code}` (the authenticator factor is needed when MFA is enabled). Success sets the password, consumes the code and revokes sessions (it does not sign in). Wrong/expired code or unknown email -> generic 401 `Invalid or expired reset code`, counted toward the lockout, the code is not burned. Rate limited 10/min/IP (ADR-081) | public |
| POST | /platform/tenants | Create tenant + first Admin user (ADR-008); every new tenant is seeded with a default Trial subscription (ADR-053); optional `primary_domain` (Motor/Health/Travel/Life/Property/Other, else 422; ADR-073) | platform_owner |
| GET | /platform/tenants | List tenants (each includes `primary_domain`, ADR-073) | platform_owner |
| PATCH | /platform/tenants/{id}/status | approve/suspend tenant | platform_owner |
| POST | /platform/admins/{id}/reset-mfa | **Step-up required (ADR-083).** Clear another platform admin's MFA (lost device) and revoke their sessions; they re-enrol at next sign-in using the fresh one-time `enrolment_code` returned **once** in this response (ADR-080). 409 for your own account (ADR-074) | platform_owner |
| POST | /platform/admins/{id}/enrolment-code | **Step-up required (ADR-083).** Issue a new one-time enrolment code for an admin who has not enrolled yet (replaces any earlier code); returns it once as `enrolment_code`. 409 for your own account or an enrolled admin, 404 unknown (ADR-080) | platform_owner |
| POST | /platform/admins | **Step-up required (ADR-083).** Create a platform admin `{email, password}`; returns the one-time enrolment code once (ADR-080) | platform_owner |
| PATCH | /platform/admins/{id} | `{is_active}`. **Deactivating needs a step-up (ADR-083)**; reactivating does not | platform_owner |
| POST | /platform/admins/{id}/password-reset-code | **Step-up required (ADR-083).** Issue a one-time password-reset code for another admin (replaces any earlier one): returns it once as `password_reset_code`, revokes the target's sessions at once and blocks their old password until the code is used (`PLATFORM_PASSWORD_RESET_CODE_TTL_HOURS`, default 24). The list exposes only `password_reset_code_active` / `password_reset_code_expires_at`. 409 for your own account or a deactivated admin, 404 unknown. Rate limited 10/min/IP (ADR-081) | platform_owner |
| GET | /platform/audit-events | Read-only platform audit trail (ADR-082), newest first: `event_type`, `outcome` (`success`\|`failure`), `actor_email` (substring), `page`, `page_size` (max 100). Items carry `id`, `created_at`, `event_type`, `actor_admin_id`, `actor_email`, `target_admin_id`, `ip`, `outcome`, `details` (whitelisted keys only); never any secret, code, hash or token. Platform session required, 401 otherwise. Rate limited 60/min/IP | platform_owner |
| GET | /platform/audit-events/verify | Re-walks the platform audit hash chain, then checks the signed checkpoints; returns `{valid, checked_count, broken_at_id, checkpoints_checked, checkpoint_failure}` (same shape as the tenant verify; `checkpoint_failure` is `null` or `{checkpoint_id, reason}`). Rate limited 10/min/IP (ADR-082, ADR-085) | platform_owner |
| GET | /platform/audit-events/checkpoints | Signed checkpoints of the platform chain, oldest first (ADR-085). Rate limited 30/min/IP | platform_owner |
| POST | /platform/audit-events/checkpoints | Anchors the current platform chain head in a new signed checkpoint. Returns `{created, reason, checkpoint}`; `created=false, reason="no_new_events"` when nothing changed since the last one. 409 if the chain or an earlier checkpoint already fails verification. Platform session required, no step-up. Rate limited 10/min/IP | platform_owner |
| GET | /platform/audit-events/checkpoints/export | The same list as a downloadable JSON document `{scope, exported_at, checkpoints}` to store off-box. Rate limited 10/min/IP | platform_owner |
| GET | /platform/plans | list the subscription-plan catalog (Tier 1, ADR-053) | platform_owner |
| GET | /platform/tenants/{id}/subscription | view a tenant's current subscription | platform_owner |
| PUT | /platform/tenants/{id}/subscription | assign/update a tenant's plan/status/seat count — schema/record-keeping only, no payment gateway (Tier 1, ADR-053) | platform_owner |

## Authentication (FR-AUTH)
| Method | Path | Purpose | Role |
|---|---|---|---|
| POST | /auth/signup | public self-service signup (ADR-064): creates the tenant, its first Admin and a sample project; rate-limited 5/hour per IP; the Admin still signs in through login + MFA, after confirming the emailed link when `SIGNUP_REQUIRE_EMAIL_VERIFICATION` is on (response adds `verification_required`, and `verification_token` only in simulated email delivery; ADR-216). Optional `primary_domain` (Motor/Health/Travel/Life/Property/Other; any other value is a 422) pre-selects the Domain of new projects (BRD FR-AUTH-04, ADR-073) | public (unauthenticated) |
| POST | /auth/login | `{tenant_id?, email, password}` → MFA challenge issued (ADR-017); `tenant_id` is optional (ADR-216): without it the server finds the organizations that accept the password and either continues (one) or returns `{choose_tenant: [{tenant_id, tenant_name}]}` (several; the client repeats the call with the chosen id). An unknown address, wrong password and locked account all give the same 401. 403 `email_not_verified` for an unconfirmed signup admin with the right password; rate-limited 10/min per client IP, counted in Postgres (ADR-030, GAP-16, ADR-216); rejects non-`approved` tenants with 403 (ADR-032) | any |
| POST | /auth/forgot-password | ADR-216: `{email}` → always `{sent: true}`; emails a single-use reset link (30 min) to each active account with that address; 5/min per IP | public |
| POST | /auth/reset-password | `{token, new_password}`; 422 for an invalid, expired or used link, a weak password, or the current password; ends all the user's sessions and clears the lockout and forced-change flag; 10/min per IP | public (link token) |
| POST | /auth/verify-email | `{token}`; 422 for an invalid, expired or used link; 10/min per IP | public (link token) |
| POST | /auth/resend-verification | `{email}` → always `{sent: true}`; new link to each unconfirmed account with that address; 5/min per IP | public |
| POST | /auth/mfa/verify | 6-digit code → session cookie issued; rate-limited 10/min per client IP (ADR-030) | any (interim handshake) |
| POST | /auth/change-password | ADR-212: `{current_password, new_password}`; the current password must be correct and the new one different and strong (422 with `fields` otherwise); signs out the caller's other sessions; audited `user.password_changed`; rate-limited 10/min | authenticated |
| POST | /auth/logout | revoke session | authenticated |
| DELETE | /auth/sessions | ADR-186: sign out every OTHER session of the caller, keep this one; `{revoked: n}`; audited `auth.sessions_revoked_others` | authenticated |
| GET | /auth/me | current user/role/tenant; `must_change_password` is true after an Admin reset, and until the change is made every other endpoint answers 403 `password_change_required` (ADR-216) | authenticated |

**Sign-in and request rules (ADR-212).** `/auth/login` locks the account for 15 minutes after 5 wrong passwords and answers a locked account with the same generic 401. State-changing requests on the tenant session plane return 403 when the `Origin` header is present and not in `CORS_ALLOW_ORIGINS`. The client IP used for rate limits and the IP allowlist is resolved from `X-Forwarded-For` only when the deployment trusts its proxies. A client `X-Request-ID` is echoed only if it matches `[A-Za-z0-9._-]{1,128}`. `/auth/signup` also returns 429 when the global hourly signup cap is reached.

## Service Tokens (ADR-059, ADR-212)
| Method | Path | Purpose | Role |
|---|---|---|---|
| POST | /service-tokens | `{name, scope}`; returns `{token, raw_value}`. `raw_value` is `<token id>.<secret>`, shown once. `token.expires_at` is set 90 days out (`SERVICE_TOKEN_TTL_DAYS`) | `integration.manage` |
| GET | /service-tokens | list (`expires_at` is null for tokens issued before ADR-212) | `integration.manage` |
| DELETE | /service-tokens/{id} | revoke | `integration.manage` |

A service token is refused when it is expired, revoked, out of scope, or its tenant is not `approved`.

## User Management (FR-ADM-001)
| Method | Path | Purpose | Role |
|---|---|---|---|
| GET | /users | list tenant users | admin, manager (ADR-028) |
| POST | /users | provision user | admin |
| PATCH | /users/{id} | edit profile/role | admin |
| DELETE | /users/{id} | deactivate (blocked if last admin); ends the user's sessions. Creating, inviting, editing, promoting and resetting the password of a user are refused (403) when the target role has permissions the caller does not hold (ADR-212) | admin |
| POST | /users/{id}/reset-password | admin-initiated password reset; revokes all of that user's existing sessions (ADR-032) | admin |
| POST | /users/{id}/erase | erase a user's personal data (ADR-086). Body `{dry_run (default true), confirm_email}`. A dry run returns `{dry_run, erased:false, changes, retained, notes}` with per-table counts and changes nothing; a real run (`dry_run=false`) needs `confirm_email` equal to the user's current email (422 otherwise) and anonymises the user in one transaction: name -> "Erased user", email -> `erased-<id>@erased.invalid`, account closed, sessions revoked, notifications removed, invites and report-schedule addresses cleaned, audit event `user.erased` (ids and counts only). 409 for yourself, the last active Admin, or an already-erased user; 404 for an unknown or other-tenant id. Rate-limited. User objects now carry `erased_at`. Replaces the removed `/users/{id}/gdpr-erase` | admin (`user.erase`) |
| GET | /users/me/history | self-service account history (creation, profile/role edits, password resets, own login/MFA events) (ADR-039) | all (scoped to caller's own account) |
| POST | /users/invite | create a single-use, time-limited invite (no `users` row exists until accepted); optional `project_ids` (up to 50, each must exist in the tenant) are joined when the invite is accepted (audited `project.member_added`, reason `invite`); "simulated" email mode returns the token directly (Tier 1, ADR-053) | admin |
| POST | /users/invite/bulk | body `{rows: [{email, name, role, projects?}] (1 to 500), dry_run}`; `projects` is a string of project names separated by `;` or `\|`, matched without regard to case, and a name that matches no project (or more than one) is an error on that row; invites each row on its own and returns `{dry_run, invited, failed, results: [{row, email, status: invited\|ready\|error, message, invite_token}]}`; `developer`/`dev`/`qa` map to tester and `pm` to manager; `dry_run` creates nothing (ADR-181) | admin |
| POST | /users/invite/{token}/accept | public, no auth — sets the invitee's own password and activates the account | any (unauthenticated) |

## Project Management (FR-PROJ)
| Method | Path | Purpose | Role |
|---|---|---|---|
| GET | /projects | list (scoped to assigned for Tester); supports `search`/`domain`/`status`/`priority`/`sort`/`page`/`page_size`, returns `{items, total}` incl. per-project metrics (ADR-033) | all |
| POST | /projects | create; accepts optional `Idempotency-Key` header to dedupe a retried/duplicated request (ADR-040) | admin, manager |
| GET | /projects/{id} | detail. Also `my_access` (audit F1): `{tier, permissions}`, the caller's access tier (`admin` / `manager` / `tester`) and permission codes in force **on this project**, with any project role applied (ADR-143), so the screens show the buttons the server will accept. Only on this endpoint; lists and create/update answers carry null. The server still decides every request | assigned/all per role |
| PATCH | /projects/{id} | update; response includes `version` (incremented per update); optional `expected_version` in the request body enables opt-in optimistic-concurrency (409 on a stale version, ADR-040). `nav_config` (ADR-122) = `{order: [tab keys], hidden: [tab keys]}` or `null` (back to the default tabs): keys must be among `overview, tasks, test-cases, test-runs, defects, reports, planning, team`, no repeats; only `tasks, planning, team` may be hidden (a core tab in `hidden`, or any unknown key, is a 422); a tab missing from `order` is appended in default order. ADR-131: layouts naming former tabs are still accepted and returned in these keys: `test-plans` and `releases` become `planning` (hidden only when both were hidden), and `settings`, `activity` and `requirements` are dropped. Changing it needs the same `project.edit` and assignment as any project edit and is audited as `project.updated`. `GET /projects` and `GET /projects/{id}` return `nav_config` | admin, manager (assigned) |
| DELETE | /projects/{id} | delete (blocked if active runs exist) | admin, manager (assigned) |
| GET | /projects/{id}/releases | the project releases, newest first: `id, project_id, name, release_date, notes, status, created_at`; `status` is `Planned`, `In Progress`, `Released`, `Cancelled` or null (ADR-122) | all (visible project) |
| POST | /projects/{id}/releases | create a release (`name`, optional `release_date`, `notes`, `status`); `/releases/bulk` creates up to 500 | `environment.manage` |
| PATCH | /releases/{id} | edit a release (ADR-122): only the fields sent change (`name` cannot be empty or null; `release_date`, `notes` and `status` accept null to clear); a bad `status` or date is a 422; the release must belong to a project the caller can see (a Tester outside the project gets 404, another tenant 404); audit `release.updated` with the before and after of each changed field | `environment.manage` |
| DELETE | /releases/{id} | delete a release (audit `release.deleted`) | `environment.manage` |
| POST | /projects/{id}/members | assign user | admin, manager |
| DELETE | /projects/{id}/members/{userId} | unassign | admin, manager |

## Requirements Management (AI/SaaS vision roadmap Phase 2, ADR-044, GAP-71)
| Method | Path | Purpose | Role |
|---|---|---|---|
| GET | /projects/{id}/requirements | list, paginated | assigned/all per role |
| POST | /projects/{id}/requirements | create (version 1) in `task_id`, or, without one, in the project's "Unassigned requirements" task (created on first need, ADR-128) | admin, manager (`requirement.manage`) |
| GET | /projects/{id}/requirements/coverage | RTM/coverage report: total/covered requirement counts + percentage; `?summary=true` returns the totals only (`requirements` empty, ADR-126) | assigned/all per role |
| GET | /requirements/{id} | detail incl. linked test cases | assigned/all per role |
| GET | /requirements/{id}/defects | defects raised against, or linked to, a test case that covers the requirement (id, display id, title, status, severity, priority, is_open) | same access as reading the requirement |
| GET | /requirements/{id}/versions | immutable version history, newest first | assigned/all per role |
| PATCH | /requirements/{id} | edit; always forks a new version (no draft/approved workflow) | admin, manager (`requirement.manage`) |
| DELETE | /requirements/{id} | delete (cascades its test-case links) | admin, manager (`requirement.manage`) |
| POST | /requirements/{id}/test-cases | link a test case (must belong to the same project, 409 otherwise) | admin, manager (`requirement.manage`) |
| DELETE | /requirements/{id}/test-cases/{testCaseId} | unlink | admin, manager (`requirement.manage`) |

## AI features and agent platform (ADR-045/046/047/059, ADR-228 local model, ADR-229 agent platform, ADR-230 knowledge and rules, ADR-231 BRD drafts and Domain Expert, ADR-232 insurance validation, ADR-233 defects, approvals and Copilot reports, ADR-234 feedback and analytics)

ADR-229: every AI feature runs in the background. The feature routes answer **202 Accepted** with an execution (`ExecutionOut`); the caller follows `GET /ai/executions/{id}` until `status` is no longer `queued`/`running`, then reads `result`, which has the same shape these routes returned before ADR-229. The same user sending the same request while one is still queued or running gets that execution back with **200** and `reused: true`. A request that cannot succeed (AI off, agent switched off, missing permission, no access to the record, plan quota reached, no earlier requirement version) is refused at once (403/404/409) and nothing is queued.

| Method | Path | Purpose | Role |
|---|---|---|---|
| POST | /requirements/{id}/generate-test-cases | AI Test Architect: up to `max_cases` (1-5 requested, capped at `AI_MAX_CASES_PER_REQUEST`, default 3) **draft** test cases, linked to the requirement, each with preconditions, test data, expected result and the `scenario_type` custom field (ADR-231); each is registered as an AI draft and appears in Reviews. Result `{items: TestCase[], prompt_tokens, completion_tokens, total_tokens, warnings?}` | `record.contribute` + `testcase.create` (project role applies), view access to the requirement |
| POST | /test-cases/{id}/ai-review | AI Test Architect: clarity / missing steps / vague expected results. Result `{suggestions: [{category, message}], ...tokens}`; never changes the test case | `record.contribute`, view access to the test case |
| POST | /requirements/{id}/analyze-change | AI Test Architect: compares the current and previous version and flags linked test cases to re-check. Result `{old_version_number, new_version_number, findings: [{test_case_id, test_case_title, needs_review, reason}], ...tokens}`; 409 when there is no earlier version | `record.contribute`, view access to the requirement |
| POST | /ai/assistant/query | QA Manager Copilot: `{question}` (1-2000 chars), answered from the records the user can see. Result `{answer, ...tokens}`. 20/min | `ai.agent.run` |
| POST | /defects/{id}/ai-suggest-root-cause | AI Defect Intelligence: a possible root cause from the fixed taxonomy. Result `{category, reasoning, next_steps, ...tokens}`; never sets the defect's root cause | `record.contribute`, view access to the defect |
| GET | /ai/agents | the agent catalogue: key, name, category, description, version and label, `enabled`, `pinned`, capabilities (key, name, description, target, output, permissions, tools, `allowed` for the caller) | `ai.agent.run` |
| GET | /ai/agents/{key} | one agent plus purpose, limitations, instructions, shared instructions, recorded versions, `pinned_version_id` | `ai.agent.run` |
| PATCH | /ai/agents/{key} | `{enabled?, pinned_version_id?, unpin?}`: switch the agent off/on for the organization or pin one of its own versions (409 for another agent's version). Audited `ai.agent.settings_changed` | `ai.agent.manage` |
| POST | /ai/agents/{key}/run | `{capability, target_id?, input}`: runs a capability of that agent (404 if it is not the agent's); `input` is validated like the feature route's body. 30/min | `ai.agent.run` + the capability's permissions |
| GET | /ai/executions | `?scope=mine\|all&status=&agent=&page=&page_size=` (max 100). `status=active` means queued or running. Items omit `result`. `{items, total}` | `ai.agent.run`; `scope=all` needs `ai.agent.manage` |
| GET | /ai/executions/{id} | one execution with `input`, `result`, `error`, `progress` and `steps` (seq, kind `model_call`/`tool_call`, name, status, model, prompt version, tokens, duration, error) | its initiator, or `ai.agent.manage` (404 otherwise) |
| POST | /ai/executions/{id}/cancel | a queued run is cancelled at once; a running one stops at its next step; 409 once finished | its initiator, or `ai.agent.manage` |
| GET | /ai/usage | per-tenant usage summary (requests, successful requests, prompt/completion/total tokens); one request per model call, retries included | admin (`tenant.settings.manage`) |
| GET | /ai/status | ADR-228: `{provider, model, reachable, model_installed, fast_model, fast_model_installed}` for the local model server (ADR-235: `fast_model` and `fast_model_installed` are null when `LOCAL_AI_FAST_MODEL` is not set); never fails (an unreachable server reports `reachable: false`). ADR-236: also `external`, one entry per external provider: `{provider, label, model, state (not_configured / not_approved / paused / limit_reached / ready), approved_tasks, requests_left, requests_limit, units_left, units_limit, unit, paused_until, last_error, last_error_at, last_success_at}`. `GET`/`PATCH /settings` carry `ai_external_allowed` (default false) | admin (`tenant.settings.manage`) |

### Feedback, analytics and baselines (ADR-234)

| Method | Path | Purpose | Permission |
|---|---|---|---|
| PUT | /ai/executions/{execution_id}/feedback | `{rating: helpful\|not_helpful, reason?: wrong\|incomplete\|made_up\|too_slow\|other (only with not_helpful), comment? (max 1000)}` sets or changes the caller's rating → `{rating, reason, comment, updated_at}`. 409 while the run has not finished (cancelled and expired runs cannot be rated); 404 when the caller cannot open the run; 422 for a reason with `helpful` | `ai.agent.run` |
| DELETE | /ai/executions/{execution_id}/feedback | removes the caller's rating → 204 (also when there was none) | `ai.agent.run` |
| GET | /ai/analytics | `?days=7\|30\|90` (default 30; 422 otherwise). `{days, totals {runs, success_rate, helpful, not_helpful, helpful_rate}, capabilities [{agent, agent_name, capability, capability_name, runs, runs_by_status, success_rate, with_warnings, median_seconds, p90_seconds, model_calls_per_run, tokens_per_run, helpful, not_helpful, helpful_rate, top_reasons, drafts_kept, drafts_discarded, keep_rate, approvals_applied, approvals_rejected, apply_rate, baseline}], versions [{agent, agent_name, version, runs, success_rate, median_seconds, helpful_rate, ratings, first_run_at, last_run_at}], baselines_without_use}`. A baseline is `{suite, agent, capability, agent_version, model, cases, metrics [{key, label, value, unit, target}], run_at, note}`, the latest evaluation run of that capability. Rates are fractions (0–1) or null | `ai.agent.manage` |

`GET /ai/executions/{execution_id}` also returns `my_feedback` (the caller's rating or null). A scheduled status report may be opened by the schedule's current recipients who can see its project, as well as by its creator and holders of `ai.agent.manage`.

### Defect Intelligence, approvals and Copilot reports (ADR-233)

Defect analysis and status reports answer **202** with an execution. An approval carries exactly what an analysis suggested and the defect's version at the time. It is applied through the defect update service, so the defect's own validation, history and audit apply. Approvals are checked against the approval's own project: proposing needs `record.contribute` there, and applying or rejecting needs `defect.edit` (or `defect.create`).

| Method | Path | Purpose | Permission |
|---|---|---|---|
| POST | /ai/defects/{defect_id}/analyze | AI Defect Intelligence. Result `{defect_version, current, completeness [{field, level: required\|recommended, message}], complete, duplicates [{id, display_id, title, status, similarity, closed}], related {test_cases, requirements}, regression_set [{id, display_id, title, status, reason}], suggestion {severity, priority, root_cause: {value, reason, quote} \| null, next_steps}, suggested_changes [{field, old, new}], warnings?}`. Never changes the defect. 30/min | `ai.agent.run` + `record.contribute`, view access to the defect |
| GET | /ai/approvals | `?status=pending\|all&target_id=`. `pending` lists those the caller can decide or proposed. Each `{id, project_id, project_name, execution_id, action, target_type, target_id, target_title, target_display_id, target_version, changes, status, requested_by(_name), created_at, expires_at, decided_by(_name), decided_at, note, can_decide, can_withdraw}`. Past-expiry approvals are marked `expired` when read | `ai.agent.run`, projects the caller can see |
| POST | /ai/approvals | `{execution_id, fields: [severity\|priority\|root_cause] (1-3), apply_now=false}` → 201. Only an `analyze_defect` run's `suggested_changes` (422 otherwise). 409 when the defect changed since the run or a change to that field is already pending. `apply_now` applies at once and needs edit rights (403) | `ai.agent.run`; `record.contribute` on the project |
| POST | /ai/approvals/{approval_id}/approve | `{note?}` (max 1000). Applies the changes. 409, and the approval closes, when it has expired (`expired`) or the defect changed (`stale`); 409 when already decided | `ai.agent.run`; `defect.edit` or `defect.create` on the project |
| POST | /ai/approvals/{approval_id}/reject | `{note?}` | as approve |
| POST | /ai/approvals/{approval_id}/withdraw | the proposer only (403 otherwise) | `ai.agent.run` |
| POST | /ai/status-reports | `{project_id, release_id?}`. QA Manager Copilot. Result `{scope {project_id, project_name, release_id, release_name}, figures [{key, label, value, source}], generated_at, report: {summary, risks, actions} \| null, warnings?}`. `report` is null when the prose mentioned a number not in the figures. Also runnable as capability `qa_status_report` on `POST /ai/agents/qa_copilot/run` with `input.release_id`. 30/min | `ai.agent.run`, access to the project |
| GET / POST | /ai/report-schedules | list; create `{project_id, release_id?, name, cadence: daily\|weekly, recipient_ids (1-50, active users), enabled=true}` → 201. The release must be in the project (422) | `report.schedule_manage` |
| PATCH / DELETE | /ai/report-schedules/{report_schedule_id} | change name, release, cadence, recipients or `enabled`; delete → 204 | `report.schedule_manage` |
| GET | /ai/dashboard | last 30 days: `{days, scope: organization\|mine, runs_by_status, runs_by_agent [{agent, name, runs}], median_seconds, drafts_pending, drafts_kept, drafts_discarded, keep_rate, approvals_by_status}`. `organization` for `ai.agent.manage`, otherwise the caller's own work | `ai.agent.run` |

A scheduled report runs as its creator. When it finishes, each recipient who can see the project gets a notification of type `ai_report_ready` (entity type `ai_execution`), also emailed in real email mode.

### Premium plans and insurance checks (ADR-232)

Plan routes make no model call and follow the insurance rule lifecycle and maker-checker (ADR-230). The three checks answer **202** with an execution and also need `ai.agent.run`; the plan and the documents are checked before the run starts. Amounts are strings (decimal, never floats).

| Method | Path | Purpose | Permission |
|---|---|---|---|
| GET | /ai/premium-plans | `?search=&awaiting_approval=`. Plans with `current_version`, `open_version`, `open_status` | `ai.rules.view` |
| POST | /ai/premium-plans | `{key, name, insurer?, product?, description?}` → 201 | `ai.rules.manage` |
| GET | /ai/premium-plans/{premium_plan_id} | the plan with `versions` (definition, `steps` as formulas, `summary`, citation, `can_decide`) | `ai.rules.view` |
| PATCH | /ai/premium-plans/{premium_plan_id} | edit name, insurer, product or description (the key is fixed). Plans are not deleted; retire their versions | `ai.rules.manage` |
| POST | /ai/premium-plans/check-definition | `{definition}` → `{valid, error, path, summary, steps}`; never 422 for a bad definition | `ai.rules.view` |
| POST | /ai/premium-plans/{premium_plan_id}/versions | `{definition, applicability?, effective_from, effective_to?, knowledge_source_id?, source_page?, change_note?}` → a draft (one open version per plan, 409) | `ai.rules.manage` |
| PUT / DELETE | /ai/premium-plans/{premium_plan_id}/versions/{plan_version_id} | replace or delete a draft (409 after submission) | `ai.rules.manage` |
| POST | …/versions/{plan_version_id}/submit, /approve, /reject (`{note}` required), /retire | lifecycle; approve and reject by someone other than the author (Admin excepted) | submit `ai.rules.manage`; others `ai.rules.approve` |
| POST | …/versions/{plan_version_id}/try | `{inputs}` → the calculation: `status`, `steps [{key, label, component, value, status, formula, used, note}]`, `components`, `total`, `missing_inputs`, `invalid_inputs` | `ai.rules.view` |
| GET | /ai/insurance/document-fields | the field catalogue `[{key, label, group, type, labels}]` | `ai.knowledge.view` |
| POST | /ai/insurance/premium-validation | `{facts, plan_key?, as_of?, tolerance="1.00", stages (1-4, unique): [{stage: quotation\|proposal\|policy\|ledger, lines?: [{component, label, amount}], total?, source_id?}], explain=true}`. 409 at once when no plan, or more than one, applies. Result `{as_of, plan, calculation, stages [{…, issues, comparison}], lifecycle, conclusion: reconciled\|discrepancies_found\|incomplete, summary, follow_ups, explanation, warnings}`. 20/min | `ai.rules.view` |
| POST | /ai/insurance/quote-comparison | `{quotes (2-6, unique insurers): [{insurer, lines, total?, plan_key?}], facts?, as_of?, tolerance?, explain=false}` → `{quotes, matrix [{component, values, lowest, highest, spread, missing_from}], summary, explanation}`. 20/min | `ai.rules.view` |
| POST | /ai/insurance/document-validation | `{documents (1-6): [{source_id, role?}], reference: {field_key: value}, fields?, not_applicable?, use_model=true}`. Documents must be of a validation type. Result `{overall: passed\|failed\|needs_review, documents, fields [{field, document, page, found, expected, result, evidence, method, confidence, difference, note}], inconsistencies, summary}`. 20/min | `ai.knowledge.view` |

### BRD drafts, Domain Expert and Reviews (ADR-231)

All of these also need `ai.agent.run`, checked when the execution starts. The first three answer **202** with an execution, as above.

| Method | Path | Purpose | Role |
|---|---|---|---|
| POST | /ai/brd-workflows | `{knowledge_source_id, project_id?, generate_test_cases=true, cases_per_requirement=2 (1-3)}`. Runs the Test Architect's `brd_to_drafts` in turns (minutes to an hour). The source must be of type `brd` with extracted text (409 otherwise). `project_id` is required when the BRD is organization-wide (422) and must match a project BRD (409). Project access and, when test cases are wanted, `testcase.create` are checked first. Result `{stage, source_title, counts: {requirements, test_cases, repeated_refs_skipped, domain_checked, conflicts, not_covered, possible_duplicates}, warnings}`. 10/min | `ai.agent.run` (+ `requirement.manage`, `ai.knowledge.view`) |
| POST | /requirements/{requirement_id}/ai-domain-check | Motor Insurance Domain Expert: compares the requirement with approved, in-force rules. Result `{findings: [{kind: consistent\|conflict\|not_covered\|unclear, message, rule: {key, name, version, citation} \| null, passage: citation \| null, by: rules\|model}], summary, ...tokens}`. No matching rule gives `not_covered` with no model call; never changes the requirement | `ai.rules.view` |
| POST | /ai/domain/questions | `{question (3-1000), project_id?}`. Answered only from approved documents and rules. Result `{answer, covered, citations, rules, ...tokens}`; with nothing relevant, `covered: false` and no model call. 20/min | `ai.knowledge.view` |
| GET | /ai/reviews | `?status=pending\|all&project_id=`. Runs that created drafts, in projects the user can see: execution, capability, project, source title, who started it, `counts {requirements, test_cases, pending, kept, discarded}` | `ai.agent.run` |
| GET | /ai/reviews/{execution_id} | one run with `warnings` and `records`: requirement drafts with their test case drafts as `children`. Each: entity, display id, title, `record_status` (the record's own status, or `deleted`), `review_status`, BRD `source_ref`, `citation`, `findings`, `duplicates` (top 3 `{id, display_id, title, score}`), `scenario_type`, `missing_for_review`, `can_discard` | `ai.agent.run` |
| POST | /ai/reviews/decisions | `{record_ids (1-200), decision: keep\|discard}` → `{decided, skipped: [{id, reason}]}`. Keep needs `record.contribute` on the project and changes nothing else. Discard deletes the record through its own service (`requirement.manage`, or the test case delete rule), only while it is still a draft; a requirement takes its pending test cases with it. Archived projects are skipped | `ai.agent.run` |

### Knowledge base and insurance rules (ADR-230)

No model call is made by any of these routes. Every permission is organization-level. Approvals follow maker-checker: nobody approves their own upload or rule version, an Admin excepted (403 otherwise).

| Method | Path | Purpose | Permission |
|---|---|---|---|
| GET | /ai/knowledge/sources | `?status=&doc_type=&project_id=&scope=tenant&search=&page=&page_size=` (max 200). Organization-wide sources plus those of projects the caller can see. `{items, total}`; each item has its metadata, status, extraction result (`extraction_status`, `extraction_error`, `page_count`, `unreadable_pages`, `chunk_count`), `superseded_by_id` and `can_approve` for the caller | `ai.knowledge.view` |
| POST | /ai/knowledge/sources | multipart: `file` (PDF, DOCX, TXT, MD; content signature, malware scan, storage allowance; up to `AI_KNOWLEDGE_MAX_BYTES`), `doc_type`, optional `title`, `version_label`, `effective_from`, `effective_to`, `project_id`. 201 with a draft whose text extraction is queued (`knowledge_extract` job). 20/min | `ai.knowledge.manage` |
| GET | /ai/knowledge/sources/{knowledge_source_id} | the source plus up to 50 chunks from `?offset=` (seq, page, section, text) and `chunks_total` | `ai.knowledge.view` |
| GET | /ai/knowledge/sources/{knowledge_source_id}/file | the original file | `ai.knowledge.view` |
| PATCH | /ai/knowledge/sources/{knowledge_source_id} | edit a draft's title, type, version label or dates (409 once approved) | `ai.knowledge.manage` |
| DELETE | /ai/knowledge/sources/{knowledge_source_id} | delete a draft and its file (409 if approved or while extraction runs) | `ai.knowledge.manage` |
| POST | /ai/knowledge/sources/{knowledge_source_id}/versions | multipart new version of an approved source (same project and type; one live successor at a time, else 409). Approving it marks the old one superseded | `ai.knowledge.manage` |
| POST | /ai/knowledge/sources/{knowledge_source_id}/reextract | extract a draft's text again | `ai.knowledge.manage` |
| POST | /ai/knowledge/sources/{knowledge_source_id}/approve | draft → approved, after extraction (409 before) | `ai.knowledge.approve` |
| POST | /ai/knowledge/sources/{knowledge_source_id}/retire | approved → retired (no longer searched) | `ai.knowledge.manage` |
| GET | /ai/knowledge/search | `?q=&project_id=&doc_type=&as_of=&limit=` (max 20). Passages from approved, in-date sources, best first: `[{citation: {source_id, title, version_label, doc_type, page, section, chunk_id}, text, rank}]`. With `project_id`, that project's sources plus organization-wide ones (404 without access to the project) | `ai.knowledge.view` |
| GET | /ai/rules | `?category=&search=&awaiting_approval=true`. Each rule with `current_version` (approved and in force today), `open_version`/`open_status` and `versions_count` | `ai.rules.view` |
| POST | /ai/rules | `{key, name, category, description?}`; `key` is lower case (`cpa.owner_driver`), unique (409) | `ai.rules.manage` |
| GET | /ai/rules/{insurance_rule_id} | the rule and every version, newest first: conditions and their readable text, facts used, outcome, message, dates, cited source and page, author, decision and `can_decide` | `ai.rules.view` |
| PATCH | /ai/rules/{insurance_rule_id} | name, category, description | `ai.rules.manage` |
| POST | /ai/rules/{insurance_rule_id}/versions | `{applicability?, requirement, outcome_on_fail: fail\|refer\|warn, message, effective_from, effective_to?, knowledge_source_id?, source_page?, change_note?}` → a draft. An invalid condition is 422 with `error.fields` naming the path (`$.all[1].value`); 409 while another version is a draft or submitted | `ai.rules.manage` |
| PUT, DELETE | /ai/rules/{insurance_rule_id}/versions/{rule_version_id} | replace or delete a draft (409 once submitted) | `ai.rules.manage` |
| POST | /ai/rules/{insurance_rule_id}/versions/{rule_version_id}/submit | draft → pending_approval; the version is frozen from now on | `ai.rules.manage` |
| POST | /ai/rules/{insurance_rule_id}/versions/{rule_version_id}/approve | `{note?}`. The cited document must be approved (409). An approved open-ended version that starts earlier is ended the day before; any other overlap is 409 | `ai.rules.approve` |
| POST | /ai/rules/{insurance_rule_id}/versions/{rule_version_id}/reject | `{note}` (required) | `ai.rules.approve` |
| POST | /ai/rules/{insurance_rule_id}/versions/{rule_version_id}/retire | approved → retired | `ai.rules.approve` |
| POST | /ai/rules/{insurance_rule_id}/versions/{rule_version_id}/test | `{facts}`: evaluate this version (any status); nothing is stored | `ai.rules.view` |
| POST | /ai/rules/evaluate | `{facts, as_of?, rule_keys?, category?}` → `{as_of, results, summary}`. Per rule: `result` (pass, fail, refer, warn, not_applicable, incomplete, no_approved_version), version, message, `missing_facts`, `invalid_facts`, citation, trace. Unknown `rule_keys` 404 | `ai.rules.view` |
| POST | /ai/rules/check-condition | `{condition}` → `{valid, error, path, text, facts}` (the editor's live check) | `ai.rules.view` |
| GET | /ai/rules/facts | suggested motor-insurance fact names with type and description (not enforced) | `ai.rules.view` |

Conditions: `{"all": [...]}`, `{"any": [...]}`, `{"not": {...}}`, `{"fact": "vehicle.age_years", "op": "lte", "value": 15}`. Operators `eq ne lt lte gt gte in not_in between exists not_exists contains`. Facts may be sent flat (`{"vehicle.age_years": 7}`) or nested (`{"vehicle": {"age_years": 7}}`).

## Test Case Management & Versioning (FR-TC)
| Method | Path | Purpose | Role |
|---|---|---|---|
| GET | /projects/{id}/test-cases | list; supports `search` (Test Case ID, title, requirement reference or module name; case-insensitive, LIKE wildcards literal), `priority`, `status` (review status), `assignee_id`, `module_id`, `test_type`, `severity`, `automation_status` (Manual / Automated / Candidate for Automation), `environment`, `execution_status` (Pass / Fail / Blocked / Skipped / Not Run), `executed_by` (user id), `quarantined`, `sort` (`title`, `created_at`, `priority`, `status`, `display_id` numeric, `test_type`, `severity`, `automation_status`, `last_executed_at`, `execution_status`; prefix `-` = descending), `page`/`page_size`, keyset `cursor` (created_at sorts only), returns `{items, total}` (ADR-034, ADR-116) | all (assigned) |
| GET | /test-cases | the same listing and the same filters, search and sorts, across every project the caller may see; each item carries its `project_id` (ADR-077). Admin and Manager: every project in the tenant. Anyone else: only projects they own or belong to, exactly the per-project rule | all (assigned projects) |
| GET | /test-cases/columns | the 22 test case fields (`key`, `label`, `type`, `group`, `sortable`, `filterable`, `editable`, `mandatory_on_create`, `default_visible`), the nine `default_columns` in order (Test Case ID, Title, Module, Test Type, Priority, Automation Status, Execution Status, Executed By, Last Execution Date), and the allowed sort keys, filters and enum values, so the UI's column picker is server-driven (ADR-116) | all |
| POST | /projects/{id}/test-cases | create (status=draft, version 1); accepts optional `Idempotency-Key` header (ADR-040). **Only `title` (5-255) is required:** a draft needs nothing else. `priority` defaults to the tenant's middle option (Medium when present) and is validated when sent; `steps` (up to 200; each `action`, `expected` / `expected_result`, optional `test_data`; `step_no` is ignored and steps are renumbered 1..n from list order) default to none. `module_id`, `preconditions` (alias `prerequisite`), `test_data`, at least one step and the case-level `expected_result` are checked at `POST /test-cases/{id}/submit-review` instead (422 with `error.fields`, one message per field; the case stays a draft). Optional: `description` (Markdown, 20,000 chars), `postconditions`, `test_type` (tenant `test_type` options), `severity` (tenant `test_case_severity` options), `automation_status` (default Manual), `environment`, `requirement_ref`, `assignee_id`, `scenario_id`/`scenario_description`, `test_data_format` (`auto`\|`text`\|`json`: `json` rejects malformed JSON, the others accept any text). HTML is stripped from Markdown fields. The response carries the generated `display_id` (TC_000001) and the read-only derived fields (ADR-116) | testcase.create (assigned) |
| GET | /test-cases/{id} | detail incl. current version+steps. Besides the stored fields: `review_status` / `review_status_label` (the lifecycle `status`, product label "Review Status"), `module_name` and `module_path` (`Module/Submodule/Feature`), `preconditions` (= `prerequisite`), `test_data_format` (`json`\|`text`), `created_by_name`, derived `execution_status` (latest executed run case: passed=Pass, failed=Fail, blocked=Blocked, ignored=Skipped; pending / in progress / never = Not Run), `last_executed_by`, `last_executed_at`, `last_actual_result`, `linked_defects` (id, display_id, title, status; capped at 50) with `linked_defect_count`, `attachment_count`, `comment_count`. On a project copy of a Test Library case (audit F7): `source_repo_case_id`, `source_repo_display_id`, `source_repo_version` (the version it was copied from) and `repo_current_version` (the library's version now); all null on a case written in the project. The list carries the same fields. A soft-deleted case is 404 | all (assigned) |
| GET | /test-cases/{id}/executions | execution history for the history tab: one row per run case (`test_run_case_id`, run, `executed_at`, `executed_by_name`, `status`, `execution_status`, `actual_result`, `blocked_reason`, `version_number`, `defects`), newest first, `page`/`page_size` (max 100), `{items, total}`. Readable for a soft-deleted case by Admin and Manager (ADR-116) | all (assigned; Tester scope applies) |
| POST | /test-cases/{id}/duplicate | copy the definition into a new draft: new `display_id`, title + ` (Copy)`, same module/type/severity/priority/automation/environment/requirement ref/content/steps; no executions, defects, comments, attachments, links, custom values, assignee; audit `testcase.duplicated` (ADR-116) | testcase.create |
| GET | /test-cases/{id}/versions | version history (ADR-003) | all (assigned) |
| GET | /test-cases/{id}/versions/compare?from=&to= | per-step + title/description diff between two versions (ADR-034) | all (assigned) |
| PATCH | /test-cases/{id} | content edit (title/description/steps/scenario/preconditions/test data/expected result/postconditions) → creates a new version and reverts to draft if approved; older versions are immutable. Test case and defect payloads carry `row_version`; send it back as `expected_version` and a changed record answers 409 `stale_write` (ADR-136). A content edit to a **deprecated** case is a 409, and a version that any run points to is never edited in place (ADR-135). **Metadata-only edits (priority, assignee, module, test type, severity, automation status, environment, requirement ref) never fork a version or un-approve the case** (ADR-070, ADR-116). `display_id` is immutable (422 unless it equals the current value). A legacy case is never refused for empty "mandatory" fields it already had; an edit that CLEARS module, preconditions, test data or expected result is a 422. The audit event records `changes: {field: {from, to}}` (ADR-116) | all (assigned, own drafts for tester delete rule) |
| POST | /test-cases/bulk-update | bulk priority and/or assignee change (`test_case_ids`, `priority`, `assignee_id`; omitted key = unchanged, `assignee_id: null` = unassign); metadata-only; returns per-item `{updated, failed, results[]}`; `testcase.edit` checked per item against its project (ADR-070) | testcase.edit (per project) |
| POST | /test-cases/{id}/submit-review | draft → ready_for_review | tester/manager/admin |
| POST | /test-cases/{id}/approve | → approved. Optional body `{expected_version}`: 409 `stale_write` if the case changed since the reviewer read it (ADR-136); request-changes accepts the same field | manager, admin |
| POST | /test-cases/{id}/deprecate | → deprecated (terminal; ADR-034) | manager, admin |
| POST | /test-cases/{id}/quarantine | flag a flaky case; body `{reason}` 3-500 characters. 409 if already quarantined; audit `testcase.quarantined` (reason length only) (ADR-097) | `testcase.approve` (manager, admin) |
| POST | /test-cases/{id}/unquarantine | remove the flag; 409 if not quarantined; audit `testcase.unquarantined` | `testcase.approve` |
| DELETE | /test-cases/{id} | **soft delete** (`deleted_at`/`deleted_by`; ADR-116): hidden from lists, search, counts, reports, exports and duplicate-title checks; runs, defects, versions, comments, attachments and the display id are kept (the old 409 when runs/defects exist is gone); audit `testcase.deleted`. A Tester-tier caller without `testcase.delete` may still delete their own draft | `testcase.delete` (project-role overrides apply), or own draft for a Tester |
| GET | /test-cases/{id}/attachments | list attachments (ADR-012, GAP-15) | all (assigned) |
| POST | /test-cases/{id}/attachments | upload (multipart, 10MB cap, file-type allowlist per ADR-034, plus magic-byte/content-signature validation per ADR-040) | testcase.edit (admin/manager/tester) |
| GET | /defects/{id}/attachments | list attachments on a defect (Phase 7, ADR-049, GAP-75) | all (assigned to the defect's project) |
| POST | /defects/{id}/attachments | upload (same validation as test-case attachments) | all (assigned to the defect's project; no dedicated permission, same as other defect mutations) |
| GET | /execution-steps/{id}/attachments | list attachments on an execution step (Phase 7, ADR-049, GAP-75) | all (assigned to the step's run's project) |
| POST | /execution-steps/{id}/attachments | upload (same validation as test-case attachments) | executionstep.record (admin/manager/tester) |
| GET | /attachments/{id}/download | download file bytes (owner-type-dispatched visibility: test case/defect/execution step) | all (assigned to the owning entity's project) |
| DELETE | /attachments/{id} | delete (owner-type-dispatched authorization) | all (assigned to the owning entity's project; permission requirement matches that owner type's own upload rule) |
| GET | /test-cases/{id}/comments | list comments on a test case (Phase 8, ADR-050, GAP-74) | all (assigned) |
| POST | /test-cases/{id}/comments | post a comment, optionally with explicit `mentioned_user_ids` | all (assigned) |
| GET | /defects/{id}/comments | list comments on a defect | all (assigned to the defect's project) |
| POST | /defects/{id}/comments | post a comment | all (assigned to the defect's project) |
| GET | /execution-steps/{id}/comments | list comments on an execution step | all (assigned to the step's run's project) |
| POST | /execution-steps/{id}/comments | post a comment | all (assigned to the step's run's project) |
| DELETE | /comments/{id} | delete (owner-type-dispatched authorization); own comment, or Admin/Manager moderation | author of the comment, or admin/manager |
| GET | /notifications | list the caller's own notifications, newest first (max 50), optional `unread_only` (Phase 9, ADR-051, GAP-74). 1.11: new types `defect_fixed` (to the reporter when a defect becomes Fixed), `task_assigned` (to the new assignee, on create or change) and `release_signed_off` (to the project's manager); new entity types `task` and `release`; each notification carries `project_id` (null except for tasks and releases) so the bell can link to pages that live inside a project | all (own notifications only) |
| GET | /notifications/unread-count | unread count for the bell badge | all (own) |
| PATCH | /notifications/{id}/read | mark one notification read | all (own; 404 if it belongs to someone else) |
| POST | /notifications/mark-all-read | mark all of the caller's unread notifications read | all (own) |

## CSV Import/Export (FR-TC-002, ADR-021)
The standard templates, preview/commit import and exports of test cases and defects end with a `Task` column (task display ids of the project; a defect takes one, a test case several separated by `;`). An unknown or deleted task is a row error, and linking test cases needs `task.manage` (the project role override applies). The legacy `/import` and mapped endpoints ignore it.

| Method | Path | Purpose | Role |
|---|---|---|---|
| GET | /projects/{id}/test-cases/export.csv | export one project's test cases: every field of the 22-field standard (Test Case ID, requirement, module, test type, severity, automation status, environment, preconditions, test data, steps (one per line, `N. action \| test data \| expected`, ADR-120), expected result, postconditions, execution status, actual result, executed by, execution date, defect ids, created by, attachment and comment counts, plus the legacy columns). `columns=display_id,title,...` selects and orders columns; the same filters as the list (`search`, `priority`, `status`, `assignee_id`, `module_id`, `test_type`, `severity`, `automation_status`, `environment`, `execution_status`, `executed_by`, `quarantined`) and `sort` select and order the rows, so an export can be the current filtered view (ADR-117) (`display_id`, `title`, `module`, `sub_module`, `project`, `priority`, `status`, `description`, `scenario_id`, `scenario_description`, `preconditions`, `test_data`, `assignee`, `steps`, `requirement_ref`, `test_type`, `severity`, `automation_status`, `environment`, `expected_result`, `postconditions`, `execution_status`, `actual_result`, `executed_by`, `last_executed_at`, `linked_defects`, `created_by`, `attachments`, `comments`); unknown or repeated key = 422. Soft-deleted cases excluded; Tester scope applies (ADR-116) | `testcase.bulk_import_export` or `testcase.export` (assigned for tester) |
| GET | /projects/{id}/test-cases/export.xlsx | same rows (and the same `columns=` parameter) as export.csv as an Excel workbook; string cells starting `= + - @` are neutralised (ADR-071) | `testcase.bulk_import_export` or `testcase.export` (assigned for tester) |
| GET | /test-cases/import/template.csv | sample template *(Not called by the web app since 4.3; kept as a supported API for scripts.)* | all |
| GET | /test-cases/import-template.xlsx | ADR-120: the standard import template: the 22 catalogue headers (+ Assignee Email, Review Status, Scenario Id, Scenario Description, Project Name), an example row, an Instructions sheet and an Allowed values sheet with dropdown validation (the tenant's own options) | `testcase.bulk_import_export` or `testcase.create` |
| GET | /test-cases/import-template.csv | same headers and example row as csv | `testcase.bulk_import_export` or `testcase.create` |
| POST | /test-cases/import/preview | multipart `file` (.xlsx or .csv, 10 MB, 20,000 rows; formulas, macros, external links and zip bombs refused) + `project_id`: validates everything WITHOUT writing and returns `{token, expires_at (30 min), totals, rows (first 200), issues, modules_to_create, file_warnings, unknown_columns, ignored_columns, async_commit}`; a missing mandatory column is a 422 listing the columns; 10/minute | `testcase.bulk_import_export` or `testcase.create` (a Tester must be assigned to the project) |
| GET | /test-cases/import/preview/{token}/rows | pages the stored preview: `status=all|valid|warning|error|issues`, `offset`, `limit` (1-500); the token is private to its user | same |
| POST | /test-cases/import/commit | `{token, mode: all_or_nothing (default) \| skip_invalid}`: validates again and inserts in one transaction (display ids preserved or reserved as a range, versions, steps, audit); answers `{created, skipped, failed, errors, ids, modules_created}`; above 2,000 importable rows `{async: true, job_id}`; a failure rolls everything back; 10/minute | same |
| GET | /test-cases/import/status/{job_id} | the async commit job of the caller (`status`, `result`, `error`) | same |
| POST | /test-cases/import | tenant-wide, synchronous validate+commit; the 13 legacy headers, optionally followed by `Requirement ID`, `Test Type`, `Severity`, `Automation Status`, `Environment`, `Expected Result`, `Postconditions` (a file with any of these must also fill Prerequisite, Test Data and Expected Result on every row; the legacy 13-column file keeps its old rules; invalid enum values are per-row errors) (ADR-116); each row names its own project (ADR-021); enforces a 2,000-row cap, 5MB/`.csv`-only file validation, and per-project duplicate-title detection (ADR-035) *(Not called by the web app since 4.3; kept as a supported API for scripts.)* *(Deprecated 4.3b: not called by the web app, which uses only `detect-columns` and `mapped`; kept for scripts and removed no sooner than a release after this note.)* | all (per-row: Admin/Manager tenant-wide, Tester must be assigned to that row's project) |
| POST | /test-cases/import/async | same validation, enqueues the import to the background job queue and returns a job id immediately instead of blocking the request (Tier 1, ADR-053) *(Not called by the web app since 4.3; kept as a supported API for scripts.)* *(Deprecated 4.3b: not called by the web app, which uses only `detect-columns` and `mapped`; kept for scripts and removed no sooner than a release after this note.)* | all (same per-row rule as above) |
| GET | /test-cases/import/jobs/{job_id} | poll an async CSV import job's status/result; only the user who started it can read it, and only CSV import jobs (ADR-212). `error` is a business message or a generic "unexpected error" text *(Not called by the web app since 4.3; kept as a supported API for scripts.)* *(Deprecated 4.3b: not called by the web app, which uses only `detect-columns` and `mapped`; kept for scripts and removed no sooner than a release after this note.)* | all (own job only) |

## Test Execution (FR-EXEC)
| Method | Path | Purpose | Role |
|---|---|---|---|
| GET | /test-runs | one page of runs across every project the caller may see, newest first, as `{items, total}` (`items` are the same lightweight summaries, each with its `project_id`). Filters `project_id`, `active_only`, `status` (`in_progress`, `paused`, `finished`), `run_type` (ADR-124: Regression, Sanity, Smoke, Retest; a board column asks for one status and one page), `search`; `page`, `page_size` (default 50, max 100). Admin and Manager: every project in the tenant; anyone else: projects they own or belong to; a `project_id` they may not open is 403. Soft-deleted runs are excluded (ADR-078) | all (assigned projects) |
| GET | /projects/{id}/test-runs | list runs for a project (lightweight summary, no per-case rollups), newest first. Without `page_size`: a plain list of the newest 200 (`X-Result-Truncated: true` when older ones are left out). With `page_size` (1-100, plus `page`): `{items, total}` (ADR-177) | all (assigned) |
| POST | /projects/{id}/test-runs | create run, bundle cases (pins versions) | all (assigned) |
| GET | /test-runs/{id} | run detail + case rollups; `allocation_id` / `allocation_name` when the run was made by allocating Test Library cases (also on the project run list), else null | all (assigned) |
| PATCH | /test-runs/{id} | edit name/run_type; blocked once execution has started or run is finished (ADR-036) | all (assigned) |
| POST | /test-runs/{id}/cases | add approved test cases to an existing, unfinished run (ADR-036) | all (assigned) |
| DELETE | /test-runs/{id}/cases/{id} | remove a case; blocked if any of its steps are already opened (ADR-036) | all (assigned) |
| PATCH | /test-run-cases/{id}/assign | assign execution responsibility (ADR-036) and/or set the **due date** (ADR-123). Body `{assigned_to?, due_date?}`: the two are independent, a field that is not sent is left alone (`due_date: null` clears the date, `assigned_to: null` unassigns; a body naming neither still unassigns, as before). `due_date` is a calendar date between 2000-01-01 and 2100-12-31 (422 otherwise). Response `{id, assigned_to, due_date}`; audited as `testruncase.assigned` with `assigned_to` and, when sent, `due_date`. `POST /projects/{id}/test-runs` and `POST /test-runs/{id}/cases` take an optional `due_date` applied to every case they bundle; `due_date` is in every run case read (`GET /test-runs/{id}` cases, `GET /test-run-cases/{id}/context`) | all (assigned) |
| POST | /test-runs/{id}/pause | pause a run; blocks further step open/verdict until resumed (ADR-036) | manager, admin |
| POST | /test-runs/{id}/resume | resume a paused run (ADR-036) | manager, admin |
| POST | /test-runs/{id}/finish | set finished_at, lock. A run also finishes **automatically** when every case is complete (blocked, or every step recorded and the case not failed — a failed case keeps the run open for the re-run after the fix); audit event `testrun.finished` carries `auto: true` (ADR-070) | manager, admin |
| POST | /test-runs/{id}/reopen | undo a finish: clears `finished_at` only (case statuses, verdicts and timings are untouched, and the run does not re-finish until the next verdict or block). 409 if the run is not finished; 404 for another tenant's or a soft-deleted run; audit event `testrun.reopened` with `previous_finished_at` (ADR-075) | manager, admin |
| POST | /test-runs/{id}/rerun-failed | create a new run with only this run's `failed` and `blocked` cases (open or finished source). Copies type, assignees and data rows, name `<name> (rerun)`, sets `original_run_id`; response is the new run. 409 when nothing failed or blocked; 403 `blocked_by_access_rule` during a freeze; 404 for another tenant's run; audit `testrun.rerun_created` (ADR-096) | `testrun.create`, project member |
| DELETE | /test-runs/{id} | **soft delete** (`deleted_at`/`deleted_by`); the run leaves lists, counts, dashboards and reports, data is retained and included in tenant exports; audit `testrun.deleted` (ADR-070) | testrun.delete (admin, manager) |
| POST | /test-run-cases/{id}/block | mark a run case **Blocked** with a required `reason` (3-1000 chars) and an optional `actual_result`; records `executed_by`/`executed_at`; same rights as recording a verdict (assignee for a Tester); 409 on a finished/paused run or an already-blocked case; verdicts/step-open are refused while blocked; audit `testrun.case_blocked` (ADR-070) | executionstep.record |
| POST | /test-run-cases/{id}/unblock | re-open a blocked case; status is recomputed from its step verdicts; 409 if not blocked or the run is finished; audit `testrun.case_unblocked` (ADR-070) with `blocked_seconds`; the time spent blocked is removed from the open step's timer by moving its `opened_at` forward (ADR-076) | executionstep.record |
| GET | /test-run-cases/{id}/context | run/project/case display context for the Execution Console (ADR-036) | all (assigned) |
| GET | /test-run-cases/{id}/steps | step list + current verdicts/timings | all (assigned) |
| POST | /execution-steps/{id}/open | mark step opened (starts timer); idempotent, rejects if run finished/paused | all (assigned) |
| POST | /execution-steps/{id}/verdict/undo | Wave 3.2, the console's Undo: clears the step back to "not recorded" (verdict, actual result, close time and duration), recomputes the case status and, if this verdict was what completed the case, clears its completion time and executed-by stamp. Same rights and rules as the verdict call: 409 when the run is finished or paused or the case is blocked, 403/404 as for a verdict; a step with no verdict is returned unchanged. Audited as `executionstep.verdict_cleared` with the verdict that was removed. | `executionstep.record` or `testcase.execute` |
| POST | /execution-steps/{id}/verdict | pass\|fail\|ignore with an optional `actual_result` (10,000 chars; required for `fail` while `REQUIRE_ACTUAL_RESULT_ON_FAIL` is true, which is the default since ADR-117; set it to false for clients that cannot send the field). The run case gets `executed_by`/`executed_at` when it reaches passed or failed and carries the actual result; re-recording while the run is open replaces the step's current verdict and the audit event keeps the previous one (`changes: {verdict, actual_result, run_case_status}` from/to). Needs `executionstep.record` or `testcase.execute` (ADR-116). Closes timer, computes duration_ms; row-locked against concurrent sibling-step verdicts (ADR-036) | all (assigned) |

## Defect Management (FR-DEF)
Defects follow the 22-field standard (ADR-118): Bug ID (`BUG_000001`, immutable), title, description (Markdown), component / module, preconditions, steps to reproduce (structured), expected and actual result, attachments, environment, build found, severity, priority, status, resolution, root cause (+ notes), reporter, assignee, date reported, fix version, linked test cases and labels. Every response carries those fields (`display_id`, `repro_steps`, `labels`, `reporter`, `assignee`, `date_reported`, `attachment_count`, `linked_test_cases`, ...). Write permissions accept the new code OR its legacy equivalent, so no built-in role loses access.

The web UI built on these endpoints is described in ADR-119: the list sends `status`, `severity`, `priority` and `labels` as comma-separated values (the status tabs are fixed status sets: Open = every status except Closed and Rejected, Closed = Closed + Rejected), pages 50 at a time, exports with `columns=` for the shown columns and `ids=` for ticked rows, and saves `status` / `severity` / `priority` / `labels` as comma-separated tokens in a saved view (a view value may use letters, digits, spaces, an apostrophe and `_ . -` only, so Won't Fix can be stored, but a label with other characters, such as `/` or `:`, cannot be stored in a view filter). `GET /defects?test_run_id=` matches defects raised in that run or linked to one of its steps; a defect linked to a run case with `POST /test-run-cases/{id}/defects/{defect_id}` is listed by the `existing_defects` of that run case's defect draft.

| Method | Path | Purpose | Role |
|---|---|---|---|
| GET | /defects | filters: `project_id`, `status`, `severity`, `priority` and `labels` (each repeated or comma-separated, any-of; labels must all be present), `assignee_id`, `reported_by`, `module_id`, `test_case_id` (primary FK or link), `created_from`/`created_to`, `fix_version`, `environment` (contains), `resolution`, `search` (Bug ID, title, description snippet, exact label). `sort=field` or `-field` (`display_id`, `title`, `severity`, `priority`, `status`, `assignee`, `date_reported`, `created_at`, `fix_version`; severity, priority and status sort by rank; unknown = 422; default `-created_at`). Without `page_size` it returns a plain list capped at 1,000 rows (`X-Result-Truncated: true`; `test_run_id` applies here). With `page_size` (1-100, plus `page`) it returns `{items, total}`; `cursor` (empty = first page) switches to keyset paging for the default newest-first order only (ADR-078, ADR-113, ADR-118) | all (scoped: a Tester sees assigned projects) |
| GET | /defects/status-counts | `{counts: {status: n}, total}` for the matching defects under every filter except `status`; feeds the status tabs (ADR-078) | all (scoped) |
| GET | /defects/columns | the 22 fields (`key`, `label`, `type`, `group`, `sortable`, `filterable`, `editable`, `mandatory_on_create`, `default_visible`), the ten default columns (Bug ID, Title, Module, Severity, Priority, Status, Reporter, Assignee, Date Reported, Fix Version), sorts, filters, the 11 statuses with their allowed transitions, the 6 resolutions and the export column keys (ADR-118) | all |
| GET | /defects/export.csv, /defects/export.xlsx | all 22 fields (plus Root Cause Notes); `columns=` selects and orders (unknown or repeated key = 422), `ids=` exports the selected rows (max 2,000), every list filter and `sort` apply, at most 50,000 rows (narrow the filters otherwise), text cells that start with `= + - @` are prefixed with a quote. Tester scope applies (ADR-118) | `defect.export` |
| POST | /defects | create (standalone, `test_run_id`, `execution_step_id` or `test_run_case_id`); optional `Idempotency-Key` (ADR-040). **Mandatory (422 with `error.fields`, one message per field):** title, description, at least one repro step (`repro_steps: [{action, test_data?, expected_result?}]`, or the legacy `steps_to_reproduce` text, converted), expected result, actual result, environment (`environment` text or `environment_id`), severity, priority. Status defaults to New (`New`, or `Assigned` with an assignee); the reporter is the caller (never client-supplied) and the date is automatic. Optional: preconditions, `build_found`, `fix_version`, `labels` (trimmed, lower-cased, de-duplicated; max 20 of 40 characters), `module_id`, `assigned_to` (an active member of the project), `root_cause`, `root_cause_notes`, `test_case_id` / `test_case_ids` (linked on creation). From an execution the missing fields are derived (see defect-draft) and the defect is linked to its test case and run case; `copy_evidence` (default true) copies the execution's attachments by reference (ADR-118) | `defect.create` |
| GET | /defects/{id} | detail incl. links, execution evidence, linked test cases, test case version + traceability chain | all (scoped) |
| PATCH | /defects/{id} | optional `expected_version`, 409 `stale_write` (ADR-136). Edit any field of the standard except id, reporter, date and status (including expected / actual result, preconditions, repro steps, labels, build found, fix version, resolution, root cause notes). A mandatory field can only be blanked if the row had no value for it (legacy rows are never refused for what they already lack); per-field 422s. Changing the assignee also needs `defect.assign` (or `defect.close`). A Closed defect is locked (reopen first) | `defect.edit` or `defect.create` |
| GET | /defects/{id}/history | audit events of the defect; each carries `changes: {field: {from, to}}` for create, update, status, assignment, link / unlink, attachment add / remove and retest events | all (scoped) |
| PATCH | /defects/{id}/status | optional `expected_version`, 409 `stale_write` (ADR-136); all 11 codes; checked against the transition table (409 listing the allowed next statuses) and the resolution rules (422); optional `resolution`, `comment`. Closed also needs `verification_confirmed: true` and `defect.close` (or the Admin / Manager tier) | `defect.change_status`, `defect.create` or `defect.close`; Closed / Reopened: `defect.close` or Admin / Manager |
| POST | /defects/{id}/reopen | moves a Fixed / Retest / Verified / Rejected / Closed defect to **Reopened** (count, date, resolution cleared) | `defect.close` or Admin / Manager |
| POST | /defects/{id}/retest | a Fixed (or Retest) defect: creates a test run of type `Retest` with the linked test cases (current versions), run cases assigned to the reporter or `tester_id` (an active project member), the defect linked to each run case; a Fixed defect moves to Retest; audit `defect.retest_started` | `defect.change_status` |
| POST | /defects/{id}/retest-result | body `{result: pass\|fail, run_case_id, comment?}` for a defect in Retest and a run case of its Retest run whose status matches (passed / failed). **pass:** Closed with resolution Fixed when the caller may close defects, otherwise Verified; **fail:** Reopened (`reopened_count` + 1, assignee and reporter notified, the failure text appended to the actual result). The run case is never modified; audit `defect.retest_result` | `defect.change_status` |
| GET | /defects/{id}/requirements | requirements covered by the defect's test case or any test case linked to it, within the defect's project | same access as reading the defect |
| GET | /defects/{id}/retests | every retest (one entry per run case of a Retest run) with run, status, tester, date and recorded result | all (scoped) |
| GET | /defects/{id}/test-cases | linked test cases from both link models: `display_id`, `title`, `module_name`, `module_path`, `is_primary`, latest execution status / date / tester / run, `raised_from_run_case_id`. Tester scope (assigned cases only, when enabled) applies | all (scoped) |
| POST | /defects/{id}/test-cases/{test_case_id} | link a test case (idempotent: `link_created`); it must exist, not be deleted and belong to the defect's project; audit `defect.link_added` with before / after | `defect.edit` or `defect.create` |
| DELETE | /defects/{id}/test-cases/{test_case_id} | unlink (idempotent; clears the primary FK when it is that case); audit `defect.link_removed` | `defect.edit` or `defect.create` |
| POST | /defects/{id}/links | generic link (`execution_step`, `defect`, `test_case`, `test_run_case`); the target must exist in the defect's project; idempotent | `defect.edit` or `defect.create` |
| DELETE | /defects/{id}/links/{link_id} | remove one link row (idempotent); audited | `defect.edit` or `defect.create` |
| PATCH | /defects/{id}/root-cause, /environment, /build-release | classification shortcuts, audited with from / to | `defect.edit` or `defect.create` |
| DELETE | /defects/{id} | **soft delete**; the defect leaves lists, counts, dashboards and reports, row/links/history retained and included in tenant exports; audit `defect.deleted` (ADR-070) | defect.delete (admin, manager; project-scoped role overrides apply) |
| GET | /test-cases/{id}/defects | the defects of a case from the same unified source: `display_id`, `title`, `status`, `severity`, `priority`, assignee | all (scoped) |
| GET | /test-run-cases/{id}/defect-draft | a prefilled defect for a failed execution (nothing stored): title `TC_000012 – <title> failed`, module, preconditions, steps up to and including the failing one (flagged `failed`), expected (the failing step's, else the case's), actual (the execution's actual result), environment (the case's; a run has no environment of its own), tester, date, the evidence attachments, and the defects already linked to this run case | all (assigned to the project) |
| POST | /test-run-cases/{id}/defects/{defect_id} | link an existing defect of the same project to this run case (and its test case); idempotent | `defect.edit` or `defect.create` |
| GET | /defects/import-template.xlsx | ADR-120: the standard import template: the 22 catalogue headers (+ Root Cause Notes), an example row, Instructions and Allowed values sheets (statuses with their resolution rules) with dropdown validation | `defect.import` or `defect.create` |
| GET | /defects/import-template.csv | same headers and example row as csv | `defect.import` or `defect.create` |
| POST | /defects/import/preview | as the test case preview (multipart `file` + `project_id`): mandatory fields, enums, status and resolution rules, assignee (a project member, needs `defect.assign`), linked test case ids, labels, module paths; nothing is written | `defect.import` or `defect.create` |
| GET | /defects/import/preview/{token}/rows | pages the stored preview | same |
| POST | /defects/import/commit | `{token, mode}` as for test cases; statuses other than New / Assigned need `defect.change_status` or `defect.close`, Closed / Rejected need the close permission | same |
| GET | /defects/import/status/{job_id} | the async commit job of the caller | same |
| POST | /defects/import | CSV import: the 11 legacy columns, optionally followed by Bug ID, Preconditions, Build Found, Fix Version, Labels (`;` separated), Linked Test Case IDs (display ids of the row's project), Root Cause, Root Cause Notes. A file using any of them must also fill steps, expected, actual and environment on every row. A Bug ID is kept only when well formed, unused and not repeated, otherwise the next id is assigned and the counter moves past the kept ids (ADR-118) *(Not called by the web app since 4.3; kept as a supported API for scripts.)* | `defect.import` or `defect.create` |

Status workflow (ADR-118). Allowed next statuses: New: Assigned, In Progress, Rejected, Deferred, Open; Open: Assigned, In Progress, Fixed, Rejected, Deferred; Assigned: In Progress, Rejected, Deferred; In Progress: Fixed, Deferred, Assigned, Rejected; Fixed: Retest, Reopened, Verified; Retest: Closed, Reopened, Verified; Reopened: Assigned, In Progress, Fixed; Verified: Closed, Reopened; Deferred: Assigned, In Progress, New, Closed; Rejected: Reopened, Closed; Closed: Reopened. Resolution by status: New, Open, Assigned, In Progress, Retest and Reopened carry none (a move into them clears it; sending one is 422); Fixed defaults to Fixed; Verified may carry Fixed; Rejected needs Duplicate, Won't Fix, Cannot Reproduce, By Design or Not Applicable; Deferred may carry Won't Fix, By Design or Not Applicable; Closed needs one of the six (defaults to Fixed when coming from Fixed / Retest / Verified).

## Reporting & Dashboard (FR-REP, FR-DASH)
| Method | Path | Purpose | Role |
|---|---|---|---|
| GET | /dashboard/summary | KPI cards incl. active projects, approved test case count, critical defect count (ADR-038). Optional `project_id` narrows every figure to that one project, still limited to what the caller may see (a project outside their scope gives zeros) (ADR-079) | all (scoped) |
| GET | /dashboard/domain-distribution | FR-DASH-002 chart data, now incl. per-domain pass percentage (ADR-038) | all (scoped) |
| GET | /dashboard/activity-stream | last 10 actions. Optional `project_id` keeps only events whose entity belongs to that project, found among the latest 200 tenant events, so a quiet project can show fewer than 10; empty for a project the caller may not see (ADR-079) | all (scoped) |
| GET | /reports/aggregate | multi-axis pivot (metric, groupBy); metric now incl. `test_case_status`, `defect_root_cause` (Phase 6, ADR-048); accepts `project_id`/`domain`/`assignee_id`/`date_from`/`date_to`/`priority`/`status` filters (ADR-038) | all (scoped; restricted for tester) |
| GET | /reports/execution-trend | daily pass/fail/ignore step-verdict counts over a trailing window (`days`, default 30), optional `project_id` (ADR-038) | all (scoped) |
| GET | /reports/defect-trend | daily opened-vs-closed defect counts over a trailing window (`days`, default 30), optional `project_id` (Phase 6, ADR-048, GAP-77) | all (scoped) |
| GET | /reports/defect-aging | per-severity open-defect count + SLA-breach count, optional `project_id` (Phase 6, ADR-048, GAP-77) | all (scoped) |
| GET | /reports/defect-leakage | defect leakage and test effectiveness (ADR-097): `project_id`, `date_from`, `date_to` optional. Returns total/escaped defects, `leakage_percentage` and `detection_effectiveness_percentage` (null when no defects), `open_escaped_defects` with `open_escaped_age_buckets`, `escaped_by_severity`, `quarantined_test_cases`, per-release `releases` and monthly `trend`. Escaped = linked to a release dated today or earlier, or environment named production/prod | `report.view`; 403 for a Tester when Reports are hidden or the project is not theirs |
| GET | /reports/defect-leakage/export.xlsx | same data as an Excel workbook (Defect Leakage and By Release sheets) | `report.view` |
| GET | /reports/compliance-detail | structured JSON compliance report (summary + per-project detailed test case/defect tables), optional `period_from`/`period_to` — backs the browser print/PDF view (ADR-038) | manager, admin |
| GET | /reports/compliance-export | CSV compliance summary, now incl. a Reporting Period header row and per-project detailed test case/defect tables, optional `period_from`/`period_to` (ADR-038) | manager, admin |
| GET | /reports/compliance-export.xlsx | compliance summary as an Excel workbook (Compliance Summary, Period Trend, Quality Metrics, Cycle Time by Project sheets), optional `period_from`/`period_to` (ADR-071) | manager, admin (report.compliance_export) |
| GET | /reports/aggregate/export.xlsx | the aggregate pivot as an Excel workbook (Report + Data sheets, applied filters listed); same query params as /reports/aggregate (ADR-071) | report.view (scoped) |
| GET | /reports/traceability-matrix | the matrix as JSON; refuses with 422 above 5000 requirements in scope (narrow it with `task_id`, ADR-214) | report.view |
| GET | /reports/traceability-matrix/export.xlsx | traceability matrix as an Excel workbook, `project_id` (ADR-071) | report.view |
| GET | /reports/project-test-status | ADR-123: one project's test cases by the derived execution status of each case (the latest executed run case, ADR-116): `{project_id, total, executed, passed, failed, blocked, skipped, not_run, execution_percentage, pass_rate}` (`executed` = passed + failed + blocked + skipped, `total` = executed + not_run; percentages are `null`, not 0, when the denominator is empty). `project_id` is required and checked against the caller's project scope (403 outside a Tester's projects, 404 unknown). A Tester under the case scope (ADR-093) gets the numbers of the cases they may see, so every figure equals the matching `execution_status` list total. Stays open when Reports are hidden from Testers (like `/dashboard/*`; the Overview must render). Cached per tenant / role / user (ADR-113) | `report.view` |
| GET | /reports/module-coverage | ADR-123: per module of one project `{module_id, module_name, total, executed, passed, failed, blocked, skipped, not_run, coverage_percentage}` (coverage = executed / total), largest first; cases with no module are one `No module` row. Same scope, Tester case scope and caching as `project-test-status`; equals the `module_id`-filtered test case list | `report.view` |
| GET | /reports/tester-performance | ADR-123: per person `{user_id, user_name, executed, passed, failed, blocked, skipped, pass_rate, defects_raised}`: the cases whose latest executed result that person recorded (exactly the test case list's `executed_by` filter) plus the defects they reported in the project (the defect list's `reported_by` filter). Hidden from Testers when Reports are hidden (403) | `report.view` |
| GET | /reports/overdue-run-cases | ADR-123: run cases of one project past their `due_date` and still `pending` / `in_progress` in an unfinished run: `{project_id, total, items[{run_case_id, run_id, run_name, test_case_id, test_case_display_id, title, status, assignee_id, assignee_name, due_date, days_overdue}]}` (oldest first, at most 50 items; `total` is the full count). Tester case scope applies | `report.view` |
| GET | /reports/upcoming-milestones | ADR-123: `{project_id, items[{kind: release or run_due, id, name, milestone_date, days_until, detail, open_cases}]}`, soonest first (at most 10): releases dated today or later whose status is Planned, In Progress or unset, plus, per open run, its earliest future `due_date` among run cases not yet executed (`id` is the run id) | `report.view` |
| GET | /reports/quality-metrics | BRD success metrics from real data: step-level defect precision, average cycle time (overall and per project), step pass rate, review-gate coverage; `days` (1-365, default 30), `project_id`, `run_type` (Regression default, Sanity, Smoke, all); ratios are `null` when there is nothing to measure (ADR-071) | report.view (scoped) |
| GET | /reports/quality-metrics/export.xlsx | quality metrics as an Excel workbook; same params (ADR-071) | report.view (scoped) |

## Administration & Audit (FR-ADM-002)
| Method | Path | Purpose | Role |
|---|---|---|---|
| GET | /audit-logs | filterable (action, entity_type, entity_id, user_id, date_from, date_to), paginated (max 200/page), full record incl. metadata/prev_hash (ADR-029, ADR-039), read-only | admin (`audit.view`) |
| GET | /audit-logs/export | CSV export of the full (unpaginated, capped at 50k rows) filtered audit trail — same filters as the list endpoint (ADR-039) | admin (`audit.view`) |
| GET | /audit-logs/verify-chain | re-walks and recomputes the full hash chain server-side (streamed, flat memory), then checks the signed checkpoints; optional `?since_checkpoint=true` starts after the newest verified checkpoint and reports `skipped_count` (ADR-087); returns valid/checked_count/broken_at_id plus `checkpoints_checked` and `checkpoint_failure` (`null` or `{checkpoint_id, reason}`, reason one of `signature_invalid`, `anchor_missing`, `anchor_hash_mismatch`, `count_mismatch`, `checkpoint_chain_broken`); `valid` is false if either part fails (ADR-029, ADR-085) | admin (`audit.view`) |
| GET | /audit-logs/checkpoints | the tenant's signed audit checkpoints, oldest first; the scope is always the caller's own tenant (ADR-085) | admin (`audit.view`) |
| POST | /audit-logs/checkpoints | anchors the tenant chain head in a new HMAC-signed checkpoint; returns `{created, reason, checkpoint}` (`created=false`, `reason="no_new_events"` when unchanged); 409 if the chain or an earlier checkpoint already fails verification (ADR-085) | admin (`audit.view`) |
| GET | /audit-logs/checkpoints/export | the tenant's checkpoints as a downloadable JSON document `{scope, exported_at, checkpoints}` (hashes, counts and ids only) for off-box storage (ADR-085) | admin (`audit.view`) |
| GET | /settings | tenant self-service settings (`default_currency_code`, `default_timezone`, `ai_enabled`, `ai_provider` (always `local` since ADR-228), `ip_allowlist`, `primary_domain`) (AI/SaaS roadmap Phase 1/3, ADR-043/ADR-045, GAP-80/GAP-72; `ip_allowlist` is Tier 4, ADR-054, PV-11.3) | admin (`tenant.settings.manage`) |
| PATCH | /settings | update tenant settings; partial updates supported, audit-logged (`tenant.settings_updated`); enabling AI needs no API key (ADR-228: the model runs on the organization's own server; an `ai_api_key` field from an old client is ignored); `ip_allowlist` is a full replace (CIDR list, `[]` clears it); `primary_domain` (ADR-073): send a value to set it, `null` to clear it, omit it to leave it unchanged (an unknown value is a 422); the change is recorded in the audit event as `{from, to}` | admin (`tenant.settings.manage`) |
| GET | /settings/subscription | read-only view of the tenant's current plan/status/seat count — assignment is platform-admin-only (Tier 1, ADR-053) | admin (`tenant.settings.manage`) |
| GET | /settings/branding | tenant branding (`display_name`, `primary_color`, `has_logo`, `primary_domain`) (Tier 4, ADR-054, PV-11.4; `primary_domain` added by ADR-073 because every member's New Project form reads it) | all (authenticated) |
| PUT | /settings/branding | update primary color; the display name only when the tenant has `brand_rename_allowed` (otherwise 403, ADR-219); the GET also returns `can_rename` | admin (`tenant.settings.manage`) |
| GET | /settings/workspace | ADR-125: the tenant's workspace defaults `{sidebar: {order, hidden}, project_tabs: {order, hidden}, view_modes: {defects, test_cases, test_runs}, sidebar_layout}` (Wave 2.6: `sidebar_layout` is `areas` (default), `lifecycle` or, since ADR-237, `single`; any other value is 422); empty lists / object when nothing is set (built-in defaults). Any signed-in user (the shell needs it) |
| PUT | /settings/workspace | ADR-125: replaces the whole document; `tenant.settings.manage` (Admin), else 403. Sidebar ids (ADR-130): `home, my-work, projects, test-cases, test-runs, defects, reports, admin`; the former group ids `test-management` and `test-execution` are still accepted and returned as `test-cases` and `test-runs`. 422 for an unknown key, an unknown or repeated sidebar entry or tab, a hidden core entry (`home`, `projects`, `my-work`, `admin`) or core project tab, a list with no `list` mode or a mode it does not offer. An empty document stores nothing (reset). Audit `tenant.workspace_updated` (before and after); an unchanged document writes no entry |
| POST | /settings/branding/logo | multipart upload of a PNG/JPEG/SVG/WebP logo (2MB cap), stored via the Tier 1 storage abstraction | admin (`tenant.settings.manage`) |
| GET | /settings/branding/logo | stream the uploaded logo bytes | all (authenticated) |
| POST | /export | enqueue a tenant-wide data export job (zip of the raw rows of every table except those in `EXCLUDED_TABLES`, plus a manifest; attachment file contents are not included, ADR-138), via the Tier 1 background job queue (Tier 4, ADR-054, PV-11.5) | admin (`tenant.settings.manage`) |
| GET | /export/jobs/{id} | poll export job status/result; only tenant-export jobs (ADR-212). `status` may return to `queued` while an automatic retry waits (ADR-213); after `JOB_RETENTION_DAYS` the result is `{expired: true}` and the download returns 404 | admin (`tenant.settings.manage`) |
| GET | /export/jobs/{id}/download | download the finished export archive | admin (`tenant.settings.manage`) |
| PATCH | /platform/tenants/{id}/brand-rename | `{allowed: bool}`: let the tenant admin set its own application display name (default off; ADR-219). Audited as `tenant.brand_rename_changed` |
| PATCH | /platform/tenants/{id}/data-region | set a tenant's data-residency metadata (`us`/`eu`/`apac`/...); readiness only, no per-region deployment exists (Tier 4, ADR-054, PV-11.6, see `docs/DATA_RESIDENCY.md`) | platform admin |

## Access rules: release freezes and environment restrictions (ADR-092)
Off by default. `access_rule.manage` is Admin only. Blocked mutations return `403` with error code `blocked_by_access_rule` and the rule's reason as the message.

| Method | Path | Purpose | Role |
|---|---|---|---|
| GET | /access-rules | list the tenant's rules | admin (`access_rule.manage`) |
| POST | /access-rules | create a rule: `name`, `rule_type` (`freeze_window` or `environment_restriction`), optional `project_id`, `environment` (required for environment restrictions), `starts_at`/`ends_at` (timezone-aware, stored UTC; both required for a freeze, optional allowed window for an environment rule), `blocked_actions` (permission codes or prefixes, validated), `exempt_roles` (`admin` is always kept), `reason`, `enabled` | admin (`access_rule.manage`) |
| GET | /access-rules/{id} | one rule | admin (`access_rule.manage`) |
| PATCH | /access-rules/{id} | change any field (send null to clear `project_id` or a window bound); toggling `enabled` is audited as enabled/disabled | admin (`access_rule.manage`) |
| DELETE | /access-rules/{id} | delete a rule | admin (`access_rule.manage`) |
| POST | /access-rules/preview | dry run: would `action_code` for `role_code` (optionally `project_id`, `environment`, `at`) be blocked, and by which rule id and reason | admin (`access_rule.manage`) |
| GET | /access-rules/active | only the rules restricting the caller's own role right now (`reason`, `ends_at`, `blocked_actions`), for UI banners; an Admin always gets an empty list | any signed-in user |

## Documentation and User Guide (ADR-089, ADR-114)
Tenant `GET /docs` and `GET /docs/{slug}` were removed (404 for every caller); documentation is read through the platform console only.

| Method | Path | Purpose | Role |
|---|---|---|---|
| GET | /user-guide | the User Guide as ordered sections `{sections: [{id, title, audience, markdown}]}`, filtered by the caller's permissions: `getting-started` and `tester` for everyone, `manager` needs `project.view.all`, `admin` needs `tenant.settings.manage`. Sections the caller may not read are not listed. `Cache-Control: private, no-store`; rate-limited | any signed-in user |
| GET | /platform/docs | every registered document (no audience filter): `{groups: [{id, title}], documents: [{slug, title, description, group, audience, min_level, source}]}`. `Cache-Control: private, no-store`; rate-limited | platform session (`mfa_verified`) |
| GET | /platform/docs/{slug} | one document: the summary fields plus `content` (Markdown). 404 for an unknown slug, 422 for a slug that is not lowercase letters, digits and hyphens (path-traversal attempts). `Cache-Control: private, no-store`; rate-limited | platform session (`mfa_verified`) |

## Tester visibility switches (ADR-093)

| Method | Path | Notes | Access |
|---|---|---|---|
| GET/PATCH | /settings | two extra booleans, both default `false`: `testers_see_assigned_cases_only` (a Tester sees only cases assigned to them, in runs assigned to them or started by them), `reports_hidden_from_testers` (a Tester gets 403 from every `/reports/*` endpoint). Each change is audited as `tenant.setting_changed` with `{key, value}` | admin (`tenant.settings.manage`) |
| GET | /auth/me | adds `tester_case_scope` and `reports_hidden`, effective for the caller (always false for Manager/Admin) | any signed-in user |

With the case switch on, a Tester gets 404 (not 403) for a case outside their scope on detail, history, versions, attachments and comments, and the case is left out of `/test-cases`, `/projects/{id}/test-cases` (totals and paging included), `/search`, module counts, requirement detail, the CSV/XLSX export and the dashboard counts. `/dashboard/*` stays open to Testers when Reports are hidden.

## Report builder (ADR-098)

All routes need `report.view` and return 403 to a Tester when Reports are hidden (ADR-093). Definition: `{source: test_cases|test_runs|defects, fields[], filters[{field, op, value}], group_by[], sort{field, dir}}`; unknown keys, fields, operators or wrongly typed values are 422. Limits: 12 fields, 8 filters, 2 group-by, 8KB definition, page size 100, export 5000 rows, 50 saved reports per user, 10s statement timeout.

| Method | Path | Purpose |
|---|---|---|
| GET | /report-builder/sources | the allowlist: per source the fields with type, operators, sortable, groupable, options |
| POST | /report-builder/preview | `{definition, page, page_size}` returns `{columns, rows, total, page, page_size}` |
| GET | /report-builder/reports | the caller's reports plus reports shared by others |
| POST | /report-builder/reports | `{name (1-80), definition, is_shared}`; 409 for a duplicate name or the 50 limit; audit `report.saved` |
| GET / PATCH / DELETE | /report-builder/reports/{id} | read; edit or delete (owner or Admin only, else 403; a private report of someone else is 404); audit `report.saved` / `report.deleted` |
| POST | /report-builder/reports/{id}/run?page=&page_size= | run the saved definition with the caller's own visibility |
| GET | /report-builder/reports/{id}/export.csv, export.xlsx | up to 5000 rows; formula-injection safe; audit `report.exported` |

## Custom dashboards (ADR-099)

Any signed-in user. A dashboard of another user is 404. The team default is readable by everyone and writable only with `tenant.settings.manage`. Widget types: kpi_summary, execution_trend, status_distribution, defect_aging, open_defects_by_severity, release_readiness, defect_leakage, flaky_tests, recent_activity, saved_report, my_assigned_cases; settings are validated per type and unknown keys are 422. Limits: 10 dashboards per user, 12 widgets, 1 KB settings.

| Method | Path | Purpose |
|---|---|---|
| GET | /dashboards | the caller's dashboards plus the team default, with `widget_count`, `is_team_default`, `can_edit` |
| POST | /dashboards | `{name (1-60)}`; 409 at the 10 limit; audit `dashboard.created` |
| GET | /dashboards/{id} | dashboard with ordered `widgets[{id, widget_type, size S/M/L, position, settings, project_access ok/denied}]` |
| PATCH | /dashboards/{id} | `{name}`; own only (team default: Admin only, else 403) |
| DELETE | /dashboards/{id} | own only (team default: Admin only); audit `dashboard.deleted` |
| PUT | /dashboards/{id}/widgets | `{widgets[{widget_type, size, settings}]}` replaces the whole ordered list atomically; 422 on a bad type, size, setting, unknown key, invisible project or unknown saved report |
| POST | /dashboards/{id}/team-default | Admin only. `{enabled: true}` publishes a copy of the dashboard as the single team default (replacing any previous one); `{enabled: false}` on the team default removes it; audit `dashboard.team_default_set` |

## Tasks and sub-tasks (ADR-127)

Permissions: `task.manage` (Admin, Manager), `task.transition` (Admin, Manager, Tester: a person without `task.manage` may change only tasks assigned to them), `task_status.manage` (Admin). Every read needs access to the task's project (a Tester must be assigned); a task id from another tenant or project they cannot see is 403/404 like every other record. A freeze window can block `task` actions (ADR-092).

Errors: a hierarchy or status rule that is broken is `409` (completing a task with open sub-tasks, moving a task under itself or one of its own sub-tasks, deleting a task with sub-tasks without `cascade`, reopening a sub-task of a done task, nesting past the depth limit); a bad field is `422` with `error.fields` (`parent_task_id`, `due_date`, `assignee_id`, `release_id`, `priority`, `title`).

| Method | Path | Purpose | Role |
|---|---|---|---|
| GET | /projects/{id}/tasks | list, paginated; filters `status_id`, `category` (todo / in_progress / done), `assignee_id`, `parent_task_id`, `root_only`, `release_id`, `overdue`, `q` (title or `TASK_` id) | project members |
| GET | /projects/{id}/tasks/tree | every task of the project, parents before children (at most 2,000; `total` is the real count) | project members |
| GET | /projects/{id}/tasks/summary | counts for the Overview widget: total, top-level, sub-tasks, per category, progress %, overdue, due in 7 days, unassigned open, finished in 7 days, `by_status[]` | project members |
| POST | /projects/{id}/tasks | create a task, or a sub-task with `parent_task_id` (same project, depth limit); defaults to the tenant default status and priority Medium; `TASK_000001` display id | `task.manage` |
| GET | /tasks/{id} | detail: ancestors, direct sub-tasks, linked test cases, direct counts | project members |
| PATCH | /tasks/{id} | edit; `parent_task_id` moves the task with its subtree (`null` = top level); sub-task due date cannot exceed the parent's | `task.manage` |
| POST | /tasks/{id}/status | `{status_id}`; `done` needs every sub-task done; reopening a sub-task of a done task is refused | `task.transition` |
| DELETE | /tasks/{id}?cascade= | soft delete; 409 with sub-tasks unless `cascade=true`; requirements and defects pointing at removed tasks lose the link | `task.manage` |
| POST | /tasks/{id}/test-cases | link a test case of the same project (idempotent) | `task.manage` |
| DELETE | /tasks/{id}/test-cases/{testCaseId} | unlink | `task.manage` |
| GET | /tasks/{id}/rollup?include_sub_tasks= | `{sub_tasks_total/todo/in_progress/done/overdue, progress_percent, requirements_total/covered, test_cases_total/passed/failed/blocked/not_run, pass_rate, test_runs_total, defects_total/open/critical_open}` over the task and (default) its sub-tasks | project members |
| GET | /tasks/{id}/test-cases?include_sub_tasks= | effective test cases: linked directly or through a requirement, with the latest result | project members |
| GET | /tasks/{id}/test-runs?include_sub_tasks= | live runs containing one of those cases, with this task's passed / failed / blocked counts | project members |
| GET | /tasks/{id}/history | activity timeline (`task.created`, `.updated`, `.moved`, `.status_changed`, `.deleted`, `.test_case_linked`, comments) | project members |
| GET / POST | /tasks/{id}/comments | comments (owner type `task`) | project members |
| GET / POST | /tasks/{id}/attachments | attachments (upload needs `task.transition`) | project members / `task.transition` |
| GET | /task-statuses | the tenant's statuses: `{id, code, label, category, color, sort_order, is_default, task_count}` | any signed-in user |
| POST | /task-statuses | add one (`code` lowercase slug, unique) | `task_status.manage` |
| PATCH | /task-statuses/{id} | label, colour, order, default; `category` only while no task uses it; the default must be `todo` | `task_status.manage` |
| DELETE | /task-statuses/{id} | refused (409) for the default, a status in use, or the last `todo` / `done` | `task_status.manage` |

Other endpoints that gained task parameters:

- `POST` / `PATCH` of requirements and defects accept `task_id` (same project, else 422; `null` detaches; changing only the task adds no requirement version); their responses carry `task_id`, `task_display_id`, `task_title`.
- `GET /projects/{id}/requirements` and `GET /defects` accept `task_id` and `include_sub_tasks`.
- `GET /projects/{id}/requirements/coverage` and `GET /reports/traceability-matrix` (and its `/export` and `/export.xlsx`) accept `task_id` and `include_sub_tasks`; matrix entries and exports carry the task.
- `GET /search` returns `type: "task"` results (title prefixed by the `TASK_` id).
- The report builder has a `tasks` source and a `task` field on `defects`; the project dashboard catalogue has `task_progress`.

## Project dashboards (ADR-123)

The layout of one project's Overview. Only the layout is stored; each widget reads its numbers from the report endpoints above and the existing list endpoints with the viewer's own session and the page's project id. Any signed-in user who can see the project may read and keep their own layout (a project outside their scope is a 404); the project default needs `project.edit` (project-role override aware) plus the ADR-018 assignment rule. Layouts are rows of `dashboards` / `dashboard_widgets` with `project_id` set and are never returned by the `/dashboards` endpoints above.

| Method | Path | Purpose |
|---|---|---|
| GET | /projects/{id}/dashboard | `{project_id, layout_source (user / project_default / builtin), widgets[{widget_type, size}], default_widgets, has_project_default, can_set_default, catalogue[{widget_type, default_size}]}`: the caller's own layout, else the project default, else the built-in layout, which is six widgets (`kpi_strip, test_status, defect_severity, requirement_traceability, task_progress, upcoming_milestones`; `PROJECT_DEFAULT_WIDGETS`, Stage 2 / 3.7) while `catalogue` lists every widget type, so the others are opt-in. Widget types: `kpi_strip, test_status, execution_trend, defect_severity, module_coverage, requirement_traceability, tester_performance, tester_workload, upcoming_milestones, release_readiness, my_pending, overdue_cases, recent_activity, recent_defects` |
| PUT | /projects/{id}/dashboard | `{widgets[{widget_type, size S/M/L}]}` replaces the caller's layout atomically (visible widgets in order; an empty list is valid; at most 20, no repeats, 422 on an unknown type or size or extra keys) |
| DELETE | /projects/{id}/dashboard | drops the caller's layout (back to the project default or built-in) |
| PUT | /projects/{id}/dashboard/default | the same body, stored as the project default; `project.edit` and an assigned Manager or an Admin, else 403; audit `dashboard.project_default_set` |
| DELETE | /projects/{id}/dashboard/default | removes the project default; same gate; audit `dashboard.project_default_cleared` |


## My Work (ADR-121)

Read-only, scoped to the caller. Any signed-in user may call them (no permission code); they only return the caller's own assignments, filtered by the same project visibility as the run and test case lists (Admin and Manager: every project; others: projects they own or belong to; a Tester with the case-scope switch also only sees the cases that scope allows). Nothing is stored. Defects on the My Work page reuse `GET /defects` with `assignee_id` and `reported_by`.

| Method | Path | Purpose |
|---|---|---|
| GET | /onboarding/checklist | the caller's getting-started steps for their role: `{role, steps: [{key, title, hint, path, done}], completed, total, is_complete}`; `done` comes from the caller's own records (ADR-181) | any signed-in user |
| GET | /my-work/summary | counts for the sidebar badge and the tab labels: `run_cases_pending, run_cases_in_progress, run_cases_failed, run_cases_blocked, run_cases_total, reviews_total, tasks_total, tasks_overdue` |
| GET | /my-work/run-cases | `{items, total}` (at most 200 items): run cases assigned to the caller in an unfinished, undeleted run with status pending, in_progress, failed or blocked; each has `id, run_id, run_name, run_paused, project_id, project_name, test_case_id, test_case_display_id, title, status, blocked_reason, started_at, due_date, overdue` (ADR-123: `overdue` = `due_date` before today (UTC) and status pending or in_progress); optional `project_id` narrows both the items and the total to one project (the project Overview's "My pending activities"); ordered in progress, failed, blocked, pending |
| GET | /my-work/tasks | `{items, total}` (at most 200): tasks and sub-tasks assigned to the caller whose status category is not `done`, in projects the caller can open, earliest due date first and undated last; `id, display_id, title, project_id, project_name, status, priority, due_date, overdue` (`overdue` = `due_date` before today, UTC) |
| GET | /my-work/reviews | `{items, total}` (at most 200): test cases in `ready_for_review` whose `reviewer_id` is the caller; `id, display_id, title, priority, project_id, project_name, created_at` |

## Calendar (ADR-124)

Read-only; any signed-in user (no permission code). Shows what the run and release lists already show: Admin and Manager every project in the tenant, anyone else the projects they own or belong to, a Tester under the case scope (ADR-093) only the cases that scope allows in the due counts, soft-deleted runs excluded. Not cached.

| Method | Path | Purpose |
|---|---|---|
| GET | /calendar?from=YYYY-MM-DD&to=YYYY-MM-DD&project_id= | `{from_date, to_date, runs, due, releases, truncated}` for a range of at most 62 days (422 if longer, reversed or malformed; `project_id` unknown 404, outside the caller's scope 403). `runs[{id, name, project_id, project_name, run_type, status (in_progress / paused / finished), start_date, end_date}]`: runs created or finished inside the range (UTC dates; a run has no planned dates). `due[{due_date, run_id, run_name, project_id, project_name, total_cases, open_cases, overdue}]`: run cases with a `due_date` in the range, grouped per (day, unfinished run); `open_cases` are pending / in progress, `overdue` = `open_cases > 0` and the date before today (UTC, as ADR-123). `releases[{id, name, project_id, project_name, release_date, status}]`. Each list is capped (300 / 500 / 300, ordered by date) and `truncated` is true when any cap was hit |

## Saved views (ADR-096)

Private per-user filter sets for the Test Cases, Defects, Test Runs, Requirements and Projects lists (the last two added in ADR-124). Any signed-in user; only the owner's views are visible (another user's id is 404). Rate limited.

| Method | Path | Purpose |
|---|---|---|
| GET | /saved-views?list_key= | the caller's views, optionally for one list (`test_cases`, `test_repository` (ADR-132, the all-projects Test Cases page; filters `search, status, priority, projectId, showDeprecated, assignee`, no sort), `defects`, `test_runs`, `requirements`, `projects`) |
| POST | /saved-views | `{list_key, name (1-60), filters, sort?, columns?, is_default?}`. `columns` (ADR-117) is an ordered list of up to 40 column keys (lower-case letters, digits, underscore; de-duplicated; stored and returned as `columns`, null when not set). 422 for an unknown filter key, wrong value type, bad sort, a malformed `columns` list or filters over 2KB; 409 for a duplicate name or more than 25 views for that list |
| PATCH | /saved-views/{id} | rename, change filters, sort or `columns` (send `null` to clear them), set or clear `is_default` (setting it clears the previous default for that list) |
| DELETE | /saved-views/{id} | delete |
| GET | /me/pins | the caller's `{favourites, recents}` (Wave 2.5), each an ordered list of `{type, id, title, url, at}`; any signed-in user, own lists only |
| PUT | /me/pins/{kind} | replace one list (`kind` = `favourites` or `recents`) with `{items: [...]}`. 422 for an unknown type, a `url` that is not an in-app path, a duplicate record, a blank or over-long title, or more than 30 favourites / 8 recents |

Allowed filter keys (string values): test_cases `search, priority, status, assigneeId, moduleId` (+ `sort` such as `title` or `-priority`); defects `projectId, status, severity, priority, labels` (comma-separated lists), `reportedBy, assigneeId, moduleId, testCaseId, createdFrom, createdTo, fixVersion, environment, resolution, search` (+ `sort`: `display_id`, `title`, `severity`, `priority`, `status`, `assignee`, `date_reported`, `created_at`, `fix_version`, optionally `-` prefixed; `columns` as for test cases); test_runs `projectId, activeOnly, overdue` (`true`/`false`); requirements `search`; projects `search, status`. ADR-124: every list also allows `view` (`list`, `board` or `calendar`: the layout the view opens in; a view saved without it leaves the current layout alone; the Phase 4 filters `moduleId` and `executedBy` were already allowed for test cases, `moduleId` for defects).

Additions in ADR-097: the test case list endpoints take `quarantined=any|only|exclude` and every case payload carries `quarantined`, `quarantine_reason`, `quarantined_at`; run creation (`/projects/{id}/test-runs`, `/test-suites/{id}/create-run`, `/test-runs/{id}/cases`) takes `exclude_quarantined` (default false); `/reports/release-readiness` returns `quarantined_count`; `/reports/flaky-tests` rows return `quarantined`. Saved views for test_cases also accept the filter key `quarantined`. `POST /test-suites/{id}/create-run` also takes the optional run context of a hand-made run: `due_date`, `environment_id`, `build_id`, `release_id`; the organization's "require environment and build" setting applies to it as it does to any run.

## Requirements live in tasks (ADR-128)

- `requirements.task_id` is never empty. `POST /projects/{id}/requirements` without `task_id` files the
  requirement under the project's default task, `PATCH /requirements/{id}` with `task_id: null` moves it
  there, and deleting a task moves its requirements there. Responses carry `task_id`, `task_display_id` and
  `task_title`.
- A task has `is_requirements_home` (true for that default task). It is created on first need, one per
  project; it cannot be deleted (409), moved (409) or given sub-tasks (422 on `parent_task_id`), but can be
  edited otherwise.
- The project tab key `requirements` no longer exists. A `nav_config` (project or tenant default) that still
  names it is accepted and the key is dropped. `GET /projects/{id}/requirements` (the paged list) and every
  other requirement endpoint are unchanged; the web app no longer has a Requirements list page.

**Release readiness (ADR-137).** `GET /reports/release-readiness?project_id=` returns figures for the whole project: `scope` is `"project"` and `release_id` / `release_name` are null. An optional `release_id` must be a release of the project (404 otherwise). With it the figures are the release page's own (`/releases/{id}/readiness`): `scope` is `"release"`, `release_id` / `release_name` are set, and every figure uses the release's scope, open-defect and coverage rules, so the report and the release page cannot disagree (audit F20; before, `release_id` changed nothing).

**Projects (ADR-139 to ADR-142).**

- `POST /projects` needs only `name`. `domain`, `manager_name`, `start_date`, `end_date`, `budget` and `region` are optional and may be null in every response; blank text is stored as null, and `PATCH` with null clears them. `priority` defaults to Medium. `domain` must be in the organization's list (422 on `domain`); a project may be saved again with the domain it already has. `template_project_id` (optional) copies that project's tab layout and module tree; 404 or 403 if the caller cannot open it.
- `GET /projects?archived=true` lists archived projects; the default lists active ones. `domain=No domain` selects projects without one. Project payloads carry `archived_at`.
- `POST /projects/{id}/archive` and `/restore` (`project.delete`, Admin or assigned Manager); 409 if already in that state. Any write to an archived project's records answers 409 `project_archived`.
- `GET /settings` returns `project_domains` and `project_domains_customised`; `PATCH /settings` accepts `project_domains` (at most 30, 60 characters each; null returns to the built-in list). `GET /settings/branding` returns `project_domains`.

**Teams (ADR-141).**

| Method | Path | Notes | Who |
|---|---|---|---|
| GET | /teams | teams with their lead and members | `user.manage` or `project.members.manage` |
| POST | /teams | `{name, lead_user_id?, member_ids?}`; 409 if the name is taken, whatever the case | `user.manage` |
| PATCH | /teams/{id} | any of the same; `member_ids` replaces the list | `user.manage` |
| DELETE | /teams/{id} | project memberships stay | `user.manage` |
| POST | /projects/{id}/teams/{team_id} | adds active members not yet on the project; returns `{added, already_members, skipped_inactive}` | `project.members.manage`, Admin or assigned Manager |

**Project roles (ADR-143).** For any request about a project record, the caller's project role there (if set) supplies the permissions and the access tier; organization permissions come from the organization role; an Admin is unaffected. `PATCH /projects/{id}/members/{user_id}/role` refuses Admin (422), a change to one's own role, and a role with permissions the caller lacks on the project (403); `DELETE .../members/{user_id}` refuses removing oneself while holding a project role. Both exceptions do not apply to an organization Admin. `record.contribute` is needed for `POST .../comments`, `DELETE /comments/{id}`, `POST /defects/{id}/attachments`, `DELETE /attachments/{id}`, `PUT /custom-fields/values/...` and the AI actions on records; `generate-test-cases` also needs `testcase.create`; `POST /defects/{id}/retest-result` also needs `testcase.execute`, as do `PATCH /defects/{id}/status` to `Verified` and importing a defect as Verified. `POST /defects`, `POST /test-cases/bulk-update`, `POST /test-cases/bulk-assign-module` and imports check the role on each project they name. System roles: `admin`, `manager`, `tester`, `qa_lead`, `developer`, `viewer`.

**Task planning (ADR-144).** Task payloads and create / update requests carry `task_type` (an organization `task_type` option; cannot be cleared) and `estimate_hours` (decimal string or null).

| Method | Path | Notes | Who |
|---|---|---|---|
| GET | /projects/{id}/backlog | open tasks in backlog order; `limit` (default 200, at most 500), `offset`; `{items, total}` | anyone who can open the project |
| POST | /tasks/{id}/rank | `{before_task_id}`: place the task immediately before that one, or at the end with null | `task.manage` |

**Milestones (ADR-145).** Task payloads carry `milestone_id` and `milestone_name`; create / update accept `milestone_id` (null clears it; 422 for another project's milestone or for joining a completed one) and `GET /tasks` filters by it.

| Method | Path | Notes | Who |
|---|---|---|---|
| GET | /projects/{id}/milestones | by due date, undated last; each with `task_count`, `done_count`, `estimate_hours`, `done_estimate_hours` | anyone who can open the project |
| POST | /projects/{id}/milestones | `{name, description?, due_date?}`; 409 if the name is taken | `planning.manage` |
| PATCH | /milestones/{id} | any of the same, and `completed` (boolean) | `planning.manage` |
| DELETE | /milestones/{id} | its tasks stay, in no milestone | `planning.manage` |

**Sprints (ADR-146).** Task payloads carry `sprint_id` and `sprint_name` (create and update do not accept them), `GET /projects/{id}/tasks` filters by `sprint_id`, and the backlog leaves out tasks in a planned or active sprint.

| Method | Path | Notes | Who |
|---|---|---|---|
| GET | /projects/{id}/sprints | active, then planned by start date, then closed latest first; each with `task_count`, `done_count`, `estimate_hours`, `done_estimate_hours` | anyone who can open the project |
| GET | /sprints/{id} | the same plus `totals` (`planned`, `added`, `removed`, `completed`, `unfinished`, each `{count, hours}`) and `tasks` | anyone who can open the project |
| POST | /projects/{id}/sprints | `{name, goal?, start_date, end_date}` | `planning.manage` |
| PATCH | /sprints/{id} | any of the same; 409 once closed | `planning.manage` |
| DELETE | /sprints/{id} | planned only (409 otherwise); its tasks return to the backlog | `planning.manage` |
| POST | /sprints/{id}/start | 409 if not planned, or another sprint is active | `planning.manage` |
| POST | /sprints/{id}/close | `{move_unfinished_to}` (required): a planned sprint of the project, or null for the backlog; 409 unless active | `planning.manage` |
| PUT | /tasks/{id}/sprint | `{sprint_id}` or null; 422 for a finished task, a closed sprint or another project's; 409 removing a task from a closed sprint | `planning.manage` |

**Dependencies (ADR-147).** Task payloads carry `open_dependency_count` (tasks it depends on that are not done); the task detail adds `depends_on` and `blocks`, each `{task_id, display_id, title, status}`. No status change is refused because of a dependency.

| Method | Path | Notes | Who |
|---|---|---|---|
| POST | /tasks/{id}/dependencies | `{depends_on_task_id}`; adding an existing link changes nothing; 422 for itself or another project's task; 409 for a circle or an ancestor / sub-task; returns the task detail | `task.manage` |
| DELETE | /tasks/{id}/dependencies/{depends_on_task_id} | 404 if there is no such link; returns the task detail | `task.manage` |

**Requirement details (ADR-148).** Requirement payloads add `display_id`, `requirement_type`, `priority`, `status` (`draft`, `approved`, `retired`), `owner_id`, `owner_name` and `row_version`. Create and update accept `requirement_type`, `priority`, `status` and `owner_id` (422 for a value not on the organization's list or an owner who is not an active project member). `PATCH /requirements/{id}` accepts `expected_version` (409 `stale_write`), makes a new version only when the wording differs, and returns an approved requirement to `draft` when its wording changes unless the request retires it. `DELETE /requirements/{id}` keeps the record's history; afterwards every requirement endpoint answers 404 for it. `field_options` has the keys `requirement_type` and `requirement_priority`.

**Acceptance criteria and the project list (ADR-149).** Requirement and version payloads carry `acceptance_criteria` (strings, in order). Create accepts it; update replaces the whole list when sent (`[]` removes them) and keeps it otherwise; 422 for a blank or over-long entry or more than 50. `GET /projects/{id}/requirements` also filters by `q` (text in the title or number), `status`, `requirement_type`, `priority`, `owner_id`, `covered` and `needs_review`.

**Links and review (ADR-150).** Requirement payloads add `review_count`; each linked test case adds `covers_version_number` (null: linked before versions were recorded) and `needs_review`. `GET /test-cases/{id}/requirements` adds `display_id`, `status` and `needs_review`. Coverage reports leave retired requirements out and add `retired_requirements` and `requirements_needing_review`; matrix entries add `display_id`, `status` and `review_count`, and the report `retired_requirements`.

| Method | Path | Notes | Who |
|---|---|---|---|
| POST | /requirements/{id}/test-cases/{test_case_id}/confirm | `{version_number}`: the case covers the current wording; 409 `stale_write` if that is not the current version, 404 if not linked; returns the requirement | `requirement.manage` |

**Requirement import (ADR-151).** The standard import endpoints exist for requirements too, with the same behaviour and responses as for test cases and defects: `GET /requirements/import-template.xlsx`, `GET /requirements/import-template.csv`, `POST /requirements/import/preview` (multipart `file` and `project_id`), `GET /requirements/import/preview/{token}/rows`, `POST /requirements/import/commit` (`{token, mode}`) and `GET /requirements/import/status/{job_id}`. All need `requirement.manage` on the project. Test case, defect and requirement imports now refuse a project the person may not see (403) by access tier, not by role name.

**Run context (ADR-152).** Test run payloads (`TestRun`, list items) carry `environment_id`, `environment_name`, `build_id`, `build_name`, `release_id` and `release_name` (null when not recorded). `POST /projects/{id}/test-runs` accepts `environment_id`, `build_id` and `release_id` (422 when not found in the tenant or project, or when the release differs from the build's; required `environment_id` and `build_id` when the organization requires them). `PATCH /test-runs/{id}` accepts the same, null clearing, until the run is finished, including after execution has started; `name` and `run_type` stay locked then. Builds carry `release_id`; `POST /projects/{id}/builds` accepts it and `PATCH /builds/{id}` `{release_id}` changes it (409 once runs used the build). Deleting a build, release or environment that runs used answers 409. `GET`/`PATCH /settings` carry `require_run_environment_build`.

**Plans (ADR-153).** Plan payloads and create / update requests carry `owner_id` (and `owner_name`), `start_date`, `end_date`, `status` (`draft`, `active`, `complete`) and `exit_criteria`; 422 for a backwards range or an owner who is not an active project member.

| Method | Path | Notes | Who |
|---|---|---|---|
| POST | /test-runs/{id}/cases/assign | `{test_run_case_ids (1 to 500), assigned_to?, due_date?}`: only what is sent changes, null clears; all or nothing; 409 on a finished run, 422 if a case is not in the run | `testrun.create` |

**CI (ADR-155).** `POST /ci/{tenant_id}/webhooks/test-results` accepts optional `environment` and `build` (names); an unknown name rejects that result with a detail, others in the batch are unaffected.

**Fix, release and build (ADR-156).** Defect payloads carry `target_release_id`, `target_release_name`, `fixed_in_build_id` and `fixed_in_build_name`. Create and `PATCH /defects/{id}` accept `target_release_id` and `fixed_in_build_id` (null clears; 422 for another project's release or build, or for a build that belongs to a release different from `fixed_in_release_id`). `PATCH /defects/{id}/status` and `POST /defects/{id}/retest-result` answer 403 to someone who marked the defect Fixed and tries to verify or close it (Admin excepted). `GET`/`PATCH /settings` carry `require_verify_before_close`; when on, Retest to Closed answers 409 and a passed retest marks the defect Verified.

**Release readiness and sign-off (ADR-157).**

| Method | Path | Notes | Who |
|---|---|---|---|
| GET | /releases/{id}/readiness | figures for the release's scope (`scope`, `tasks_done`, `requirements_covered`, `cases`, `defects`). The scope's defects are those that target the release, are fixed in it, or were found in one of its runs (`test_run_id`) or against one of its tasks (`task_id`). `defects` has `open_total` / `open_critical` (open statuses only) plus `awaiting_verification` (Fixed, Verified) and `deferred`, shown but not counted as open. `requirements_covered` counts a requirement only when an approved test case is linked (audit F5, F19), the checklist, the newest sign-off and `can_sign_off` | anyone who can open the project |
| GET | /releases/{id}/scope/{kind} | the records behind a number; `kind` is `tasks`, `requirements`, `runs`, `plans`, `defects` or `cases`; `limit` (at most 500), `offset` | anyone who can open the project |
| GET | /releases/{id}/sign-offs | newest first, with the snapshot; the newest has `scope_changed_since` | anyone who can open the project |
| POST | /releases/{id}/sign-off | `{note?, override_reason?}`; 422 `override_reason` when checklist items or critical defects are open and no reason is given; 409 for a cancelled release | `release.signoff` |
| POST | /releases/{id}/checklist | `{text}` | `planning.manage` |
| PATCH / DELETE | /release-checklist/{id} | `{text?, done?}` | `planning.manage` |

**Allocations, time and workload (ADR-158).**

| Method | Path | Notes | Who |
|---|---|---|---|
| GET | /projects/{id}/allocations | all for those who see everyone, otherwise the caller's | anyone who can open the project |
| POST | /projects/{id}/allocations | `{user_id, hours_per_week, start_date, end_date}`; the response has `warnings` (weeks over capacity across projects) | `project.members.manage` |
| PATCH / DELETE | /allocations/{id} | | `project.members.manage` |
| POST | /tasks/{id}/work-logs | `{work_date, hours, note?}`; 422 for a future day, under 0.25 or over 24 hours, or over 24 on the day | `worklog.record` |
| GET | /tasks/{id}/time | `total_hours`, `estimate_hours`, and `entries` (the caller's own unless allowed to see everyone; `entries_hidden`) | anyone who can open the project |
| PATCH / DELETE | /work-logs/{id} | the author's own only; others' answer 404 | `worklog.record` |
| GET | /projects/{id}/work-logs | `user_id`, `start`, `end`, `limit`, `offset`; the caller's own unless allowed to see everyone | anyone who can open the project |
| GET | /projects/{id}/workload | `start`, `weeks` (1 to 26); per person and week `allocated_hours`, `logged_hours`; `own_only` | anyone who can open the project |

`GET`/`PATCH /settings` carry `weekly_capacity_hours`.

**Metrics, presets and delivery reports (ADR-159).** `GET /metrics`, `GET /dashboard-presets`, `GET /projects/{id}/reports/sprints?count=`, `GET /sprints/{id}/report`, `GET /projects/{id}/reports/release-focus`, `GET /projects/{id}/reports/fix-loop`. The last four follow project access and the hidden-reports switch. The report builder sources requirements, sprints, releases and work_logs are listed by `GET /report-builder/sources`.

## Global test case library (ADR-163)

Platform Admin (platform session; routes under `/platform`):

| Method | Path | Notes |
|---|---|---|
| GET | /platform/global-library/test-cases | `search`, `domain`, `product`, `module`, `priority`, `test_type`, `status` (draft, published, retired), `sort` (updated, id, domain), `page`, `page_size` (max 100); shows the newest version of every case |
| POST | /platform/global-library/test-cases | domain, optional product, sub_product, module, submodule, the test case fields and at least one step; creates a draft (version 1); 422 for a title under 5 characters, a blank domain, no steps or an unknown priority |
| GET | /platform/global-library/test-cases/{id} | `current_version`, `draft_version`, `versions` (published, newest first); 404 |
| PATCH | /platform/global-library/test-cases/{id} | only the fields sent change; edits the draft, or opens version n+1 as a draft on a published case; an explicit null clears an optional position field; 409 on a retired case, 422 when nothing is sent |
| POST | /platform/global-library/test-cases/{id}/publish | the draft becomes the current published version; 409 when there is no draft |
| POST | /platform/global-library/test-cases/{id}/retire | 409 unless published; hidden from tenants, copies kept |
| POST | /platform/global-library/test-cases/{id}/restore | 409 unless retired |
| PATCH | /platform/plans/{code} | now also `global_library_enabled` |

Tenant (read-only): `GET /repository/global/test-cases` (same filters except status; published cases only), `GET /repository/global/test-cases/{id}` (the published version only; 404 for a draft, retired or unknown id) and `GET /repository/global/facets` (counts by domain, product, module, priority and test type). All need `repository.global.view`; answer 403 `forbidden` when the organization's plan does not include the library. Row-level security shows tenants published content only whatever the query says.

## Test case repository (ADR-164)

All under `/repository`; no project. `Who` is the permission.

| Method | Path | Notes | Who |
|---|---|---|---|
| GET | /hierarchy | `domains`, `products` (with `parent_id` for sub-products), `modules` (with `parent_id` for submodules), each with a rolled-up `case_count`; `unclassified_count` | `repository.view` |
| POST | /domains, /products, /modules | `{name, description?}`; products also `domain_id`, `parent_id?`; modules `product_id`, `parent_id?`; 409 for a duplicate name at that level (case-insensitive), 422 when a sub-product or submodule crosses its parent's domain or product | `repository.create` |
| PATCH | /domains/{id}, /products/{id}, /modules/{id} | rename or describe; 409 on a clash | `repository.edit` |
| DELETE | /domains/{id}, /products/{id}, /modules/{id} | `{deleted: true}`; 409 while it has children or test cases | `repository.edit` |
| GET | /test-cases | `search` (id, title, requirement), `domain_id`, `product_id` (includes sub-products), `module_id` (includes submodules), `unclassified`, `status`, `priority`, `test_type`, `automation_status`, `source` (`global` or `own`), `sort` (created, id, title, priority), `page`, `page_size` (max 100) | `repository.view` |
| POST | /test-cases | the project test case template (title, priority, steps, description, preconditions, test data, expected result, postconditions, scenario, test type, severity, automation status, environment, requirement ref) plus `repo_domain_id`, `repo_product_id`, `repo_module_id`; created as a draft; only title, priority and a step are required | `repository.create` |
| GET | /test-cases/{id} | with steps; 404 for a project case or another organization's | `repository.view` |
| PATCH | /test-cases/{id} | fields sent change; the position is replaced as a set; `expected_version` gives 409 `stale_write`; a content change on an approved case forks a version and returns it to draft; 409 when deprecated | `repository.edit` |
| DELETE | /test-cases/{id} | soft delete, `{deleted: true}` | `repository.edit` |
| POST | /test-cases/bulk | `{action: update or delete, test_case_ids (1-200), priority?, repo_*_id?}`; per-case result | `repository.edit` |
| POST | /copy-from-global | `{global_case_ids (1-100), copy_again?}`; result per case `copied`, `already_copied` or `unavailable`; 403 when the plan has no library | `repository.global.copy` |

The project routes (`/test-cases/{id}` and the rest) never see a repository case and answer 404 for one.

**A tester sees only their own allocations (ADR-182).** For a tester-tier user without `repository.edit` or `repository.approve` (an approver must see the cases waiting for them), `GET /hierarchy`, `GET /test-cases`, `GET /test-cases/{id}` and its `/versions`, `/versions/compare` and `/approvals` return only what was allocated to them: the list and counts cover just those cases, the tree is pruned to the branches that hold one, and any other case answers 404. Suites, analytics, the approvals inbox, approval settings and the global library answer 403 for that user. Admin, Manager and QA Lead are unaffected.

## Repository review, versions and approval (ADR-165)

Under `/repository`. `Who` is the permission.

| Method | Path | Notes | Who |
|---|---|---|---|
| POST | /test-cases/{id}/submit | draft to ready_for_review, or published at once when the mode is `none`; 422 naming each missing mandatory field; 409 unless a draft | `repository.edit` (and `repository.publish` in mode `none`) |
| POST | /test-cases/{id}/approve | `{comment?, expected_version?}`; decides the current step; 403 for the submitter, for someone who already decided an earlier step, or for the wrong role; 409 when nothing is pending | `repository.approve` |
| POST | /test-cases/bulk-review | ADR-180: `{action: submit or approve, test_case_ids (1-200) or scope: {level: all, domain, product or module, id?}, include_drafts?}`; a scope takes the drafts (submit) or the cases waiting for review (approve) in it, sub-nodes included; with `include_drafts` the drafts are submitted then approved. Each case follows the single-case rules; at most 500 cases per call: `skip?` passes over the first matching cases (those an earlier batch could not move), and `remaining` says how many are left, so the caller repeats until it is 0; returns `{succeeded, failed, items: [{test_case_id, ok, error}], remaining}` | `repository.edit`; approving also needs `repository.approve` (403 without it) |
| POST | /test-cases/{id}/reject | `{reason}` (3 to 2000 characters); back to draft | `repository.approve` |
| POST | /test-cases/{id}/withdraw | the submitter or an Admin | `repository.edit` |
| POST | /test-cases/{id}/deprecate | approved only | `repository.publish` |
| POST | /test-cases/{id}/archive, /restore | 409 while under review, or when already so | `repository.edit` |
| GET | /test-cases/{id}/approvals | every review with its decisions and reasons, newest first; `can_decide` for the caller | `repository.view` |
| GET | /test-cases/{id}/versions | every version with its steps and approval time | `repository.view` |
| GET | /test-cases/{id}/versions/compare | `from_version`, `to_version`; title, description, steps and `field_changes` | `repository.view` |
| GET | /test-cases/{id}/history | the audit events of the case | `repository.audit.view` |
| GET | /approvals | pending reviews; `mine=true` keeps those the caller may decide now | `repository.view` |
| GET | /settings/approval | `{mode, steps: [{order, name, role_id, role_name}]}`; `single` when never configured | `repository.view` |
| PUT | /settings/approval | `{mode, steps}`; none takes no steps, single at most one, multi 2 to 5; every role must hold `repository.approve`; 422 otherwise | `repository.settings.manage` |
| GET | /settings/approval/roles | the roles a step may name | `repository.settings.manage` |

`GET /test-cases` also takes `archived=true`. `GET /test-cases/{id}` and every action above return the case with `current_approval` (the review in progress, or the latest finished one so a rejection reason stays visible). A content change to a case under review answers 409; to an approved case it creates the next version.

## Repository import and export (ADR-166)

Under `/repository`; no project.

| Method | Path | Notes | Who |
|---|---|---|---|
| GET | /import-template.xlsx, /import-template.csv | the 22-field template plus Domain, Product, Sub-product; instructions and allowed values in the workbook | `repository.import` |
| POST | /import/preview | multipart `file` (.csv or .xlsx, 10 MB, 20,000 rows) and optional `column_map` (JSON, header to field key); nothing is written; returns the token (30 minutes), `totals`, `update_candidates`, `duplicates`, `mapping` (per header: `field`, `match` exact, similar or manual, `treatment` field, extra, skipped or ignored, `sheets`), `sheets` (name, status used or skipped, rows, header row, reason), `unknown_columns`, `positions_to_create` and the first rows (a row of a multi-sheet workbook has `sheet`); **eight columns are mandatory** (ADR-172: Test Case ID, Domain, Product, Module, Scenario Description, Description, Test Steps, Expected Result; a file that lacks one is previewed with `missing_columns` and cannot be committed, 422), every other column is optional and in any order; every sheet with them is read, merged cells are filled down, a test case over several rows (one step per row) is combined, columns are matched by name, and a column that matches no field goes into the description (ADR-171); `column_map` values are a field key, `__extra__` or `__skip__`; 422 for a bad mapping, a file with no data rows or an unreadable file | `repository.import` |
| GET | /import/preview/{token}/rows | `status` (all, valid, warning, error, issues), `offset`, `limit` | `repository.import` |
| GET | /import/preview/{token}/errors.csv | the preview's errors and warnings as CSV | `repository.import` |
| POST | /import/commit | `{token, mode (all_or_nothing or skip_invalid), update_existing, skip_duplicates}`; `created`, `updated`, `skipped`, `failed` and the list of rows not imported (`kind` error or skipped); above the threshold `{async: true, job_id, history_id}`; 422 when errors block `all_or_nothing`, or `update_existing` without `repository.edit` is 403; a token is single use (409) and belongs to the person who previewed | `repository.import` |
| GET | /import/status/{job_id} | a background import; only its creator | `repository.import` |
| GET | /import/history | executed imports, newest first (`page`, `page_size`) | `repository.import` |
| GET | /import/history/{id}/errors.csv | rows that were not imported, with the reason | `repository.import` |
| POST | /export | `{format (xlsx or csv), filters (the list's filters), test_case_ids (up to 5000)}`; answers the history row: `succeeded` (download now) or `queued` with `async: true`; 422 when nothing matches | `repository.export` |
| GET | /export/{id} | status; `downloadable` while the file is kept | `repository.export` |
| GET | /export/{id}/download | the file; the person who made it or an Admin, otherwise 404; 403 while not ready | `repository.export` |
| GET | /export/history | all exports of the organization | `repository.export` |

`POST /import/preview` and `/import/commit` and `/export` are limited to 10 a minute.

## Repository suites (ADR-167)

Under `/repository/suites`.

| Method | Path | Notes | Who |
|---|---|---|---|
| GET | / | `search`, `collection`, `archived`, `page`, `page_size`; each suite with `case_count` and `allocatable_count` | `repository.view` |
| GET | /collections | collection names with the number of live suites (null = none) | `repository.view` |
| POST | / | `{name (3-120), description?, collection?, test_case_ids, note?}`; 409 for a name in use, 422 for duplicates, unknown, archived, deleted or project cases | `repository.suite.manage` |
| GET | /{id} | `version` for an older version; each case with `problem` and `allocatable` | `repository.view` |
| PATCH | /{id} | name, description, collection (no new version); 409 when archived | `repository.suite.manage` |
| PUT | /{id}/cases | `{test_case_ids (ordered), note?, expected_version?}`; a different list is a new version; 409 `stale_write` | `repository.suite.manage` |
| GET | /{id}/versions | newest first, with note, author and size | `repository.view` |
| GET | /{id}/versions/compare | `from_version`, `to_version`: `added`, `removed`, `reordered`, `unchanged` | `repository.view` |
| POST | /{id}/versions/{n}/restore | a new version from version n | `repository.suite.manage` |
| POST | /{id}/archive, /{id}/restore | 409 when already so, or when a restore clashes with a live name | `repository.suite.manage` |

## Allocation and workload (ADR-168)

Under `/repository`.

| Method | Path | Notes | Who |
|---|---|---|---|
| POST | /allocations | `{project_id, name, priority, start_date?, due_date?, note?, suites: [{suite_id, test_case_ids?}], scopes?: [{level: domain, product or module, id}] (ADR-179: the approved live test cases in that node, sub-nodes included), test_case_ids, assignment: {strategy none, round_robin, least_loaded, manual or each (ADR-173: the whole set to every tester, one allocation and run per tester, returns the first with `group_id`, `group_size`), assignee_ids, manual}, skip_unavailable?, run_type?, environment_id?, build_id?, release_id?}`; creates the project copies, the run, the items and the assignments in one transaction; the answer lists `excluded`, `copies_created`, `copies_refreshed`, `warnings`; 409 for unapproved, archived or deleted cases (unless skipped) or an archived project; 403 for a project the caller is not assigned to; 422 for testers who are not active members able to execute, a past due date or a bad plan | `allocation.create` (and `allocation.assign` when assigning) |
| POST | /allocations/preview | the same request (`allow_claim`, `claim_cap`: testers may claim unassigned test cases, ADR-176; `duplicates`: `block` refuses with 409 when a tester already holds a case open in the project, `skip` leaves it out, `allow`; ADR-174); returns what would happen and saves nothing (read-only: a few set-based reads, no copies or runs are made, ADR-183) | `allocation.create` |
| GET | /allocations | `project_id`, `status` (active, completed or cancelled), `assignee_id`, `group_id`, `suite_id` (allocations that took test cases from that suite, ADR-178), `search`, `page`; only projects the caller can see; progress per allocation | `allocation.view` |
| GET | /allocations/{id} | items with repository version and `repo_current_version`, suite and version, tester, status, due date and `overdue` | `allocation.view` |
| PATCH | /allocations/{id} | name, priority, dates, note; 409 when cancelled | `allocation.create` |
| POST | /allocations/{id}/cancel | ignores the cases nobody started | `allocation.create` |
| POST | /allocations/{id}/assign | `{item_ids?, assignment}`; unassigned items only; skipped ones are listed | `allocation.assign` |
| POST | /allocations/{id}/reassign | `{item_ids? or from_user_id, assignment, reason?}`; strategy `none` takes them back; executed cases are skipped | `allocation.reassign` |
| GET | /allocations/{id}/history | every assignment, current and ended | `allocation.view` |
| GET | /allocations/groups/{id} | a group (ADR-173): every member allocation with testers and progress, total progress, status | `allocation.view` |
| POST | /allocations/groups/{id}/cancel | cancels every active member; 409 when none is active | `allocation.create` |
| GET | /claimable | unassigned, unstarted test cases of active allocations that allow claiming, in the caller's projects, with how many they hold and the cap (ADR-176) | `testcase.execute` |
| POST | /allocation-items/{test_run_case_id}/accept | the assignee confirms; idempotent; 403 when not theirs, 409 when the allocation is over | `testcase.execute` |
| POST | /allocation-items/{test_run_case_id}/decline | `{reason}` (3 to 500 characters); an unstarted test case goes back unassigned and the allocator is told; 409 once started | `testcase.execute` |
| POST | /allocation-items/{test_run_case_id}/claim | takes an unassigned test case of an allocation with `allow_claim`; 403 when not allowed, 409 when taken, over the cap or already held elsewhere | `testcase.execute` |
| GET | /allocations/testers | `project_id`: members who may execute there, with open and overdue counts | `allocation.view` |
| GET | /workload | optional `project_id`; open, in progress, overdue, due in 7 days, completed in 30 days and active allocations per tester; `warn_over` | `allocation.view` |

## Execution of allocated work (ADR-169)

No new routes. `GET /my-work/run-cases` items gain `allocation_id` and `allocation_name` (null unless allocated). `GET /test-run-cases/{id}/context` gains `allocation_id`, `allocation_name`, `source_repo_version` (null for cases not copied from the repository) and `repo_current_version`.

## Repository trash (ADR-186)

| Method | Path | Notes | Who |
|---|---|---|---|
| GET | /repository/test-cases/trash | deleted repository cases, newest first: `{items: [{id, display_id, title, priority, status, module, deleted_at, deleted_by_name}], total}`; `page`, `page_size` | `repository.edit` |
| POST | /repository/test-cases/{id}/undelete | brings a deleted case back (Unclassified if its module, product or domain is gone); audited `repository.testcase.undeleted`; 404 for an unknown or other organization's id | `repository.edit` |

Notification entity type `repository_case` is added; `GET /search` also matches display ids and treats `%` and `_` literally.

## Repository analytics (ADR-170)

| Method | Path | Notes | Who |
|---|---|---|---|
| GET | /repository/analytics | `{repository: {total, archived, by_status, pending_approvals, domains, health, reuse}, allocation: {...} or null}`; `allocation` is null without `allocation.view` and covers the caller's visible projects only | `repository.view` |
