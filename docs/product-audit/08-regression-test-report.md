# 08 · Regression test report

## Stage 1 status: no tests were executed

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

## Results table (to be filled during Stage 2/3)
| Batch | Tests run | Result | Notes |
|---|---|---|---|
| — | — | — | Nothing executed yet |

## Remaining risks (Stage 1)
- All findings are static; some may be refuted by runtime behaviour or already recorded in `docs/KNOWN_GAPS.md` (not cross-checked).
- RLS coverage relies on a test that was not run.
- The graph report (`graphify-out`) is a month old.
