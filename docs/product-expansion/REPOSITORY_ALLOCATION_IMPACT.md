# Test Case Repository & Allocation: Phase 0 Implementation Impact

Status: assessment only. No schema, code or API has been changed. Approval needed before Phase 1.

Decisions already agreed: extend existing tables rather than create the spec's full table list; the global library is administered only from the platform console; global content is stored in separate tables without `tenant_id`; Phase 0 ends with this document.

## 1. Findings that shape the design

1. **Test cases are project-scoped today.** `test_cases.project_id` is NOT NULL. `/test-repository` is a cross-project browse screen over those rows, not an independent repository. A tenant "repository" that exists outside any project does not exist yet.
2. **Master/execution separation already exists.** `test_run_cases` pins `test_case_version_id` and holds assignee, due date, status, actual result and execution steps. Versions are in `test_case_versions` with `test_case_version_steps`. The repository must feed this, not replace it.
3. **Platform layer exists and is separate.** `platform_auth`, `platform.py`, `platform_audit` and `plans` (no `tenant_id`, no RLS). `subscriptions` is one row per tenant, with plan limits for seats, storage and AI only. There is no feature-entitlement mechanism yet.
4. **Tenant isolation** is PostgreSQL RLS keyed on `app.current_tenant`. Guarded by `test_rls_isolation.py`, `test_tenant_isolation_schema.py` and `route_permissions.txt` (every route must be listed).

## 2. Reuse map

| Spec area | Reuse | Missing |
|---|---|---|
| Test case record and template | `test_cases`, `test_case_versions`, `field_standards.py` (22 fields), `import_columns.py` | None. The template columns are kept as is. |
| Version history, diff | versions table, `VersionDiffView.tsx` | Immutability of published versions needs verification (Phase 2 check) |
| Approval | statuses `draft/ready_for_review/approved/deprecated`, `reviewer_id`, `testcase.approve` | Configurable steps, role-based reviewers, rejection history |
| Module tree | `test_modules` | Domain, product, sub-product above it |
| Suites | `test_suites`, `test_suite_cases` (project-scoped, no versions) | Suite versioning, reusable tenant-level suites |
| Allocation and execution | `test_runs`, `test_run_cases`, `execution_service`, `ExecutionConsole`, `ExecutionOverview`, retest and defect services | Allocation entity (who gets what, priority, start/due), workload view |
| Evidence, defects | `attachments`, `defect_service`, `DefectQuickCreateDialog` | Nothing new expected |
| Import/export | `import_export_service`, `import_sessions`, `background_jobs`, `MappedImportFlow` | Repository scope, export history |
| Audit | `core/audit.py`, `audit_service` | Repository action events |
| Notifications | `notification_service.notify` | Allocation and approval events |
| Storage | `core/storage.py` (local and S3) | None |
| Global library | none | Whole feature |

## 3. Proposed new entities (only what is missing)

Platform-owned, no `tenant_id`, no tenant write access:

- `global_test_cases` and `global_test_case_versions` (same template columns as tenant tables, publish status, immutable once published)
- `global_domains`, `global_products` (hierarchy for the library)

Tenant-owned, RLS applied:

- `repo_domains`, `repo_products` (domain, product, sub-product; optional tag over `test_modules`)
- `approval_workflows`, `approval_workflow_steps`, `test_case_approvals` (linked to `test_case_version_id`)
- `test_allocations` (project, source case or suite version, priority, start/due dates), `test_allocation_assignees`
- `repository_settings` (approval mode, defaults)
- `repository_audit_logs` only if the existing audit cannot carry the events (to be decided in Phase 2)

Columns added to existing tables: `test_cases.source_global_case_id`/`source_global_version` (copy lineage), `test_suites` version support. Nullable and additive only; nothing dropped.

Entitlement: a `repository.global` feature flag on `plans` (platform-controlled), checked on every global-library read.

Not created because they already exist: `test_executions` (= `test_run_cases`), `test_evidence` (= `attachments`), `repository_import_jobs` (= `import_sessions` and `background_jobs`), `test_assignments` (covered by `test_allocation_assignees` and `test_run_cases.assigned_to`).

## 4. Open design question for Phase 1

Because tenant test cases are project-scoped, a "My Repository" needs one of:

- **A (recommended):** make `project_id` nullable on `test_cases` so repository cases are tenant-level and are cloned into a project on allocation. Requires a migration and a review of every query that assumes a project.
- **B:** keep cases project-bound and treat "My Repository" as a designated repository project per tenant. No schema risk, but it is a workaround, and allocation across projects would copy cases.

## 5. Permissions

Existing `testcase.*` and `requirement.manage` codes remain. Proposed new codes follow the spec's list (`repository.*`, `allocation.*`, plus `execution.review`). The mapping to existing roles, and which spec codes are redundant with `testcase.*` and `execution.*`, is to be confirmed in Phase 1; new codes need a migration and `route_permissions.txt` entries. Global management (`repository.global.manage`) is a platform admin capability and is not granted through tenant roles.

## 6. Risks

- Nullable `project_id` (option A) touches many existing queries, dashboards and RLS-adjacent logic.
- Suite versioning changes behaviour of `create-run` from suite.
- Platform-owned tables must be read-only to tenant sessions at the database level (a role or policy), not only in code.
- Approval workflow must not break the existing single-reviewer flow; default mode keeps current behaviour.
- Entitlement checks must be server side.

## 7. Phase plan

0 impact (this document), 1 foundation, 2 versions and approval, 3 import/export, 4 suites and allocation, 5 execution workspace, 6 dashboards. Each phase: migration, backend, UI, RBAC, targeted tests, docs sync, then stop for approval. No commits are made unless asked.
