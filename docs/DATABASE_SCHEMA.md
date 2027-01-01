# Database Schema — Q-Vera v2.4

PostgreSQL. All PKs are `UUID DEFAULT gen_random_uuid()` (pgcrypto/`uuid-ossp`). All tenant-owned tables carry `tenant_id UUID NOT NULL REFERENCES tenants(id)` and a Row-Level Security policy (ADR-007). All timestamps are `TIMESTAMPTZ` (UTC) unless noted (ADR-013). Every schema change ships as an Alembic migration — no destructive change without an explicit migration + backfill plan.

## Platform-level tables (no tenant_id, no RLS)

### `tenants`
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| name | TEXT NOT NULL | |
| status | TEXT NOT NULL CHECK IN ('pending','approved','suspended') | |
| default_currency_code | CHAR(3) NOT NULL DEFAULT 'USD' | ADR-013 |
| default_timezone | TEXT NOT NULL DEFAULT 'UTC' | ADR-013 |
| primary_domain | TEXT NULL CHECK IN ('Motor','Health','Travel','Life','Property','Other') | BRD gap Phase 4, ADR-073 (migration `c9d0e1f2a3b4`). Optional primary insurance domain chosen at signup / in Settings; only pre-selects a new project's Domain, never restricts it. NULL = not set |
| brand_rename_allowed | BOOLEAN NOT NULL DEFAULT false | ADR-219 (migration `c9e3a5b7d1f4`). Set by a platform admin only; when false the tenant admin cannot set `brand_display_name`. |
| workspace_config | JSONB NULL | ADR-125 (migration `a6c8e0b2d4f7`): the tenant's workspace defaults `{sidebar: {order, hidden}, project_tabs: {order, hidden}, view_modes: {list_key: [modes]}, sidebar_layout: 'areas'|'lifecycle'|'single'}` (`sidebar_layout` added in Wave 2.6, no migration: stored inside the same JSON, absent means the default, `single` since ADR-241) (sidebar entries, default project tabs, list views). NULL = built-in defaults; validated by the API (`schemas/workspace.py`). Covered by the existing tenants RLS |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |

### `platform_admins`
Bootstrap-only (ADR-008). Not a tenant role.
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| email | CITEXT UNIQUE NOT NULL | |
| password_hash | TEXT NOT NULL | Argon2id |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |
| failed_login_count | SMALLINT NOT NULL DEFAULT 0 | password-failure lockout (ADR-052) |
| locked_until | TIMESTAMPTZ | set by password **or** MFA lockout |
| is_active | BOOLEAN NOT NULL DEFAULT true | |
| mfa_secret_encrypted | TEXT | Fernet ciphertext of the base32 TOTP secret; never plaintext (ADR-074). While `mfa_enabled_at` is NULL it is only a *pending* enrolment secret |
| mfa_enabled_at | TIMESTAMPTZ | NULL = MFA not enrolled; set when the first code is confirmed |
| mfa_last_used_step | BIGINT | highest accepted TOTP time step -- a code is single-use (replay protection) |
| mfa_failed_count | SMALLINT NOT NULL DEFAULT 0 | wrong TOTP/recovery/enrolment codes since the last success; 5 locks the account |
| enrolment_code_hash | TEXT | ADR-080, migration `a7e3c1d9b2f4`. SHA-256 of the one-time enrolment code (plaintext shown once, never stored). NULL = no code (enrolled, or none issued). Cleared when enrolment completes |
| enrolment_code_expires_at | TIMESTAMPTZ | ADR-080. Code is invalid at or after this time (`PLATFORM_ENROLMENT_CODE_TTL_HOURS`, default 24) |
| password_reset_code_hash | TEXT | ADR-081, migration `b4d8f2a6c1e9`. SHA-256 of the one-time password-reset code issued by another admin (plaintext shown once, never stored). NULL = no reset pending; while set the old password cannot sign in. Cleared when the reset completes or an operator sets the password |
| password_reset_code_expires_at | TIMESTAMPTZ | ADR-081. Code is invalid at or after this time (`PLATFORM_PASSWORD_RESET_CODE_TTL_HOURS`, default 24); an expired unused code still blocks the old password until re-issued |

### `platform_sessions` (ADR-074)
Server-side Platform Admin session. No tenant column, no RLS (platform table, same grants as `platform_admins`).
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| admin_id | UUID FK platform_admins ON DELETE CASCADE | indexed |
| token_hash | TEXT UNIQUE NOT NULL | SHA-256 of the cookie token; the raw token is never stored |
| stage | TEXT NOT NULL | `password_ok` (grants no API access) \| `mfa_verified` |
| created_at / last_seen_at | TIMESTAMPTZ | idle timeout (`PLATFORM_SESSION_IDLE_MINUTES`, default 1440) is measured from `last_seen_at`, which is rewritten at most once a minute (ADR-083) |
| expires_at | TIMESTAMPTZ NOT NULL | absolute: 10 min for `password_ok`, 8 h for `mfa_verified` |
| mfa_verified_at | TIMESTAMPTZ | |
| revoked_at | TIMESTAMPTZ | logout, deactivation, password change, MFA reset, lockout |
| ip_address | TEXT | sign-in IP; compared on every request only when `PLATFORM_SESSION_BIND_IP` is on (ADR-083) |
| user_agent | TEXT | display string truncated to 120 characters; never used for checks |
| ua_hash | TEXT | ADR-083, migration `d6f0b4c8e2a3`: SHA-256 of the sign-in User-Agent; a mismatch revokes the session and is audited `session_binding_failed`. NULL on sessions created before the migration (check skipped) |
| step_up_at | TIMESTAMPTZ | ADR-083: last TOTP / recovery-code verification on this session (set at MFA sign-in and by `POST /platform/auth/step-up`); sensitive actions need it within `PLATFORM_STEP_UP_MINUTES` (default 5) |

### `platform_audit_events` (ADR-082)
Insert-only, hash-chained audit trail for the Platform Admin plane. No tenant column, no RLS; the app role has SELECT + INSERT only (UPDATE/DELETE/TRUNCATE revoked). No FK to `platform_admins`, so rows outlive admin changes. Migration `c5e9a3b7d1f2`.
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | generated by the app and part of the hashed payload |
| created_at | TIMESTAMPTZ NOT NULL | strictly increasing along the chain; indexed with `id` |
| event_type | TEXT NOT NULL | e.g. `login_failed`, `mfa_success`, `admin_created`; indexed |
| actor_admin_id | UUID | NULL for a failed sign-in with an unknown email |
| actor_email | TEXT | normalised (trimmed, lower-case, max 254) |
| target_admin_id | UUID | admin acted upon, for management events |
| ip | TEXT | caller IP from the request; NULL for CLI |
| outcome | TEXT NOT NULL | CHECK `success` \| `failure` |
| details | JSONB | whitelisted scalar keys only (`reason`, `method`, `source`, `target_email`, `status`) |
| prev_hash / record_hash | TEXT NOT NULL | SHA-256 chain, genesis `0` x 64; writers serialised by an advisory lock |

### `audit_chain_checkpoints` (ADR-085)
HMAC-signed anchors over the head of a hash chain (GAP-01 mitigation). Holds ids, counts and hashes only, never audit content, so there is no RLS; the API filters by `scope`. No FK to `tenants`, so rows outlive a tenant. The app role has SELECT + INSERT only (UPDATE/DELETE/TRUNCATE revoked). Migration `e7a1c5d9b3f4`.
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| scope | TEXT NOT NULL | `platform` or `tenant:<uuid>` (CHECK); indexed with `created_at, id` |
| last_record_id | UUID NOT NULL | the anchored `audit_logs` / `platform_audit_events` row (no FK) |
| last_created_at | TIMESTAMPTZ NOT NULL | that row's timestamp |
| record_count | INTEGER NOT NULL | rows of the chain up to and including the anchor |
| head_hash | TEXT NOT NULL | the anchored row's `record_hash` |
| prev_checkpoint_hash | TEXT NOT NULL | previous checkpoint of the same scope, genesis `0` x 64 |
| checkpoint_hash | TEXT NOT NULL | SHA-256 over `scope\|record_count\|head_hash\|prev_checkpoint_hash\|created_at` plus the anchor id and timestamp |
| signature | TEXT NOT NULL | HMAC-SHA256 of `checkpoint_hash` with `AUDIT_CHECKPOINT_HMAC_KEY` (key kept outside the database) |
| created_at | TIMESTAMPTZ NOT NULL | strictly increasing within a scope |

### `platform_admin_recovery_codes` (ADR-074)
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| admin_id | UUID FK platform_admins ON DELETE CASCADE | indexed; UNIQUE (admin_id, code_hash) |
| code_hash | TEXT NOT NULL | SHA-256 of the 80-bit recovery code; plaintext is shown once at enrolment |
| created_at | TIMESTAMPTZ | |
| used_at | TIMESTAMPTZ | NULL = still usable; each code works once |

## Identity & Access (FR-AUTH, FR-ADM-001)

### `roles`
Seeded, fixed set per BRD §3.2 (ADR-014). `tenant_id` nullable — rows are global seed data, not per-tenant.
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| code | TEXT UNIQUE NOT NULL | `admin` \| `manager` \| `tester` |
| name | TEXT NOT NULL | |

### `permissions`
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| code | TEXT UNIQUE NOT NULL | e.g. `project.create`, `testcase.approve`, `defect.close`, `user.erase` (Admin only, ADR-086) |
| description | TEXT | |

### `role_permissions`
| Column | Type | Notes |
|---|---|---|
| role_id | UUID FK roles | PK part |
| permission_id | UUID FK permissions | PK part |

### `users`
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| email | CITEXT NOT NULL | UNIQUE (tenant_id, email) — FR-ADM-001 |
| name | TEXT NOT NULL | pseudonymizable, ADR-009 |
| role_id | UUID NOT NULL FK roles | |
| password_hash | TEXT NOT NULL | Argon2id, never returned by API |
| is_active | BOOLEAN NOT NULL DEFAULT true | |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |
| failed_login_count | SMALLINT NOT NULL DEFAULT 0 | consecutive wrong passwords; reset on a good login or password reset (ADR-212) |
| locked_until | TIMESTAMPTZ NULL | temporary lockout after `LOGIN_MAX_FAILED_ATTEMPTS` wrong passwords, for `LOGIN_LOCKOUT_MINUTES` (ADR-212, migration `d1f3a5c7e9b2`) |
| must_change_password | BOOLEAN NOT NULL DEFAULT false | set by an Admin password reset; copied to `sessions.must_change_password` at sign-in; cleared by the user's next change or a reset by link (ADR-216, migration `b8d2f4a6c0e3`) |
| email_verified_at | TIMESTAMPTZ NULL DEFAULT now() | NULL only for a self-service signup admin who has not used the emailed link; sign-in is refused until set (ADR-216) |
| password_reset_token_hash / password_reset_expires_at | TEXT NULL / TIMESTAMPTZ NULL | SHA-256 of the secret in the emailed reset link and its expiry; cleared when used (ADR-216) |
| email_verification_token_hash / email_verification_expires_at | TEXT NULL / TIMESTAMPTZ NULL | same, for the signup confirmation link (ADR-216) |
| pseudonymized_at | TIMESTAMPTZ NULL | set when the user's personal data is erased (ADR-086, `POST /users/{id}/erase`); exposed in the API as `erased_at`. An erased row has name `Erased user`, email `erased-<hex>@erased.invalid`, `is_active=false` and an unusable password hash; it is never deleted because other rows reference it |

Constraint: application layer must block deleting/deactivating the last active `admin` role user in a tenant (FR-ADM-001).

### `background_jobs`
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | **No RLS** (the worker scans all tenants); every tenant-facing read filters on `tenant_id` explicitly |
| job_type | TEXT NOT NULL | `csv_import`, `standard_import_commit`, `repository_import_commit`, `repository_export`, `tenant_export` |
| payload | JSONB NOT NULL | job input; cleared to `{}` once the job is older than `JOB_RETENTION_DAYS` (ADR-212) |
| status | TEXT NOT NULL DEFAULT 'queued' CHECK IN ('queued','running','succeeded','failed') | |
| attempts | SMALLINT NOT NULL DEFAULT 0 | incremented on each claim; exports are retried up to `JOB_MAX_ATTEMPTS` (ADR-213) |
| error | TEXT NULL | a business message, or a generic "unexpected error" text; raw exception text is only in the server log |
| result | JSONB NULL | for a tenant export `{storage_ref, manifest, size_bytes}`, or `{expired: true}` after retention |
| created_by | UUID NOT NULL FK users | status endpoints of per-user jobs only answer to this user |
| created_at / started_at / finished_at | TIMESTAMPTZ | `started_at` doubles as the reaper's "running since" |
| run_after | TIMESTAMPTZ NULL | retry scheduling: a queued job is not claimed before this time (ADR-213, migration `e2a4c6e8b0d3`) |

### `rate_limit_counters`
| Column | Type | Notes |
|---|---|---|
| key | TEXT PK | slowapi key: client address, route and limit |
| count | INTEGER NOT NULL | hits in the current window |
| expires_at | TIMESTAMPTZ NOT NULL | end of the window; indexed; rows long past it are deleted opportunistically |

`UNLOGGED`, no `tenant_id`, no RLS: a key is a client address and route, never tenant data. Backs the sign-in, MFA, signup and password-link limits so they hold across workers (ADR-216, migration `a7c3e5f1b9d2`). Sessions also gain `must_change_password BOOLEAN NOT NULL DEFAULT false` (ADR-216).

### `service_tokens`
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | embedded in the token: `<id>.<secret>` (ADR-212) |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| name | TEXT NOT NULL | |
| token_hash | TEXT NOT NULL | Argon2 hash of the whole token; never returned |
| scope | TEXT NOT NULL DEFAULT 'ci_results' | the only scope today |
| created_at / last_used_at / revoked_at | TIMESTAMPTZ | revoke sets `revoked_at` |
| expires_at | TIMESTAMPTZ NULL | NULL = never expires (tokens issued before ADR-212); new tokens get now + `SERVICE_TOKEN_TTL_DAYS` |

### `sessions`
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | a label for the session (shown in the session list, used to revoke one). It is **not** the credential (ADR-225) |
| tenant_id | UUID NOT NULL FK tenants | |
| user_id | UUID NOT NULL FK users | |
| token_hash | TEXT NULL UNIQUE | SHA-256 of the random secret in the cookie; the secret is never stored. NULL only on a row issued before ADR-225, accepted by id until it expires |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |
| expires_at | TIMESTAMPTZ NOT NULL | |
| mfa_verified | BOOLEAN NOT NULL DEFAULT false | |
| revoked_at | TIMESTAMPTZ NULL | |

### `mfa_challenges`
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | |
| user_id | UUID NOT NULL FK users | |
| code_hash | TEXT NOT NULL | never store plaintext code |
| delivery_mode | TEXT NOT NULL CHECK IN ('real','simulated') | ADR-011 |
| attempt_count | SMALLINT NOT NULL DEFAULT 0 | lockout at 3, FR-AUTH-003 |
| expires_at | TIMESTAMPTZ NOT NULL | |
| verified_at | TIMESTAMPTZ NULL | |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |

## Project Management (FR-PROJ)

### `projects`
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| name | TEXT NOT NULL | UNIQUE (tenant_id, lower(name)) — FR-PROJ-001 |
| domain | TEXT NOT NULL CHECK IN ('Motor','Health','Travel','Life','Property') | |
| status | TEXT NOT NULL CHECK IN ('On Track','At Risk','Delayed','Completed') | |
| priority | TEXT NOT NULL CHECK IN ('Low','Medium','High','Critical') | |
| manager_name | TEXT NOT NULL | |
| start_date | DATE NOT NULL | |
| end_date | DATE NOT NULL | CHECK (end_date >= start_date) |
| budget | NUMERIC(14,2) NOT NULL CHECK (budget >= 0) | |
| currency_code | CHAR(3) NOT NULL | ADR-013 |
| region | TEXT NOT NULL | free text, GAP open re: enum vs free text |
| owner_id | UUID NOT NULL FK users | |
| nav_config | JSONB NULL | ADR-122: `{order, hidden}` project tab order and hidden tabs, validated by the API against a fixed key list; NULL = default tabs |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |

### `project_members`
| Column | Type | Notes |
|---|---|---|
| project_id | UUID FK projects | PK part |
| user_id | UUID FK users | PK part |
| added_at | TIMESTAMPTZ NOT NULL DEFAULT now() | FR-PROJ-002 |

Index: `(project_id)`, `(user_id)` for "projects assigned to me" queries.

## Test Case Repository & Versioning (FR-TC)

### `test_cases`
The authoring-level document (ADR-001).

`row_version INTEGER NOT NULL DEFAULT 1` (ADR-136, migration `b1d3f5a7c9e2`) moves once per saved change and is compared with a caller's `expected_version`.

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| project_id | UUID NULL FK projects | NULL only for a repository case (ADR-162); `ck_test_cases_scope` ties it to `scope` |
| scope | TEXT NOT NULL DEFAULT 'project' | `project` or `repository` (ADR-162, migration `e5a7c9b1d3f4`). ORM queries see `project` rows only unless they pass `include_repository=True` |
| repo_domain_id | UUID NULL FK repo_domains | repository cases only (`ck_test_cases_repo_position`) |
| repo_product_id | UUID NULL FK repo_products | repository cases only |
| repo_module_id | UUID NULL FK repo_modules | repository cases only |
| title | TEXT NOT NULL CHECK (char_length(title) >= 5) | |
| priority | TEXT NOT NULL CHECK IN ('Low','Medium','High','Critical') | |
| status | TEXT NOT NULL CHECK IN ('draft','ready_for_review','approved','deprecated') | ADR-001 |
| assignee_id | UUID NULL FK users | |
| current_version_id | UUID NULL FK test_case_versions | set after first version created |
| quarantined | BOOLEAN NOT NULL DEFAULT false | manual flaky-test quarantine (ADR-097, migration `d7f3b9a1c5e2`) |
| quarantine_reason | TEXT NULL | required (3-500 chars) when quarantining, cleared on release |
| quarantined_by | UUID NULL FK users | who quarantined it |
| quarantined_at | TIMESTAMPTZ NULL | when |
| created_by | UUID NOT NULL FK users | |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |

### `repo_domains`, `repo_products`, `repo_modules` (ADR-162)
The tenant-level repository hierarchy: Domain > Product (> Sub-product via `parent_id`), Product > Module (> Submodule via `parent_id`). All carry `tenant_id` (RLS), `name`, `description`, `deleted_at` (soft delete), `created_by`, `created_at`. `repo_products.domain_id` and `repo_modules.product_id` are NOT NULL. Live names are unique per parent, case-insensitively (partial unique indexes `uq_repo_domains_name`, `uq_repo_products_name`, `uq_repo_modules_name`); a deleted node frees its name. Project `test_modules` are separate and unchanged.

### `test_case_versions`
Immutable snapshots (ADR-003).
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| test_case_id | UUID NOT NULL FK test_cases | |
| version_number | INTEGER NOT NULL | UNIQUE (test_case_id, version_number) |
| title | TEXT NOT NULL | snapshot of title at this version |
| approved_by | UUID NULL FK users | set when this version was approved |
| approved_at | TIMESTAMPTZ NULL | |
| created_by | UUID NOT NULL FK users | |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |

### `test_case_version_steps`
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | join key everywhere (ADR-002) |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| test_case_version_id | UUID NOT NULL FK test_case_versions | |
| step_number | INTEGER NOT NULL | 1-based, display only, UNIQUE (test_case_version_id, step_number) |
| action | TEXT NOT NULL CHECK (char_length(action) > 0) | |
| expected | TEXT NOT NULL CHECK (char_length(expected) > 0) | |

### `attachments`
Generic, polymorphic (ADR-012).
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| owner_type | TEXT NOT NULL CHECK IN ('test_case','test_case_version','defect','execution_step') | |
| owner_id | UUID NOT NULL | polymorphic, no FK constraint (validated in service layer) |
| file_name | TEXT NOT NULL | |
| mime_type | TEXT NOT NULL | |
| storage_path | TEXT NOT NULL | |
| size_bytes | BIGINT NOT NULL | |
| checksum_sha256 | TEXT NOT NULL | |
| uploaded_by | UUID NOT NULL FK users | |
| uploaded_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |

Index: `(owner_type, owner_id)`.

## Test Execution (FR-EXEC) — normalized per ADR-004

### `test_runs`
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| project_id | UUID NOT NULL FK projects | |
| name | TEXT NOT NULL CHECK (char_length(name) >= 3) | |
| run_type | TEXT NOT NULL CHECK IN ('Regression','Sanity','Smoke') | |
| executed_by | UUID NOT NULL FK users | run creator/owner |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |
| finished_at | TIMESTAMPTZ NULL | set by Finish Run or automatically when every case has a final verdict (ADR-070) |
| paused_at | TIMESTAMPTZ NULL | |
| deleted_at | TIMESTAMPTZ NULL | soft delete (ADR-070, migration `d1e2f3a4b5c6`); every ORM SELECT excludes non-null rows |
| deleted_by | UUID NULL FK users | who deleted it |
| original_run_id | UUID NULL FK test_runs | set on a run created by rerun-failed, points at the source run (ADR-096, migration `c6e2a8f4b1d7`) |

### `test_run_cases`
One row per test case bundled into a run; pins the version (ADR-003).
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| test_run_id | UUID NOT NULL FK test_runs | |
| test_case_id | UUID NOT NULL FK test_cases | |
| test_case_version_id | UUID NOT NULL FK test_case_versions | pinned at creation |
| status | TEXT NOT NULL DEFAULT 'pending' CHECK IN ('pending','in_progress','passed','failed','blocked','ignored') | ADR-001 |
| assigned_to | UUID NULL FK users | |
| due_date | DATE NULL | ADR-123 (migration `e3a5c7d9f1b4`): the assignment-level due date; a run case is overdue when it is past due and still `pending` / `in_progress` in an open run. Partial index `ix_test_run_cases_tenant_due (tenant_id, due_date) WHERE due_date IS NOT NULL` |
| blocked_reason | TEXT NULL | required explanation while status = 'blocked'; cleared on unblock (ADR-070) |
| started_at | TIMESTAMPTZ NULL | |
| completed_at | TIMESTAMPTZ NULL | |

UNIQUE (test_run_id, test_case_id).

### `execution_steps`
One row per step per run-case (ADR-004); the authoritative timing + verdict record (FR-EXEC-002, BR-09).
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| test_run_case_id | UUID NOT NULL FK test_run_cases | |
| test_case_version_step_id | UUID NOT NULL FK test_case_version_steps | the exact pinned step (ADR-002) |
| verdict | TEXT NULL CHECK IN ('pass','fail','ignore') | NULL = not yet executed |
| opened_at | TIMESTAMPTZ NULL | server timestamp when tester began the step |
| closed_at | TIMESTAMPTZ NULL | server timestamp when verdict recorded |
| duration_ms | INTEGER NULL | computed server-side = closed_at - opened_at (ADR-013) |
| executed_by | UUID NULL FK users | |

UNIQUE (test_run_case_id, test_case_version_step_id).

### `step_verdict_totals` (ADR-177)
Counts of recorded step verdicts per project, kept by triggers on `execution_steps` and `test_runs`; read by the dashboard summary instead of scanning steps. Forced RLS; the app role can only SELECT.
| Column | Type | Notes |
|---|---|---|
| tenant_id | UUID NOT NULL | RLS |
| project_id | UUID NOT NULL | |
| verdict | TEXT NOT NULL | pass / fail / ignore |
| shard | SMALLINT NOT NULL | 0-7, spreads concurrent writes; readers sum the shards |
| n | BIGINT NOT NULL | steps with this verdict (runs not deleted) |

PRIMARY KEY (tenant_id, project_id, verdict, shard).

## Defect Management (FR-DEF) — traceability per the 5-dimension requirement in the architecture notes

### `defects`

`row_version INTEGER NOT NULL DEFAULT 1` (ADR-136, migration `b1d3f5a7c9e2`) moves once per saved change and is compared with a caller's `expected_version`.

| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| project_id | UUID NOT NULL FK projects | |
| test_case_id | UUID NULL FK test_cases | NULL for fully standalone defects |
| test_case_version_id | UUID NULL FK test_case_versions | traceable version (architecture note requirement) |
| test_run_id | UUID NULL FK test_runs | |
| test_case_version_step_id | UUID NULL FK test_case_version_steps | replaces raw `stepIndex` (ADR-002) |
| title | TEXT NOT NULL CHECK (char_length(title) >= 5) | |
| severity | TEXT NOT NULL CHECK IN ('Low','Medium','High','Critical') | |
| status | TEXT NOT NULL DEFAULT 'New' CHECK IN ('New','Open','Fixed','Verified','Closed') | §7.2 state machine |
| description | TEXT NULL | |
| reported_by | UUID NOT NULL FK users | |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |
| closed_at | TIMESTAMPTZ NULL | |
| deleted_at | TIMESTAMPTZ NULL | soft delete (ADR-070, migration `d1e2f3a4b5c6`); every ORM SELECT excludes non-null rows |
| deleted_by | UUID NULL FK users | who deleted it |

### `defect_links`
Many-to-many linkage (ADR-005) — supports duplicate defects on one step and one defect spanning multiple references.
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| defect_id | UUID NOT NULL FK defects | |
| linkable_type | TEXT NOT NULL CHECK IN ('execution_step','test_case','defect') | |
| linkable_id | UUID NOT NULL | polymorphic |
| link_type | TEXT NOT NULL DEFAULT 'relates_to' CHECK IN ('relates_to','duplicate_of','caused_by') | |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |

Index: `(linkable_type, linkable_id)`, `(defect_id)`.

### `access_rules` (ADR-092, migration `a9c3e7b1d5f2`)
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| name | TEXT NOT NULL | |
| enabled | BOOLEAN NOT NULL DEFAULT true | |
| rule_type | TEXT NOT NULL CHECK IN ('freeze_window','environment_restriction') | |
| project_id | UUID NULL FK projects | NULL = tenant-wide |
| environment | TEXT NULL | environment_restriction only; case-insensitive match |
| starts_at / ends_at | TIMESTAMPTZ NULL | UTC. freeze_window: the blocked window (both required). environment_restriction: optional ALLOWED window |
| blocked_actions | TEXT[] NOT NULL | permission codes or dotted prefixes, validated against `permissions` on write |
| exempt_roles | TEXT[] NOT NULL DEFAULT '{admin}' | `admin` is always present |
| reason | TEXT NOT NULL | shown to blocked users; not copied into the audit log |
| created_by | UUID NULL FK users | |
| created_at / updated_at | TIMESTAMPTZ NOT NULL | |

Index `ix_access_rules_tenant_enabled (tenant_id, enabled)`. The migration also seeds the `access_rule.manage` permission to the Admin role.

### `saved_views` (ADR-096, migration `c6e2a8f4b1d7`)
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| user_id | UUID NOT NULL FK users | owner; views are private |
| list_key | TEXT NOT NULL CHECK IN ('test_cases','test_repository','defects','test_runs','requirements','projects') | ADR-132 (migration `a7c9e1f3b5d8`) added `test_repository`; ADR-124 (migration `f5b7d9a1c3e5`) widened the check; the view mode (`view` = list / board / calendar) is one more allowlisted key inside `filters`, no new column |
| name | VARCHAR(60) NOT NULL | UNIQUE (user_id, list_key, name) |
| filters | JSONB NOT NULL DEFAULT '{}' | allowlisted keys with string values, max 2KB (validated in the API) |
| sort | VARCHAR(50) NULL | |
| is_default | BOOLEAN NOT NULL DEFAULT false | partial unique index on (user_id, list_key) WHERE is_default |
| created_at, updated_at | TIMESTAMPTZ NOT NULL | |

### `user_pin_lists` (Wave 2.5, migration `f3a9c5e1b7d4`)
A person's favourites and recents, kept on the server so they follow the person between browsers. One row per user and list; the list is replaced as a whole.
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS (forced), index `ix_user_pin_lists_tenant_id` |
| user_id | UUID NOT NULL FK users | owner; the lists are private |
| kind | VARCHAR(20) NOT NULL CHECK IN ('favourites','recents') | UNIQUE (user_id, kind) |
| items | JSONB NOT NULL DEFAULT '[]' | ordered array of `{type, id, title, url, at}`; the API checks the type, an in-app `url`, no duplicates and the caps (30 favourites, 8 recents) |
| updated_at | TIMESTAMPTZ NOT NULL | |

Not locked by project archive (a person's own list; `project_id` is not a column).

### `saved_reports` (ADR-098, migration `e8a4c2f6b9d1`)
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| user_id | UUID NOT NULL FK users | owner |
| name | VARCHAR(80) NOT NULL | UNIQUE (user_id, name) |
| source | TEXT NOT NULL CHECK IN ('test_cases','test_runs','defects') | |
| definition | JSONB NOT NULL | structured definition, validated against the allowlist on write and on every run; never SQL |
| is_shared | BOOLEAN NOT NULL DEFAULT false | shared = read, run and export for the tenant; only owner or Admin edit |
| created_at, updated_at | TIMESTAMPTZ NOT NULL | |

### `dashboards` (ADR-099, migration `f9b3d5a7c1e2`)
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| owner_user_id | UUID FK users | NULL only for the team default (CHECK ties it to `is_team_default`) |
| project_id | UUID NULL FK projects ON DELETE CASCADE | ADR-123 (migration `e3a5c7d9f1b4`): set on a **project dashboard layout**: either one user's own layout of that project (owner set) or the project default (owner NULL, `is_team_default` false). The owner/default CHECK allows that third shape; partial UNIQUE indexes `uq_dashboards_project_user (project_id, owner_user_id)` and `uq_dashboards_project_default (project_id) WHERE owner_user_id IS NULL` allow one layout per user and one default per project. Org dashboards keep `project_id` NULL and never list or open project layouts |
| name | VARCHAR(60) NOT NULL | 1-60 characters |
| is_team_default | BOOLEAN NOT NULL DEFAULT false | partial UNIQUE index on (tenant_id) WHERE is_team_default: one per tenant |
| created_at, updated_at | TIMESTAMPTZ NOT NULL | |

### `dashboard_widgets` (ADR-099, migration `f9b3d5a7c1e2`)
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| dashboard_id | UUID NOT NULL FK dashboards ON DELETE CASCADE | index (dashboard_id, position) |
| widget_type | VARCHAR(40) NOT NULL | fixed catalogue, validated by the API |
| size | CHAR(1) NOT NULL CHECK IN ('S','M','L') | 1, 2, 3 columns of 3 |
| position | INTEGER NOT NULL | order within the dashboard |
| settings | JSONB NOT NULL DEFAULT '{}' | at most 1 KB, validated per widget type (unknown keys rejected) |

## Tasks (ADR-127, migrations `b7d1f3a5c9e2`, `c8e2a4b6d0f1`, `d1f4a6c8e0b3`)

### `task_statuses`
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| code | VARCHAR NOT NULL | UNIQUE (tenant_id, code); lowercase slug, never changes |
| label | VARCHAR NOT NULL | tenant-editable display name |
| category | VARCHAR NOT NULL CHECK IN ('todo','in_progress','done') | the fixed meaning the code relies on |
| color | VARCHAR NULL | `#rrggbb` |
| sort_order | INTEGER NOT NULL DEFAULT 0 | |
| is_default | BOOLEAN NOT NULL DEFAULT false | partial UNIQUE index on (tenant_id) WHERE is_default |

Seeded with To Do (default), In Progress, Done for every existing tenant and at tenant creation.

### `tasks`
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | UNIQUE (id, project_id) so children can reference it |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| project_id | UUID NOT NULL FK projects | |
| parent_task_id | UUID NULL | composite FK (parent_task_id, project_id) -> tasks (id, project_id): a sub-task is in its parent's project |
| depth | INTEGER NOT NULL DEFAULT 0 | CHECK 0..4; CHECK (parent is null and depth = 0) or (parent not null and depth > 0); trigger `trg_tasks_depth`: depth = parent.depth + 1, and a task cannot be moved under itself or its own descendants |
| display_seq / display_id | INTEGER / TEXT NULL | `TASK_000001`; UNIQUE (tenant_id, display_id); immutable (trigger `trg_tasks_display_id_immutable`); counter kind `task` in `entity_counters` |
| title | VARCHAR NOT NULL | CHECK 3..255 characters |
| description | TEXT NULL | |
| status_id | UUID NOT NULL FK task_statuses | |
| priority | VARCHAR NOT NULL DEFAULT 'Medium' | `field_options` key `task_priority`, validated in the service |
| assignee_id | UUID NULL FK users | a member of the project |
| release_id | UUID NULL FK releases | same project; set NULL when the release is deleted |
| start_date / due_date | DATE NULL | CHECK start <= due; a sub-task's due date cannot exceed its parent's (service) |
| completed_at | TIMESTAMPTZ NULL | set while the status category is `done` |
| created_by | UUID NOT NULL FK users | |
| created_at / updated_at | TIMESTAMPTZ NOT NULL | |
| deleted_at | TIMESTAMPTZ NULL | soft delete: every ORM select excludes it (`models/soft_delete.py`) |

Indexes: `ix_tasks_project_parent (project_id, parent_task_id) WHERE deleted_at IS NULL`, `ix_tasks_status`, `ix_tasks_assignee WHERE deleted_at IS NULL`.

### `task_test_case_links`
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS |
| task_id | UUID NOT NULL FK tasks | |
| test_case_id | UUID NOT NULL FK test_cases | same project (service); UNIQUE (task_id, test_case_id); index on test_case_id |
| linked_by / linked_at | UUID FK users / TIMESTAMPTZ | |

### Columns and constraints added elsewhere
- `requirements.task_id`, `defects.task_id` UUID with composite FK `(task_id, project_id) -> tasks (id, project_id)` (a record can only point at a task of its own project) and a partial index WHERE task_id IS NOT NULL. `defects.task_id` is nullable. `requirements.task_id` is NOT NULL since ADR-128 (migration `e2f5b7c9d1a3`, which filed every requirement that had no task under a new per-project task first).
- `tasks.is_requirements_home` BOOLEAN NOT NULL DEFAULT false (ADR-128): the project's "Unassigned requirements" task; partial UNIQUE index `uq_tasks_requirements_home (project_id) WHERE is_requirements_home AND deleted_at IS NULL`.
- `comments.owner_type` and `attachments.owner_type` accept `'task'`; `entity_counters.kind` accepts `'task'`; `field_options.field_key` accepts `'task_priority'`.
- Permissions `task.manage`, `task.transition`, `task_status.manage` (see ADR-127 for the role grants).

## Audit (FR-ADM-002) — insert-only, hash-chained (ADR-006)

### `audit_logs`
| Column | Type | Notes |
|---|---|---|
| id | UUID PK | |
| tenant_id | UUID NOT NULL FK tenants | RLS; platform-level actions use a reserved NULL-tenant partition exempted from tenant RLS but still insert-only |
| user_id | UUID NULL FK users | NULL for system-initiated actions |
| action | TEXT NOT NULL | e.g. `project.created`, `testcase.approved`, `defect.status_changed` |
| entity_type | TEXT NOT NULL | |
| entity_id | UUID NOT NULL | |
| metadata | JSONB NULL | non-PII contextual detail only |
| prev_hash | TEXT NOT NULL | |
| record_hash | TEXT NOT NULL | sha256(prev_hash \|\| canonical_json(row)) |
| created_at | TIMESTAMPTZ NOT NULL DEFAULT now() | |

DB grants: application role has `INSERT, SELECT` only on `audit_logs`; `UPDATE`/`DELETE` are revoked (ADR-006). No service-layer method exists to mutate or delete a row.

## Indexing summary (beyond PK/UNIQUE above)
- All `tenant_id` columns: btree index (RLS predicate performance).
- `test_cases(project_id, status)`, `test_run_cases(test_run_id, status)`, `execution_steps(test_run_case_id)`, `defects(project_id, status, severity)`, `audit_logs(tenant_id, created_at DESC)` for dashboard/reporting query paths (FR-DASH, FR-REP).
- ADR-123 (migration `e3a5c7d9f1b4`, built CONCURRENTLY): `ix_test_run_cases_tenant_due (tenant_id, due_date) WHERE due_date IS NOT NULL` for the overdue and upcoming-milestone queries and `ix_releases_tenant_project_date (tenant_id, project_id, release_date) WHERE release_date IS NOT NULL` for upcoming releases. The project aggregates (`/reports/project-test-status`, `module-coverage`, `tester-performance`) reuse `ix_test_run_cases_tenant_case`, `ix_test_runs_tenant_project` and `ix_test_cases_tenant_project_created` (ADR-113).

## Row-Level Security policy shape (applies to every tenant-owned table except `sessions` and `mfa_challenges`, see ADR-015)
```sql
ALTER TABLE <table> ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON <table>
  USING (tenant_id = current_setting('app.current_tenant')::uuid);
```
The backend sets `app.current_tenant` from the authenticated session at the start of every request-scoped transaction (ADR-007); it is never taken from client input.

## Changes for ADR-139 to ADR-141

- `projects`: `domain`, `manager_name`, `start_date`, `end_date`, `budget`, `region` are nullable and the domain check is gone (`c2e4a6b8d0f1`). The date-order and non-negative budget checks remain. `archived_at TIMESTAMPTZ`, `archived_by UUID FK users`, partial index `ix_projects_archived` (`d3f5b7a9c1e2`).
- `tenants.project_domains JSONB NULL`: the organization's domains; NULL = the built-in list.
- Triggers `archived_guard_<table>_<insert|update|delete>` on 27 tables that hold project records; they raise SQLSTATE `QT001`.
- `users`: unique `(id, tenant_id)`, so other tables can require a user of the same tenant.
- `teams(id, tenant_id, name, lead_user_id, created_at)`: unique `(tenant_id, lower(name))`; `(lead_user_id, tenant_id)` references users.
- `team_members(id, tenant_id, team_id, user_id, created_at)`: unique `(team_id, user_id)`; composite foreign keys to the team and the user of the same tenant. Both tables have forced row-level security.

## Changes for ADR-143

Migration `f5b7d9e1a3c4`: permission `record.contribute`, granted to every existing role, and the system roles `qa_lead`, `developer` and `viewer` (`tenant_id` NULL) with their grants. No table changes. The downgrade refuses while a user, invitation or project member holds one of the new roles.

## Changes for ADR-144

Migration `a6c8e0f2b4d5`: `tasks.task_type TEXT NOT NULL DEFAULT 'Task'`, `estimate_hours NUMERIC(7,2)` (0 to 10000), `backlog_rank NUMERIC`, index `ix_tasks_project_backlog (project_id, backlog_rank, id)`; `task_type` added to `field_options` keys and seeded for every tenant. Existing tasks are ranked by creation time.

## Changes for ADR-145

Migration `b7d9f1a3c5e6`: `milestones(id, tenant_id, project_id, name, description, due_date, completed_at, created_at)`: unique `(id, project_id)` and `(project_id, lower(name))`, name of at least 2 characters, forced row-level security, archive guard triggers. `tasks.milestone_id` with `(milestone_id, project_id)` referencing `milestones(id, project_id)`. Permission `planning.manage`, granted to every role holding `task.manage`.

## Changes for ADR-146

Migration `c8e0a2b4d6f7`:

- `sprints(id, tenant_id, project_id, name, goal, start_date, end_date, state, started_at, closed_at, created_at)`: unique `(id, project_id)` and `(project_id, lower(name))`; partial unique `(project_id) WHERE state = 'active'`; checks `start_date <= end_date` and `state in ('planned','active','closed')`.
- `sprint_task_history(id, tenant_id, project_id, sprint_id, task_id, added_after_start, added_at, removed_at, estimate_at_add, estimate_at_end, done_at_close)`: unique `(sprint_id, task_id)`; both composite foreign keys include `project_id`.
- `tasks.sprint_id` with `(sprint_id, project_id)` referencing `sprints(id, project_id)`.

Both tables have forced row-level security and archive guard triggers.

## Changes for ADR-147

Migration `d9f1b3c5e7a8`: `task_dependencies(id, tenant_id, project_id, task_id, depends_on_task_id, created_by, created_at)`: unique `(task_id, depends_on_task_id)`, check that they differ, both composite foreign keys include `project_id`, forced row-level security, archive guard triggers. Trigger `task_dependencies_no_cycle` takes the advisory lock `dependencies:{project_id}` and raises SQLSTATE `QT002` for a circle.

## Changes for ADR-148

Migration `e2a4c6d8f0b1`: `requirements` adds `display_seq`, `display_id` (unique per tenant, immutable by trigger), `requirement_type`, `status` (check: draft, approved, retired), `priority`, `owner_id` (references users), `row_version` and `deleted_at`. `entity_counters` allows the kind `requirement`; `field_options` allows `requirement_type` and `requirement_priority`, seeded for every tenant. Existing requirements are numbered by creation time.

## Changes for ADR-149 and ADR-150

- `f3b5d7e9a1c2`: `requirement_acceptance_criteria(id, tenant_id, requirement_version_id, position, text)`: unique `(requirement_version_id, position)`, text of 1 to 2000 characters, forced row-level security, archive guard triggers through the version's requirement.
- `a4c6e8f0b2d3`: `requirement_versions` gets unique `(id, requirement_id)`; `requirement_test_case_links` gets `requirement_version_id` and `unrecorded_baseline_version_id`, each with a composite foreign key `(column, requirement_id)` to it. The migration fills only the second, for links that already exist.

## Changes for ADR-151

Migration `b5d7f9a1c3e4`: the check on `import_sessions.kind` allows `requirement`. The downgrade deletes requirement previews first.

## Changes for ADR-152 to ADR-153

- `c6e8a0b2d4f5`: unique `(id, project_id)` on `releases` and `builds`; `builds.release_id`; `test_runs.environment_id`, `build_id`, `release_id` (build and release by composite key with `project_id`); `tenants.require_run_environment_build` (default false). No existing row is filled.
- `d7f9b1c3e5a6`: `test_plans.owner_id`, `start_date`, `end_date`, `status` (check: draft, active, complete; default draft), `exit_criteria`; check that the start is not after the end.

## Changes for ADR-156

Migration `e8a0c2d4f6b7`: unique `(id, project_id)` on `defects`; `defects.target_release_id` and `fixed_in_build_id`, each with a composite foreign key `(column, project_id)` to `releases` or `builds`; `tenants.require_verify_before_close` (default false).

## Changes for ADR-157 and ADR-158

- `f9b1d3e5a7c8`: `release_checklist_items` and `release_approvals`, both with a composite key `(release_id, project_id)` to `releases`, forced row-level security and archive guard triggers. `release_approvals` is append-only: trigger `release_approvals_append_only` raises SQLSTATE `QT003` on update or delete, and `UPDATE` and `DELETE` are revoked from the application role. Permission `release.signoff`, granted to the Admin and QA Lead system roles.
- `a0c2e4f6b8d9`: `resource_allocations(project_id, user_id, hours_per_week, start_date, end_date, created_by)` and `work_logs(project_id, task_id, user_id, work_date, hours, note)` (task by composite key; hours 0.25 to 24), both with forced row-level security and archive guards; `tenants.weekly_capacity_hours` (default 40, 1 to 168); permission `worklog.record`, granted to every role holding `task.manage` or `task.transition`.

## Changes for ADR-162 and ADR-163

- `e5a7c9b1d3f4` (ADR-162): `test_cases.scope`, nullable `project_id`, `repo_domain_id`, `repo_product_id`, `repo_module_id`, checks `ck_test_cases_scope` and `ck_test_cases_repo_position`; tables `repo_domains`, `repo_products`, `repo_modules` (forced RLS).
- `f6b8d0a2c4e5` (ADR-163): tables `global_test_cases`, `global_test_case_versions`, `global_test_case_version_steps` (no `tenant_id`; RLS keyed on `app.platform_admin`; triggers `global_versions_immutable` and `global_steps_immutable` refuse changes to published versions; unique index `uq_global_versions_one_draft`; sequence `global_test_case_seq`); `plans.global_library_enabled BOOLEAN NOT NULL DEFAULT false`; `test_cases.source_global_case_id` (FK `global_test_cases`) and `source_global_version`; the twelve `repository.*` tenant permissions and their role grants. Downgrade removes the library and the permissions.

## Changes for ADR-159

None. Phase 7 reports read existing tables and the audit log.

## Changes for ADR-160

`sso_configs` and `scim_tokens` are dropped (migration `b8d0f2a4c6e1`), and the `sso.manage` permission is removed.

## Changes for ADR-165

- `a7c9e1b3d5f6`: `approval_workflows` (one row per tenant, `mode` none/single/multi), `approval_workflow_steps` (`step_order`, `name`, `role_id` FK roles), `test_case_approvals` (`test_case_id`, `test_case_version_id`, `submitted_by`, `status` pending/approved/rejected/withdrawn, `current_step`, `total_steps`, `steps` JSONB snapshot; unique partial index `uq_test_case_approvals_one_pending`), `test_case_approval_decisions` (`approval_id`, `step_order`, `step_name`, `decision`, `decided_by`, `reason`; unique per step, `ck_approval_decisions_reason` requires a reason for a rejection; UPDATE and DELETE revoked from the application role); all four with forced row-level security. `test_cases.archived_at` and `archived_by`. Triggers `repo_versions_immutable` and `repo_version_steps_immutable` freeze approved versions of repository test cases (content columns only).

## Changes for ADR-166

- `c9e1f3a5b7d8`: `import_sessions.project_id` nullable, kind `repository_case`, check `ck_import_sessions_project`; `repository_import_jobs` (user, filename, status, mode, `update_existing`, `skip_duplicates`, counts, `errors` JSONB capped list, `background_job_id`) and `repository_export_jobs` (user, format xlsx or csv, scope filtered or selected, `filters` JSONB, `row_count`, status, `storage_ref`, `size_bytes`, `background_job_id`); both with forced row-level security.

## Changes for ADR-167 and ADR-168

- `d0f2a4c6e8b1` (ADR-167): `repo_suites` (name unique among live suites ignoring case, `collection`, `current_version`, `archived_at`), `repo_suite_versions` (`version_number`, `note`, `case_count`) and `repo_suite_version_cases` (`position`, `test_case_id`); the two version tables have UPDATE and DELETE revoked from the application role; forced row-level security. Permissions `allocation.view`, `allocation.create`, `allocation.assign`, `allocation.reassign`.
- `e1a3b5c7d9f2` (ADR-168): `test_cases.source_repo_case_id` and `source_repo_version` (project scope only, `ck_test_cases_source_repo_scope`; unique partial index `uq_test_cases_project_copy` on `(project_id, source_repo_case_id)` for live rows); `test_allocations` (project, name, status active or cancelled, priority, `start_date`, `due_date`, unique `test_run_id`, archive guard triggers), `test_allocation_items` (unique per allocation and repository case, unique `run_case_id`, the repository version id and number, `suite_id`, `suite_version`, `project_case_id`) and `test_allocation_assignments` (`assigned_at`, `ended_at`, `end_reason` reassigned, unassigned or cancelled; unique partial index `uq_allocation_assignments_current` for one current assignment per item); forced row-level security on all three.
- `b3d5f7a9c1e4` (ADR-173): `test_allocation_groups` (project, name, creator, `created_at`, name of 3 or more characters; forced row-level security; archive guard triggers) and nullable `test_allocations.group_id` (foreign key, indexed). Additive; the downgrade removes both.
- `c4e6a8b0d2f5` (ADR-174): `test_allocations.status` also allows `completed` (`ck_test_allocations_status`) and `completed_at` is added; allocations whose run had finished are marked completed. The downgrade makes them active again and drops the column.
- `d5f7b9c1e3a6` (ADR-175): `test_allocation_reminders` (`run_case_id`, `kind` due_soon or overdue, `sent_at`; unique per run case and kind; forced row-level security) and the notification types `allocation_reminder` and `allocation_released` in `ck_notifications_type`. The downgrade deletes those notifications, restores the old type list and drops the table.
- `e6a8c0d2f4b7` (ADR-176): `test_allocation_assignments.accepted_at` and the end reason `declined` in `ck_allocation_assignments_end`; `test_allocations.allow_claim` (default false) and `claim_cap` (null or at least 1, `ck_test_allocations_claim_cap`); `allocation_templates` (name of 3 or more characters, unique per tenant ignoring case by `uq_allocation_templates_name`, `body` JSONB, forced row-level security). The downgrade drops the table and columns and turns declined assignments into unassigned ones.
- `b8d0f2a4c6e9` (ADR-176, update): drops `allocation_templates`; the downgrade recreates it empty.
- `d1f5b7c9e3a2` (1.7): `user_invites.project_ids` (projects an invited person joins on accepting).
- `e2a6c8d0f4b1` (1.11): `notifications.project_id` (nullable, FK to `projects` with ON DELETE SET NULL), the types `defect_fixed`, `task_assigned` and `release_signed_off` in `ck_notifications_type` and the entity types `task` and `release` in `ck_notifications_entity_type`. The downgrade deletes those notifications, drops the column and restores both constraints.

## Changes for ADR-186

- `c0e2a4f6b8d1`: `ck_notifications_entity_type` also allows `repository_case`. The downgrade deletes those notifications first. No new table or column.

## Changes for ADR-228 to ADR-234 (AI platform)

- `b6d8f0a2c4e7` (ADR-228): drops `tenants.ai_api_key_encrypted`; `tenants.ai_provider` is `local` for every tenant, default `local`, check `ck_tenants_ai_provider`.
- `c7e9a1b3d5f8` (ADR-229):
  - `ai_agents` (`key` unique) and `ai_agent_versions` (`agent_id`, `version`, `content_hash` SHA-256, `definition` JSONB; unique `(agent_id, content_hash)` as `uq_ai_agent_versions_hash`). Both are global (no tenant, no RLS, like `permissions`). The application role holds SELECT and INSERT only (UPDATE, DELETE and TRUNCATE revoked), so a version is immutable.
  - `ai_tenant_agent_settings` (`agent_id`, `enabled` default true, `pinned_version_id` FK `ai_agent_versions`, `updated_by`, `updated_at`; unique per tenant and agent).
  - `ai_executions`:
    - Columns: `agent_version_id`, `agent_key`, `capability`, `project_id`, `target_type`, `target_id`, `initiated_by`, `parent_id` (self FK, for later multi-agent runs), `status` (check `ck_ai_executions_status`: created, queued, running, waiting_for_input, waiting_for_approval, completed, completed_with_warnings, partially_completed, failed, cancelled, expired), `input` JSONB, `input_hash`, `result` JSONB, `error`, `progress`, `cancel_requested`, `model`, `job_id`, `created_at`, `started_at`, `finished_at`.
    - Unique partial index `uq_ai_executions_active_run` on `(tenant_id, initiated_by, capability, input_hash)` where the status is created, queued or running.
  - `ai_execution_steps` (`execution_id` ON DELETE CASCADE, `seq` unique per execution, `kind` model_call/tool_call/validation/retrieval/rule, `name`, `status` succeeded/failed/skipped, `model`, `prompt_version`, token counts, `duration_ms`, `detail` JSONB, `error`).
  - The three tenant tables have forced row-level security with the standard `tenant_isolation` policy.
  - `ai_usage_logs.execution_id` (FK `ai_executions`, ON DELETE SET NULL).
  - Permissions `ai.agent.run` (granted to every existing role) and `ai.agent.manage` (granted to roles holding `tenant.settings.manage`).
  - The downgrade removes the permissions, the column and the five tables.
- `d9f1b3c5e7a0` (ADR-230, knowledge base and insurance rules):
  - `ai_knowledge_sources`:
    - Columns: `project_id` (nullable, FK `projects` ON DELETE CASCADE; a project with documents cannot be deleted through the API), `title`, `doc_type` (check: brd, policy_wording, product_note, rate_card, regulation, process, other), `version_label`, `effective_from`, `effective_to` (check: not before the start), `status` (check: draft, approved, superseded, retired), `supersedes_id` (self FK, ON DELETE SET NULL).
    - File: `file_name`, `mime_type`, `storage_path`, `size_bytes`, `checksum_sha256`.
    - Extraction: `extraction_status` (check: pending, processing, extracted, partial, failed), `extraction_error`, `page_count`, `unreadable_pages` JSONB, `chunk_count`, `char_count`.
    - People and times: `uploaded_by`, `approved_by`, `approved_at`, `retired_at`, `created_at`, `updated_at`.
    - Index `(tenant_id, status)`. Unique partial index `uq_ai_knowledge_sources_successor` on `supersedes_id` where the status is draft or approved (one live new version).
    - Archive guard triggers (ADR-140): an archived project's documents are read-only.
  - `ai_knowledge_chunks` (`source_id` ON DELETE CASCADE, `seq` unique per source, `page`, `section`, `text`, `char_count`). The generated column `tsv tsvector` (`setweight(to_tsvector('english', section), 'A') || setweight(to_tsvector('english', text), 'B')`) has a GIN index. The application role has no UPDATE on this table.
  - `insurance_rules` (`key` unique per tenant, `name`, `category` check: eligibility, underwriting, premium, discount, documentation, claims, other; `description`, `created_by`, timestamps).
  - `insurance_rule_versions`:
    - Columns: `rule_id` (ON DELETE CASCADE), `version` (unique per rule), `status` (check: draft, pending_approval, approved, rejected, retired), `applicability` and `requirement` (JSONB condition trees), `outcome_on_fail` (check: fail, refer, warn), `message`, `effective_from`, `effective_to` (check), `knowledge_source_id` (FK, ON DELETE SET NULL), `source_page`, `change_note`.
    - Authoring and decision: `created_by`, `created_at`, `submitted_at`, `decided_by`, `decided_at`, `decision_note`, `retired_at`.
    - Unique partial index `uq_insurance_rule_versions_open` on `rule_id` for draft and pending_approval (one open version). Index `(tenant_id, status, effective_from)`.
    - Trigger `insurance_rule_versions_frozen`: once a version has left draft, its content cannot change; only the status, decision fields, retirement and `effective_to` can.
  - The four tables have forced row-level security with the standard `tenant_isolation` policy.
  - Six organization-level permissions:
    - `ai.knowledge.view` and `ai.rules.view`: every role.
    - `ai.knowledge.manage` and `ai.rules.manage`: roles holding `requirement.manage`.
    - `ai.knowledge.approve` and `ai.rules.approve`: roles holding `testcase.approve`.
  - The downgrade removes the permissions, the triggers and the four tables.
- `e1a3c5b7d9f2` (ADR-231, BRD drafts):
  - `ai_executions.status_changed_at` (nullable timestamp): when the status last changed. A multi-turn workflow goes back to `queued` between turns; the sweeps use this column so that a waiting turn is not expired and a long run is not failed as stale.
  - `ai_draft_records`:
    - Columns: `project_id` (FK `projects` ON DELETE CASCADE), `execution_id` (FK `ai_executions` ON DELETE CASCADE), `entity_type` (check: requirement, test_case), `entity_id`, `parent_id` (self FK ON DELETE SET NULL: a test case draft under its requirement draft), `status` (check: pending, kept, discarded), `title`, `source_ref` (the BRD's own id), `citation`, `findings`, `duplicates`, `meta` (JSONB), `decided_by`, `decided_at`, `created_at`.
    - Unique `(entity_type, entity_id)`; indexes on `tenant_id`, `execution_id` and `(project_id, status)`.
    - Forced row-level security with the standard `tenant_isolation` policy; archive guard triggers (ADR-140).
  - Seeds the test case custom field `scenario_type` (select: Positive, Negative, Edge) for every tenant (ON CONFLICT DO NOTHING). New tenants get it at creation.
  - The downgrade removes the field definitions, the table and the column.
- `f3a5c7e9b1d4` (ADR-232, premium plans):
  - `premium_plans` (`key` unique per tenant as `uq_premium_plans_key`, `name`, `insurer`, `product`, `description`, `created_by`, timestamps).
  - `premium_plan_versions`: `plan_id` (ON DELETE CASCADE), `version` (unique per plan), `status` (check `ck_premium_plan_versions_status`: draft, pending_approval, approved, rejected, retired), `applicability` (JSONB condition tree), `definition` (JSONB: rounding, inputs, tables, steps), `effective_from`, `effective_to` (check `ck_premium_plan_versions_dates`), `knowledge_source_id` (FK, ON DELETE SET NULL), `source_page`, `change_note`, and the same authoring and decision columns as `insurance_rule_versions`. Unique partial index `uq_premium_plan_versions_open` on `plan_id` for draft and pending_approval.
  - Trigger `premium_plan_versions_frozen`: once a version has left draft, only the status, decision fields, retirement and `effective_to` can change.
  - Both tables have forced row-level security with the standard `tenant_isolation` policy and are in the tenant export.
  - `ck_ai_knowledge_sources_doc_type` gains `quotation`, `proposal`, `policy_schedule`, `invoice`, `endorsement`, `cancellation` (documents to validate; never approved or searched).
  - The downgrade drops the trigger and tables and restores the old document types; it fails while a document still uses a new type.
- `c7e1f3a5b9d2` (ADR-233, approvals and Copilot report schedules):
  - `ai_approvals`:
    - Columns: `project_id` (FK `projects` ON DELETE CASCADE), `execution_id` (FK `ai_executions` ON DELETE SET NULL), `action` (check `ck_ai_approvals_action`: defect.update_fields), `target_type`, `target_id`, `target_version` (the target's `row_version` when the suggestion was made), `changes` (JSONB list of `{field, old, new}`), `fields` (text array of the changed field names), `params_hash` (SHA-256 of action, target, version and changes), `status` (check `ck_ai_approvals_status`: pending, applied, rejected, withdrawn, expired, stale), `requested_by`, `created_at`, `expires_at`, `decided_by`, `decided_at`, `note`.
    - Indexes on `(target_type, target_id)`, `(tenant_id, status)`, `project_id` and `tenant_id`.
    - Trigger `ai_approvals_bound`: the bound columns (tenant, project, action, target, version, changes, fields, hash, requester, creation and expiry times) can never change. Once the status has left pending, nothing can change.
    - The application role has no DELETE on this table (the project cascade still removes approvals with their project).
  - `ai_report_schedules`: `project_id` (FK `projects` ON DELETE CASCADE), `release_id` (FK `releases` ON DELETE CASCADE, nullable), `name`, `cadence` (check: daily, weekly), `recipient_ids` (UUID array, 1-50, check `ck_ai_report_schedules_recipients`), `enabled`, `created_by`, `created_at`, `updated_at`, `last_run_at`, `last_execution_id` (FK `ai_executions` ON DELETE SET NULL). Indexes on `project_id` and `tenant_id`.
  - Both tables have forced row-level security with the standard `tenant_isolation` policy, archive guard triggers (ADR-140), and are in the tenant export.
  - `ck_notifications_type` gains `ai_report_ready`; `ck_notifications_entity_type` gains `ai_execution`.
  - The downgrade deletes those notifications, restores both constraints and drops the trigger and both tables.
- `d4e6f8a0b2c5` (ADR-234, feedback and evaluation runs):
  - `ai_feedback`: `execution_id` (FK `ai_executions` ON DELETE SET NULL), `agent_key`, `agent_version` (label), `capability`, `project_id` (FK `projects` ON DELETE SET NULL), `user_id`, `rating` (check `ck_ai_feedback_rating`: helpful, not_helpful), `reason` (check `ck_ai_feedback_reason`: null, or wrong, incomplete, made_up, too_slow, other with not_helpful), `comment` (check: up to 1000 characters), `created_at`, `updated_at`. Unique `(execution_id, user_id)` as `uq_ai_feedback_execution_user`; indexes `(tenant_id, created_at)` and `(tenant_id, user_id)`. Forced row-level security with the standard `tenant_isolation` policy; in the tenant export; not archive-guarded.
  - `ai_eval_runs` (global, no tenant, no RLS, like `ai_agents`): `suite` (check: brd, insurance, copilot), `agent_key`, `agent_version`, `capability`, `model`, `prompt_version`, `cases` (check ≥ 0), `metrics` JSONB, `note`, `run_at`. Index `(capability, run_at)`. The application role holds SELECT and INSERT only.
  - Index `ix_ai_executions_tenant_finished` on `ai_executions (tenant_id, finished_at)`.
  - `ai_approvals_bound` also lets a decided approval's `note` be set to null with nothing else changed (user erasure).
  - The downgrade restores the trigger function and drops the index and both tables.

### ADR-236: external AI models (migration `f5a7c9e1b3d6`)

- `tenants.ai_external_allowed` boolean, default false: test case and defect text may go to external AI providers.
- `ai_provider_state` (global, no tenant data, no RLS; the application role may select, insert and update): primary key `(provider, model)`; `day` (UTC), `requests` and `units` (tokens or neurons) used that day, `paused_until`, `last_error`, `last_error_at`, `last_success_at`.
