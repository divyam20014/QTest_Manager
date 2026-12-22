# 01 · Application inventory

**Stage 1 audit (read-only). Date: 2026-12-21. No source code was changed.**
Method: static reading of the repository by six parallel reviewers plus spot checks. Nothing was run, so statements describe what the code says, not observed runtime behaviour. Items marked *unverified* could not be confirmed from code.

Scale: frontend ~64k lines (React 18 + Vite + TypeScript, React Query), backend ~67k lines (FastAPI, sync SQLAlchemy, PostgreSQL 16 with row-level security), 113-114 Alembic revisions (single head), ~90 tables, 58 API modules, 94 service modules, 123 vitest files, 85 Playwright specs, ~142 backend test files.

---

## 1. Routes (frontend `App.tsx`)

All route components are lazy-loaded except the shell/layout pieces. Chain: `HomeGate` → `ProtectedRoute` → `AppShell`, which blocks restricted paths with `canAccessPath` (`lib/routeAccess.ts`).

### Public / auth (no shell)
| Path | Purpose |
|---|---|
| `/` (signed out) | Marketing home; signed-in users get the Dashboard |
| 11 marketing paths | `/platform /features /solutions /quality-intelligence /pricing /about /contact /request-demo /security /privacy /terms` |
| `/login`, `/signup`, `/accept-invite/:token`, `/forgot-password`, `/reset-password/:token`, `/verify-email/:token` | Account entry and recovery |
| `/platform-admin`, `/platform-admin/docs[/:docId]` | Provider (platform) console with its own sign-in; only linked from the Login footer |

### Workspace (inside shell)
| Module | Routes | Guard |
|---|---|---|
| Dashboard | `/`, `/dashboards`, `/dashboards/:id`, `/metrics` | none |
| My Work | `/my-work` (`?tab=` run cases / tasks / defects / reviews / claim) | none |
| Projects | `/projects` | none |
| Project (in `ProjectLayout`) | index (Overview), `tasks`, `tasks/:taskId`, `releases/:id`, `requirements/:id`, `traceability-matrix`, `test-cases[/new /:id /:id/edit]`, `test-runs[/:runId]`, `defects/new`, `defects/:id[/edit]`, `test-plans`, `team`, `activity`, `settings` | `EntityProjectGuard` on record pages |
| Test Management (top level) | `/test-repository` ("Test Cases"), `/repository` ("Repository"), `/test-runs`, `/test-run-cases/:id` (execution console) | `/repository` needs `repository.view` |
| Defects | `/defects`, `/defects/new` | none |
| Reports | `/reporting`, `/reporting/builder`, `/reporting/print` (outside shell, needs `report.compliance_export`) | blocked when `user.reports_hidden` |
| Admin | `/admin/{users,teams,roles,audit-logs,environments,task-statuses,access-rules,workspace}`, `/settings` | admin level, with finer permission exceptions |
| Account / docs | `/account`, `/user-guide` | any signed-in user |

### Redirects kept for compatibility
`/projects/:id/details`, `/projects/:id/requirements` → `tasks?view=requirements`, `/projects/:id/defects` → `/defects?projectId=`, `/projects/:id/releases` → `test-plans?section=releases`, `/execution` → `/test-runs?tab=executions`, un-scoped record URLs (`/test-cases/:id` etc.) → project-scoped, `/brd` → `/user-guide`.

### Pop-up routes
New Test Case and New Defect render as a dialog over their list.

---

## 2. Navigation surfaces

| Surface | Content |
|---|---|
| Sidebar | 6 fixed groups, 9 entries: Dashboard, My Work · Projects · Test Cases, Repository, Test Runs · Defects · Reports (submenu) · Admin (submenu). Tenant-wide order/hiding via Admin → Layout. Badges for open defects and My Work. Favourites and Recent below. |
| Mobile | Bottom bar: Dashboard, My Work, Projects, Defects + "More" sheet (everything else) |
| Top bar | Breadcrumbs, search field → command palette, `+ New`, notification bell, user menu |
| Command palette (Ctrl/Cmd+K) | Search results (cases, defects, requirements, tasks, projects, runs), favourites, recents, quick actions, navigation |
| Quick create | New test case / run / defect / project / requirement |
| Project header | Name + project switcher, status, priority, owner, progress, Activity and Settings icons; 8-tab strip (Overview, Tasks, Test Cases, Test Runs, Defects, Planning, Team, Reports) |
| Keyboard | `?` help, `g` + letter jumps |

There is **no global current-project state**; context is the URL or a `?projectId=` / `?project=` parameter.

---

## 3. Module inventory

| Module | What it contains | Main code |
|---|---|---|
| Dashboard | KPI tiles, trend, needs-attention, recent activity, onboarding checklist, custom dashboards | `routes/Dashboard.tsx`, `routes/dashboards/` |
| Projects | List, create, overview (14 widgets), settings, team, activity, per-project tab visibility | `routes/projects/` |
| Tasks | Six modes: Hierarchy, Flat, Board, Backlog, Sprints, Requirements; task detail with 7 tabs | `routes/tasks/` |
| Requirements | Versioned, acceptance criteria, links to test cases, traceability matrix, import; lives inside Tasks | `routes/requirements/`, `requirement_service` |
| Planning | Suites & plans, milestones, workload, releases & builds | `routes/projects/ProjectPlanning` |
| Test cases (project) | List/board, full form, quick add, modules, templates, shared steps, test data sets, import/export | `routes/testcases/` (+ `routes/testrepository/` = wrapper only) |
| Repository (organisation) | Domain/product/module hierarchy, approvals, suites, allocation, workload, global library, trash, import/export, settings, analytics | `routes/repository/` (10 tabs) |
| Execution | Runs list/board/calendar, run detail, execution console with keyboard flow, rerun/reopen | `routes/execution/` |
| Defects | List/board, 6-section form, SLA, retests, links, export/import, in-console quick create | `routes/defects/` |
| My Work | Run cases, available-to-claim, tasks, defects, reviews | `routes/mywork/` |
| Reporting | Execution, Defects, Quality, Compliance views; report builder; saved/scheduled reports | `routes/reporting/` |
| Administration | Users & roles, teams, roles/permissions matrix, access rules, settings (5 tabs), layout, environments, task statuses, audit logs | `routes/admin/` |
| Platform console | Tenants, platform admins, global library, leads, audit; step-up auth | `routes/platformAdmin/` |
| Cross-cutting | Notifications, comments, attachments, custom fields, saved views, favourites/recents, AI assistant panel, user guide | `components/` |

---

## 4. Backend API (58 modules, all under `/api/v1`)

Counts are literal route decorators (`import_export` registers 18 dynamically).

| Domain | Modules (≈ endpoints) |
|---|---|
| Identity & access | auth (13), users (10), roles (6), teams (5), access_rules (7), service_tokens (3), ci (1, external webhook) |
| Projects & delivery | projects (11), planning (23), tasks (18), resource (10), calendar (1), my_work (4), requirements (11) |
| Test assets | test_cases (21), test_modules (6), shared_steps (4), test_data (3), test_data_sets (5), test_suites (6), test_plans (6), test_assets (14: environments, builds, releases), templates (2) |
| Execution & defects | execution (23), defects (25), comments (9), attachments (12) |
| Repository | repository (35), repository_allocations (17), repository_suites (11), repository_io (13), repository_analytics (1), global_library (10) |
| Import / export | csv_import (10), import_export (18), export (3) |
| Reporting | reporting (28), delivery_reports (6), dashboards (7), project_dashboards (5), report_builder (10), report_schedule (4), saved_views (4), search (1) |
| Platform & admin | settings (11), workspace (2), field_customization (12), audit (6), notifications (4), onboarding (1), user_guide (1), ai (5), platform (24), platform_auth (11), marketing (3) |

**Possibly dead endpoints (unverified; no frontend string match):** `GET /test-data/field-types`, `POST /test-cases/bulk-assign-module`, `POST /platform/tenants/{id}/clear-ip-allowlist`, `GET /reports/defect-reopen-summary`. They may be used dynamically or manually.

**Middleware order (outermost first, approximately):** request logging, platform audit IP, correlation id, security headers, CORS, GZip, PII masking, SlowAPI rate limit. Docs/OpenAPI exposed only when `environment == development`. Error envelope `{data:null, error:{code,message,fields?}}` is consistent; success envelope `{data, error:null}` is used by every module; there are no `response_model` declarations, so OpenAPI response schemas are essentially absent.

---

## 5. Database (~90 tables)

| Domain | Tables |
|---|---|
| Tenancy / identity | tenants, plans, subscriptions, users, roles, permissions, role_permissions, sessions, mfa_challenges, user_invites, teams, team_members, access_rules, service_tokens |
| Projects | projects, project_members, milestones, sprints, sprint_task_history, resource_allocations, work_logs |
| Tasks / requirements | tasks, task_statuses, task_dependencies, task_test_case_links, requirements, requirement_versions, requirement_acceptance_criteria, requirement_test_case_links |
| Test cases | test_cases, test_case_versions, test_case_version_steps, test_modules, shared_steps, test_data_sets(+rows), test_suites, test_suite_cases, test_plans, test_plan_runs, attachments |
| Repository | repo_domains/products/modules, repo_suites(+versions, +cases), approval_workflows(+steps), test_case_approvals(+decisions), repository_import_jobs, repository_export_jobs |
| Global library | global_test_cases(+versions, +steps) |
| Allocation | test_allocation_groups, test_allocations, test_allocation_items, test_allocation_assignments, test_allocation_reminders, allocation_templates |
| Execution / defects | test_runs, test_run_cases, execution_steps, defects, defect_links |
| Release mgmt | environments, builds, releases, release_checklist_items, release_approvals |
| Reporting | dashboards, dashboard_widgets, saved_reports, saved_views, report_schedules |
| Customization | field_options, status_labels, custom_field_definitions, custom_field_values |
| Audit | audit_logs, audit_chain_checkpoints |
| Platform | platform_admins, platform_sessions, platform_admin_recovery_codes, platform_audit_events, marketing_leads |
| Misc | notifications, comments, comment_mentions, import_sessions, background_jobs, idempotency_keys, entity_counters, ai_usage_logs, rate_limit_counters |

Design notes:
- No ORM `relationship()` anywhere, only foreign keys; no lazy-loading surprises.
- Soft delete (`deleted_at`) on defects, test_runs, test_cases, tasks, requirements, enforced by one ORM hook (`models/soft_delete.py`); raw SQL bypasses it.
- Repository test cases share the `test_cases` table (`scope='repository'`, `project_id` NULL) and are hidden from project queries by the same hook.
- RLS: `tenant_isolation` policy, FORCE ROW LEVEL SECURITY, app role is neither superuser, BYPASSRLS nor table owner. Documented exceptions without RLS: `sessions`, `mfa_challenges`, `user_invites`, `background_jobs`. Tables without `tenant_id`: tenants, permissions, role_permissions, **project_members**, plans, platform tables, global library (RLS on `app.platform_admin`). Coverage is enforced by `tests/test_tenant_isolation_schema.py` (not executed in this audit).

## 6. Background processing
Separate `worker` container, `python -m app.worker`; queue is the `background_jobs` table (no Celery/Redis). Job types: `csv_import`, standard import commit, repository import commit, `repository_export`, `tenant_export`. A sweep thread (advisory-locked) runs: stale-jobs 60s, SLA breach 300s, report schedules 900s, allocation reminders 3600s, job retention 3600s, audit checkpoints (configurable).

## 7. Infrastructure inventory
- `docker-compose.yml` (dev, ports bound to 127.0.0.1) and `docker-compose.prod.yml` (required-secret guards, no DB port, mem/cpu limits, log rotation, one-shot `migrate`, ClamAV, edge nginx).
- Images: `python:3.12-slim` (single stage), `node:22-alpine` → `nginx:1.27-alpine` unprivileged (multi-stage), `postgres:16-alpine`, `clamav/clamav:1.4`.
- `deploy/nginx/reverse-proxy.conf` (canonical) and `deployment/nginx/nginx.conf` (hand-synced copy); backup scripts in `scripts/` delegated to from `deployment/scripts/`.
- CI `.github/workflows/ci.yml`: frontend typecheck, lint, vitest, build + bundle budget (520 KB initial JS); backend ruff (app), docs-sync check, pytest with Postgres 16; security job (pip-audit, npm audit); nightly e2e.
- Observability: JSON logs with request ids, `/ready`, optional Sentry. No metrics, alerting or log shipping.

## 8. Unverified in this inventory
Whether RLS tests pass against a live DB; exact Platform Admin tab list; where CSRF/idempotency helpers are enforced; whether `ai.py` is live (project memory says the AI phase was skipped, yet routes, service and UI exist); runtime behaviour of any screen.
