# 12 · Feature inventory comparison (Stage 3)

Document 01 listed what Q-Vera contained before any change. This compares it with the code now. The baseline is commit `cfe4372` (the last commit before Wave 0); "now" is the working tree at the end of the leftovers batch (5.6). The comparison is mechanical: it reads the code, it does not click through the product.

## Result in one line

**Nothing in document 01 was removed.** Every frontend route path, every backend endpoint and its permission guard, every database table and every module directory is still there. Six endpoints, one table and four migrations were added; the one feature the audit asked to rename was renamed.

## How each part was checked

| Part of doc 01 | Check | Baseline | Now | Removed | Added |
|---|---|---|---|---|---|
| Frontend routes (`App.tsx`, section 1) | every `path="..."` attribute | 75 | 75 | 0 | 0 |
| Backend endpoints (section 4) | method and path in `backend/tests/route_permissions.txt` | 524 | 530 | 0 | 6 |
| Permission guards | the guard recorded for each endpoint that exists in both | 524 | 524 | none changed | |
| Database tables (section 5) | every `__tablename__` in `app/models` | 95 | 96 | 0 | 1 |
| Module code (section 3) | each `routes/...`, `components/...`, `lib/...` and `..._service` path named in the table | 16 | 16 | 0 | |
| API modules (section 4) | each module named with an endpoint count | 55 | 55 | 0 | |

(Document 01's heading says 58 modules; its table names 55 with endpoint counts, and all 55 are present. I did not work out which three the heading counts beyond those.)

### What was added

| Kind | Added | Why |
|---|---|---|
| Endpoint | `GET /defects/{id}/requirements`, `GET /requirements/{id}/defects` | Defects and requirements linked both ways (Wave 1) |
| Endpoint | `POST /execution-steps/{id}/verdict/undo` | Undo for a mistaken N/A or verdict (3.3) |
| Endpoint | `GET /me/pins`, `PUT /me/pins/{kind}` | Favourites and recents stored per person (2.5) |
| Endpoint | `GET /ops/metrics` | Prometheus scrape target, off unless `METRICS_TOKEN` is set (5.1) |
| Table | `user_pin_lists` | The pins above |
| Migrations | `d1f5b7c9e3a2` (invite project ids), `e2a6c8d0f4b1` (notifications for a fixed defect, a task given to someone and a signed release), `f3a9c5e1b7d4` (pins), `a4c6e8b0d2f5` (session token hash) | |

### What changed without being removed

| Item in doc 01 | Now |
|---|---|
| Project tab "Tasks" | Called **Work items**. Route, API and permissions unchanged (ADR-227). |
| Project tab "Planning" | Called **Plan** (2.4); `test-plans` URL unchanged. |
| `routes/testrepository/` ("wrapper only") | Merged into `routes/testcases/` (4.7); the URL is unchanged. |
| `defect_service`, `reporting_service`, `allocation_service`, `test_case_service` | Packages with the same import surface (4.2, 4.2b). |
| Three import stacks | Preview-session code shared in `import_pipeline` (4.3b); the three stacks still exist. |
| Possibly dead endpoints (section 4) | Not removed. The UI uses only `detect-columns` and `mapped` of the legacy CSV import; the rest of it is marked deprecated. |

## What this does not show

- **It does not prove the screens work.** A route that exists can still render the wrong thing. The screens were exercised by component tests only; no real-browser session was run on the changed screens (see doc 08).
- **Document 01's "unverified" section (8) was not re-opened.** The items listed there were not checked.
- **Endpoint behaviour was not compared**, only existence and guard. Behaviour changes are recorded batch by batch in doc 09.
- **Redirect compatibility** (doc 01, "Redirects kept for compatibility") was confirmed only by the unchanged `path` attributes and the redirect tests that already exist in the frontend suite.
