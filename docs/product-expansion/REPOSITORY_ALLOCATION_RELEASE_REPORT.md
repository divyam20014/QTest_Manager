# Test Case Repository & Allocation: release report

Covers ADR-162 to ADR-170. Nothing here is committed yet. Figures are from runs on 2026-11-30 unless stated.

Pipeline delivered: global library (platform) -> tenant repository -> suites -> project allocation -> tester assignment -> execution (existing workspace) -> defects (existing) -> reporting (repository overview).

## 1. Where things are documented

| Deliverable | Location |
|---|---|
| Architecture assessment (phase 0) | `docs/product-expansion/REPOSITORY_ALLOCATION_IMPACT.md` |
| Decisions | `docs/ARCHITECTURE_DECISIONS.md`, ADR-162 to ADR-170 |
| Schema and migrations | `docs/DATABASE_SCHEMA.md`, `docs/architecture/ENTITY_RELATIONSHIP_DIAGRAM.md` (Diagram 4) |
| API | `docs/API_SPECIFICATION.md` (repository, suites, allocation, analytics sections) |
| Users | `docs/USER_GUIDE.md` |
| Architecture portal | `architecture_documentation/` (diagram `erd-repository.mmd`) |

## 2. Migrations (apply in this order; current head `e1a3b5c7d9f2`)

| Revision | Content |
|---|---|
| `e5a7c9b1d3f4` | Repository scope on `test_cases` (`scope`, NULL `project_id`), hierarchy tables `repo_domains`, `repo_products`, `repo_modules` |
| `f6b8d0a2c4e5` | Platform global library tables (no `tenant_id`, platform-only RLS, immutability triggers), `plans.global_library_enabled`, `repository.*` permissions |
| `a7c9e1b3d5f6` | Approval workflow, approvals and decisions, archive columns, freeze triggers for approved repository versions |
| `c9e1f3a5b7d8` | Import session kind `repository_case`, `repository_import_jobs`, `repository_export_jobs` |
| `d0f2a4c6e8b1` | `repo_suites`, versioned suite tables (append-only), `allocation.*` permissions |
| `e1a3b5c7d9f2` | `test_cases.source_repo_case_id` / `source_repo_version`, `test_allocations`, `test_allocation_items`, `test_allocation_assignments` |

All six round-trip (upgrade, downgrade, upgrade). The last two were checked on a throwaway database on 2026-11-30; the earlier four in their phases.

## 3. RBAC mapping

Permissions are granted to system roles by the migrations. Tenants can still edit roles.

| Permission | Admin | QA Lead | Manager | Tester |
|---|---|---|---|---|
| `repository.view`, `repository.global.view` | yes | yes | yes | yes |
| `repository.create`, `repository.edit`, `repository.import`, `repository.export`, `repository.global.copy`, `repository.suite.manage` | yes | yes | yes | no |
| `repository.publish`, `repository.approve`, `repository.audit.view` | yes | yes | no | no |
| `repository.settings.manage` | yes | no | no | no |
| `allocation.view`, `allocation.create`, `allocation.assign`, `allocation.reassign` | yes | yes | yes | no |

Further rules enforced on the server, beyond the permission check:
- Maker-checker: approval follows the maker-checker rule covered by `test_repository_approval.py`.
- Allocation: the caller must be Admin, hold `project.view.all`, or be a member or owner of the project; every tester must be an active member who holds `testcase.execute` there.
- Analytics: the allocation half appears only with `allocation.view` and covers only visible projects.
- The global library is administered only from the Platform console (platform admin), gated per plan by `plans.global_library_enabled`. Tenants can browse and copy only.
- Routes naming an allocation are project routes: the project role applies.

## 4. Tests added

| Area | Backend | Frontend |
|---|---|---|
| Repository scope and isolation | 9 | |
| Global library | 13 | 6 |
| Repository API | 15 | 13 |
| Versioning and approval | 18 | 14 |
| Import and export | 26 | 15 |
| Suites | 9 | |
| Allocation and workload | 22 | 18 |
| Execution of allocated work | 2 | |
| Analytics / overview | 2 | 3 |
| Browser end to end | | 1 |
| **Total** | **116** | **69 + 1 e2e** |

Existing guard tests were also updated for the new routes, permissions and tables: route permissions, project parameters, tester visibility, tenant isolation, export completeness, project roles, the sidebar-order test and the design-system style test.

## 5. Regression report

**Backend, full suite** (2,100 tests, six parallel shards, 2026-11-30): **2,097 passed**; 3 flagged:
- `test_display_ids::test_reserved_custom_field_keys_are_refused` (setup error) and `test_performance::test_csv_import_2000_rows_http_round_trip_timing`: both **pass when run alone**; the failures happened while six processes saturated the CPU.
- `test_csv_import::test_bulk_import_2000_rows_under_2_5_seconds`: a performance check with a 2.5 s budget. It takes about 3.0 s on this machine. The previous commit, without any of this work, took 2.92 s on one run and passed on the next, so it is **borderline on this hardware and not caused by this work**. It is not resolved: run it on the CI machine.

The earlier wide regression (328 tests) found two guard failures, both fixed: the QA Lead permission set and the new `version` path parameter.

**Frontend, full suite** (701 tests, 98 files): the first full run found 4 failures, all caused by this work and fixed:
- `designSystem.test.ts`: off-scale `rounded` and `text-[10px]` classes in five repository files. Fixed.
- `WorkspaceSettings.test.tsx` (3 tests): they assumed 8 sidebar entries; the new Repository entry makes 9. Expectations updated.

A second full run (737 tests, 99 files, 4 workers) after those fixes: 735 passed, **2 failed with 5-second timeouts** in two of the new repository tests (`creates a test case in the chosen location`, `saves multi-level steps with their roles`) while the machine was busy, and 4 other files (`Login`, `CalendarView`, `combobox`, `ProjectMilestones`) hit "failed to start worker" under the same load. I gave the new repository and global-library test files a 20-second timeout, then re-ran those plus the 4 files that did not start: **10 files, 92 tests, all pass**. A third full run (3 workers, 19 minutes) failed once, on the existing `ProjectForm.test.tsx` test `creates a project from a name alone`: a 5-second timeout under load that passed when run alone. I gave that file a 20-second timeout. **The fourth full run, in a single pass, is clean: 103 files, 760 tests, all passed, with no worker start-up errors (977 s).** `tsc -b` is clean, `oxlint` shows only warnings that were already there, and `npm run build` succeeds.

## 6. End-to-end execution report

`e2e/repository-allocation.spec.ts`, run through `scripts/run_e2e.py` (own database `qtesthub_e2e`, ports 8100 and 5175; dropped afterwards; the development app and `qtesthub` database were not touched): **1 passed**.

Flow: a new tenant gets an Admin, a QA Lead, a Manager, a Tester and a project. Two repository cases are created and approved. In the browser: the Admin opens the repository and its Overview; the Manager runs the allocation wizard (pick cases, project, name, round-robin tester, review, allocate) and sees the allocation with both cases assigned; the Tester sees the work in My Work with the allocation name and opens it in the Execution Console, which shows the allocation and the repository version. Through the API: the Tester is refused a repository edit (403), records step verdicts, the Manager's allocation shows one passed case, and the analytics endpoint reports it.

Not covered in the browser: recording step results by clicking in the console (done through the API), approvals and the suite editor (covered by component and API tests), import/export files.

## 7. Security testing report

Covered by automated tests (all passing in the full run):
- **Tenant isolation:** forced row-level security on every new tenant table; schema test checks each; another organization sees and changes nothing (allocation, suites, repository, import/export, analytics).
- **Global library:** separate tables without `tenant_id`; writes only under the platform GUC; tenant sessions get read-only access; immutability triggers; entitlement flag checked.
- **Authorization:** permission matrix per route (`route_permissions.txt` guard); testers refused every repository write; allocation project, membership and tester eligibility checked on the server; visibility follows project membership.
- **Integrity at the database:** approved repository versions are frozen by trigger; suite version tables are append-only (UPDATE and DELETE revoked from the app role); allocation tables obey the archived-project guard; one current assignment per item by unique index.
- **Concurrency:** concurrent reassignments leave one current tester; stale suite writes get 409.
- **Input validation:** 422 for unknown ids, past due dates, bad names and plans; uploads go through the existing validated import pipeline.

Not done: no external penetration test or dependency audit was run for this work.

## 8. Deployment and migration

1. Back up the database (`scripts/db_backup.sh`).
2. Deploy the backend image, then run `alembic upgrade head` as the schema-owner role (the six migrations above, after your current head). They are additive. They add columns to `test_cases` and `import_sessions` (nullable) and relax `import_sessions.project_id` to nullable.
3. Existing data keeps `scope='project'`; no backfill is needed. Existing roles receive the new permissions through the migrations; custom roles do not, so grant `repository.*` and `allocation.*` where wanted in Admin > Roles.
4. Turn on **Global library** per plan in the Platform console if you want to offer it (`plans.global_library_enabled`, off by default), then load library content there.
5. Deploy the frontend. The sidebar gains a **Repository** entry for people holding `repository.view`; where it shows for a user who saved a custom sidebar order was not checked.
6. Rollback: `alembic downgrade` to the earlier head. Downgrades remove the new tables and columns, so repository data and allocations are lost; restore from backup if you need them back.

## 9. Known gaps

- Review requests send no notification.
- A deleted repository case cannot be restored from the app.
- An import cannot move a case back to Unclassified.
- Analytics are computed live on each request, without caching.
- Tests: the borderline performance test above; the frontend suite is slow on this machine (about 16 minutes) and its slower tests needed longer timeouts under load; browser coverage is one end-to-end flow.
- Phases 8 and 9 (AI, SaaS-readiness) were out of scope by decision.
