# 05 · Architecture, database and infrastructure audit

**Stage 1, read-only; nothing was built, run or profiled.** Severity P0–P3 as in the other documents. Rule for Stage 2: refactor only where the benefit is clear, keep API contracts, add no dependencies unless necessary.

## 0. Headline
The platform is mature and well hardened (non-root images, one-shot migrate, bounded logs, resource limits, structured logs with request ids, single Alembic head, bundle budget gate, CI). The risks are **structural debt**, not operational holes: six very large service files, three import stacks, mega-components, a duplicated nginx config, no metrics, and CI that gates quality only partly.

## 1. Frontend
| ID | Sev | Finding | Action |
|---|---|---|---|
| FE1 | P3 ✔ | React Query is the single server-state layer (`main.tsx:16-24`, staleTime 30s, no retry on 403); context only for auth/toast/dirty-form; no redux/zustand. `apiFetch` is a solid typed client with timeout, `ApiError`, non-JSON handling. | None |
| FE2 | P2 | Three modules bypass `apiFetch` with raw `fetch`: `api/attachments.ts:115`, `api/export.ts:28`, `api/platformAdmin.ts:99`. They lose timeout and error normalisation. | Add a blob option to `apiFetch` |
| FE3 | P2 | 25+ files over 500 lines mixing fetching, derived state, layout and dialogs: `TestCaseFormPage` 922, `TestCasesListView` 868, `widgets.tsx` 851, `DefectsList` 821, `GlobalLibraryPanel` 771, `AllocationsTab` 757, `UsersRoles` 746, `TestRunDetail` 736, `RolesPermissions` 732. | Split into data hook + view + dialogs, starting with the first four |
| FE4 | P2 | `TestCasesListView` and `DefectsList` implement the same list pattern separately despite shared `components/list` and `components/table`. *(Partly inferred from size/layout.)* | Extract a `useListState`/entity list shell |
| FE5 | P2 | Three import wizards: `components/import/ImportWizard` 641 lines, `RepositoryImportWizard` 679, `MappedImportFlow` 203 — mirrors the three backend stacks. | One wizard shell with per-entity adapters |
| FE6 | P2 | `react-hook-form` + `zod` + resolvers used in two files only (Login, ProjectForm); every other form is hand-rolled `useState`. | Adopt in the big forms or drop the packages |
| FE7 | P2 | Three raw-`fetch` callers and 54 flat API modules with hand-synced types; no generation from OpenAPI (and no `response_model`s to generate from). | Consider generated types after backend schemas exist |
| FE8 | P2 | Large lazy chunks (elk 1.5 MB, mermaid 629 KB, cytoscape 442 KB, katex 259 KB, recharts 275 KB) load only on docs/reporting pages; initial JS is gated at 520 KB in CI. `dist` may be stale. | Keep the gate; lazy-load recharts per route if needed |
| FE9 | P3 | Almost no memoisation; hot spots are large lists and `widgets.tsx`. | Profile before adding |
| FE10 | P3 | Linter has only two rules enabled (`rules-of-hooks`, `only-export-components`). `tsc` has `noUnusedLocals/Parameters`. TypeScript `strict` could not be confirmed from `tsconfig.app.json`. | Enable `correctness`; check `tsc --showConfig` |
| FE11 | P3 | Three similarly named directories: `routes/testcases` (real UI), `routes/testrepository` (one wrapper + saved-filter helper), `routes/repository` (separate module). | Merge `testrepository` into `testcases` |
| FE12 | P3 | `routes/_DesignPreview.tsx` is dev-only by design (tree-shaken); keep. No unused-export scan was run. | Run `knip` |
| FE13 | P2 | 123 vitest files weighted to `src/lib`; most big route components rely on e2e (nightly). No coverage threshold. | Coverage floor; component tests as files are split |
All checked runtime dependencies are imported (clsx, cva, tailwind-merge, uqr, mermaid, recharts, react-markdown, remark-gfm, rehype-slug, zod, resolvers, react-hook-form). Two fontsource packages unverified.

## 2. Backend
| ID | Sev | Finding | Action |
|---|---|---|---|
| BE1 | P1 | Six–eight service files of 1,300–2,700 lines: `defect_service` 2727 (83 top-level defs: CRUD, workflow, dedupe, search, bulk, custom fields), `reporting_service` 2612, `allocation_service` 2170, `test_case_service` 2009, `import_export_service` 1886, `repository_service` 1708, `execution_service` 1667. Graph report: `defect_service` is the top hub (101 nodes). | Split into packages (`defects/{crud,workflow,query,bulk,dedupe}.py`) behind a facade so API imports do not change |
| BE2 | P1 | **Three import stacks (~4,500 lines):** `import_export_service` (1886), `csv_import_service` (1344), `repository_import_service` (1328) plus mappers, templates, column definitions and three route files, each with its own validate/commit/rollback flow. | One `ImportPipeline` (parse → map → validate → commit) with per-entity strategies; first confirm which legacy `csv_import` routes the UI still calls |
| BE3 | P1 | `app/repositories/` is empty. Real layering is api → services → models with queries inside services. API layer is otherwise thin (queries in only `api/reporting.py` and `api/auth.py`). | Correct the docs, or extract query modules from the biggest services |
| BE4 | P2 | Import cycles masked by function-local imports: `audit_checkpoint_service`↔`audit_service`/`platform_audit_service`, `export_service`↔`job_service`, `owner_access`↔{defect,requirement,test_case}_service. `search_service` imports private `reporting_service._accessible_project_ids`. | Invert `owner_access` via a registry; make the helper public |
| BE5 | P2 | 26 `except Exception`/bare/`pass` across 15 files (`repository_export_service` 4, `worker.py` 3 …). Some are best-effort cleanup. | Log with `exc_info`; review each |
| BE6 | P2 | JSON logs have request id but no tenant/user context and no PII filter in `core/logging.py:27-41`; ~25 `print(` calls unclassified. | Context vars, scrub emails, use the logger |
| BE7 | P1 | **No operational metrics**: no Prometheus/OTel, no pool gauges; only optional Sentry, JSON logs and `/ready`. | Add a metrics endpoint and alert rules |
| BE8 | P2 | **API consistency:** no `response_model` declarations (no OpenAPI response schemas); three pagination styles (`page/page_size`, `limit/offset`, optional `cursor`), differing defaults (20/25/100/200); some modules prefixless with embedded full paths; naming mixes hyphen/underscore and singular/plural. | Document one convention; apply to new endpoints; schemas first on hot paths |
| BE9 | P2 | N+1 suspects (explicit queries in loops): `allocation_service.py` ~217, 370, 512, 522, 1325, 1399-1421 (e.g. `_current_assignment` per row, per-allocation `select(User)`); also `account_recovery`, `reporting`, `report_schedule`, `defect`, `auth` services. Static scan only. | Batch-load; measure first |
| BE10 | P2 | Unbounded GET lists: comments/attachments per entity, milestones, sprints, builds, releases, modules, suites, plans, shared steps, project allocations, teams, run-case steps, repo suite collections/versions, requirement/task/defect history and retests, `/users`. Naturally small today. | Add `limit`; cap history endpoints |
| BE11 | P2 | `mask_pii_in_response` (`BaseHTTPMiddleware`) buffers, parses and re-serialises every JSON response; blocks streaming. XLSX/PDF and several CSV exports are generated inline. | Pure-ASGI middleware or masking at serializer level; offload large exports |
| BE12 | P2 | Caches are per process (`ttl_cache`, 20s report cache); with 4 workers they are four cold caches. Acceptable at current scale; shared cache would need Redis (not in stack). | Note; no change now |
| BE13 | P3 | Sync SQLAlchemy/psycopg3 with threadpool; five `async def` modules (uploads, settings, main). Fine if no blocking DB call runs on the loop. `PyJWT` not found imported in `app` (verify before removing). `fastapi 0.115.6` / `pydantic 2.10.4` are old (deferred CVE work recorded as GAP-19). | Verify; schedule upgrade |
| BE14 | P3 | ~25 near-duplicate dashboard/report surfaces: `reporting`, `dashboards`, `project_dashboards`, `report_builder`, `delivery_reports`, `repository_analytics`, plus `my_work`/`calendar` aggregation. | Share aggregation functions; do not merge APIs |

## 3. Database and migrations
- **P3 ✔** 113 revisions, single head, all have `downgrade` (existence only; whether RLS/role downgrades are real or no-op is unverified). RLS forced on tenant tables; tests enumerate exceptions and check the app role is not superuser/BYPASSRLS/owner.
- **P2** Revision file names are random hex, not ordered. Set `file_template` with a timestamp.
- **P3** App-role passwords are set by migration from env; rotation requires matching values. Document or make idempotent with `ALTER ROLE`.
- **P2** `project_members` has no `tenant_id`/RLS (isolation relies on joins); `role_permissions` likewise. Safe today; fragile for future queries (see security doc C12).
- **P3** No ORM `relationships`; fine, but history and count queries are hand-written everywhere.
- Index coverage not compared with query predicates; five dedicated performance migrations exist. `search_service` uses `ilike '%q%'`; trigram indexes exist in five migrations but column coverage is unverified.

## 4. Infrastructure
| ID | Sev | Finding | Action |
|---|---|---|---|
| IN1 | P2 | `backend/Dockerfile`: single stage, base not digest-pinned, no hash-pinned pip, starts as root then `su app` in a shell wrapper, so PID 1 is `sh` and SIGTERM may not reach uvicorn. | `exec` in the `su` string or `setpriv`; multi-stage |
| IN2 | P2 | `docker-compose.prod.yml` lacks `read_only`, `cap_drop`, `no-new-privileges`; no backup service or schedule; no log shipping/metrics; env blocks duplicated across api/migrate/worker. | Hardening flags; `x-env` anchor; documented cron |
| IN3 | P1 | **Dev compose defaults weak role passwords** (`qtesthub_app`, `qtesthub_identify`) and auth rate-limit multiplier 10; ports bound to localhost only; prod validator guards production. | Warn at startup if defaults are used with a non-development environment |
| IN4 | P2 | `deploy/nginx/reverse-proxy.conf` (canonical) vs `deployment/nginx/nginx.conf` (hand-synced copy, comments already drifted); `deployment/scripts/*` delegate to `scripts/`. `deploy/nginx/certs/` is empty. | Delete the copy or generate it; merge folders |
| IN5 | P2 | Backups are manual scripts with test-restore verification; no scheduler or off-host target. Script contents not reviewed. | Schedule and off-site copy |
| IN6 | P2 | CI: full `ruff check .`, `ruff format --check` and `mypy app` are `continue-on-error`; the 2000-row import speed test is deselected (GAP-69); e2e only nightly. | Ratchet mypy on a subset; make lint blocking |
| IN7 | P3 | Makefile has only up/down/logs/migrate/seed; no test/lint/build/backup targets. | Add |
| IN8 | P3 ✔ | Prod compose: required-secret guards, no DB port, limits, log rotation, project name, ClamAV; `frontend/Dockerfile.prod` multi-stage, unprivileged nginx. `.env` gitignored; `.env.example` placeholders only. | None |

## 5. Documentation weight
`docs/`, `architecture_documentation/`, `qa_security_assessment/`, `backend/app/docs_content/` (1.4 MB) and `frontend/public/` (1.4 MB) mirror each other; CI enforces `sync_docs --check`. Maintenance cost, but controlled. This audit folder (`docs/product-audit/`) is **not** part of the mirror; decide in Stage 2 whether it should be.

## 6. Graph report (2026-11-21, 4,456 nodes / 19,071 edges / 159 communities)
God nodes (`Session` 805, `envelope()` 333, `SessionContext` 320, `apiFetch()` 267, `Button` 172, `record_audit_event()` 168, `set_tenant_context()` 151) are healthy foundations. The concern is `defect_service` and `test_case_service` acting as hubs (BE1). Report is a month old; graph may be stale.

## 7. Not verified
TypeScript strictness; unused exports; PyJWT use; PII in logs; backup script contents; downgrade quality; `dist` freshness; re-render behaviour; classification of `print` calls; line-by-line overlap of the three import stacks (inferred from structure).
