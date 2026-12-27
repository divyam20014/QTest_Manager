# 08 · Regression test report

## Stage 1 status: no tests were executed (results of Stages 2 and 3 are further down)

Stage 1 is an audit-only stage. **No frontend or backend tests, migrations, builds, containers or browser checks were run**, and no source file was modified (only files in `docs/product-audit/` were created). Therefore nothing in documents 01–07 claims a feature "works" or a test "passes"; every statement is a reading of the code, and unverified items are labelled as such.

Observations about existing test assets (from reading, not running):
| Asset | Observation |
|---|---|
| `backend/tests/test_route_permissions.py` | `PUBLIC_ROUTES` appears out of date (lists removed `/auth/identify`, omits four recovery routes); expected to fail at HEAD (security doc C7). **To be run first in Stage 2.** |
| `backend/tests/test_tenant_isolation_schema.py` | Authoritative RLS coverage check; not executed in this audit |
| Backend suite | ~142 test files; last recorded full run in project notes (2026-11-30): 2,100 tests, 2,097 passing; 2000-row import speed test is a known borderline failure |
| Frontend | 123 vitest files, 85 Playwright specs (nightly in CI); no coverage threshold |
| CI | ruff (app) blocking; full ruff, format and mypy report-only |

## Stage 2 and 3 validation plan
Run scoped tests per batch, never two pytest runs at once, vitest from PowerShell with `F:\`, e2e only against a throwaway stack (never the real `qtesthub` database).

| Check | When | How |
|---|---|---|
| Route-permission and tenant-isolation tests | Before the first batch and after any API/permission batch | targeted pytest |
| Per-batch unit/integration tests | Each batch | scoped pytest/vitest |
| Migration round trip (upgrade, downgrade, upgrade) | Batches 1.11, 4.7, 5.x | throwaway DB |
| Redirect test over every route in doc 01 | Wave 2 | vitest |
| Role matrix (admin, manager, qa_lead, tester, custom, project-override roles) | Waves 1–3 | backend permission tests plus UI role tests |
| Import/export, reports, dashboards | Waves 1, 3, 4 | targeted tests plus fixtures |
| Responsive and console errors/backend logs | End of Stage 2 | browser check on throwaway stack |
| Full backend, full frontend, `tsc`, lint, build, bundle budget, e2e | Once, end of Stage 2 | background run |
| Feature-inventory comparison (doc 01 vs final) | Stage 3 | route/endpoint/table diff plus checklist |

## Results (Stage 2 and 3, final run)
| Check | Result | Notes |
|---|---|---|
| Full backend suite | **2,387 passed**, 0 failed, 1 deselected | Coverage 95.14% against the 93% floor; about 3 h. Deselected on purpose: `test_csv_import.py::test_bulk_import_2000_rows_under_2_5_seconds` (the known borderline speed test) |
| Full frontend suite with coverage | **163 files, 1,107 tests passed** | The coverage floors held (exit 0); I did not read the percentages |
| `ruff check .`, `mypy app` (344 files), `sync_docs --check` | clean | Re-run at the end, after the last code change |
| Frontend `tsc -b --noEmit`, `npm run lint`, `npm run build`, `check:bundle` | pass | Lint has warnings, no errors; bundle 435.2 KB of 520 KB |
| Unit tests for the files changed by the e2e fixes | 34 passed (6 files) | switcher, pin sync, dashboards, overview |
| Migrations on a non-test Postgres | pass | baseline, head, baseline, head; old session rows kept with `token_hash` NULL |
| nginx (production web image, stub API, own network) | pass | http to https 301; SPA fallback 200; `/api/v1/ops/*` 404 at the edge; security headers present. Not checked: the forwarded-for header at the edge |
| Playwright, first full run | 204 passed, 3 skipped, 60 failed or not run | Causes: the sidebar switcher name (about 20 specs, a real defect), stale specs after the renames and layout changes, two real pin-sync data-loss races, the KPI card corner click, and spec timing races |
| Playwright, clean full run after the fixes | **313 passed, 5 skipped, 3 failed, 7 not run** (328 tests, 2.3 h) | The 3 failures were `defect-standard` (a tick made during a re-sort), `mobile-screens` (the 90 s budget against first compile of a route) and `nav-workspace` phone (axe ran before the page heading rendered). The 7 not run sat after them in the same files |
| Playwright, re-run of the three files after spec fixes | **all pass** (`defect-standard` and `mobile-screens` in one re-run, `nav-workspace` alone: 14 of 14) | The re-run also found two stale steps in `nav-workspace` (the Test Runs route on a phone; the star already pressed on the dark run). All were spec problems; none was an app defect |
| The 5 skipped Playwright tests | skipped by design | Screenshot-only (`OVERVIEW_SHOTS_DIR`, `PROJ_SHOTS_DIR`) and the Meridian demo tenant (`E2E_DEMO_TENANT`) |

**What this does not prove.** The final state was not run as one uninterrupted Playwright pass: the clean full run came first, then the three files that failed were fixed and re-run alone. The other 325 tests passed in the full run, before the last spec edits, which touched only those three files. The full backend suite was run before the last frontend edits and the frontend suite before the last spec edits; the later changes are small and were checked by the scoped runs above. No person walked through the success test from Stage 1 in a browser; the e2e specs are the only browser evidence. Not run: `make` targets (no `make` on this machine), `promtool`, the worker image, the cron and systemd files on a real host.

Spec changes that alter an assertion rather than a label are listed in doc 09, under the scope note for 2.9 to 4.3b.

## Remaining risks (Stage 1)
- All findings are static; some may be refuted by runtime behaviour or already recorded in `docs/KNOWN_GAPS.md` (not cross-checked).
- RLS coverage relies on a test that was not run.
- The graph report (`graphify-out`) is a month old.
