# Load and Stress Test Report

Date: 2026-12-05. Environment: local Docker (8 logical CPUs, 7.6 GB), Postgres 16 shared with the dev stack, API = same image/settings as dev (2 uvicorn workers, pool 8+8), isolated database `qtesthub_perf` seeded with `seed_loadtest.py --scale 0.2` (40k test cases, 10k runs, 100k run cases, 200k steps, 20k defects, 100k audit rows). Numbers come from a laptop-class dev box with client and server on the same machine, so use them for relative comparison, not capacity planning.

Tools: `backend/scripts/loadtest_api.py` (read endpoints, c=1 and c=20), new `backend/scripts/loadtest_workflows.py` (whole workflows incl. writes; load, stress ramp, smoke).

## 1. Findings (before any change)

**Capacity is about 15 requests/s per API container** for a realistic mix (50% browse, 20% execute, 15% author, 10% defect, 5% report). Beyond about 25 concurrent users it collapses instead of plateauing:

| Users | req/s | p50 | p95 | errors |
|---:|---:|---:|---:|---:|
| 10 | 12.2 | 0.7 s | 1.6 s | 0% |
| 25 | 15.6 | 1.4 s | 2.6 s | 0% |
| 50 | 7.6 | 5.0 s | 14.4 s | 0% |
| 100 | 7.0 | 10.9 s | 24.8 s | 0.1% |
| 200 | 5.1 | 8.2 s | 106 s | 20% |

Single-user latency of the heaviest read endpoints at 40k cases (admin): case list 135 ms, search 0.8 to 1.1 s, `defects` list without `page_size` 3.9 s and 2.3 MB, `project test-runs` 1.0 s and 206 KB (unpaginated), audit verify-chain 8 s, compliance XLSX 6 s. At concurrency 20 the same list endpoints take 2.5 to 8.7 s.

Root causes found (pg_stat_statements, py-spy):

1. **Per-request overhead on every authenticated call**: about 11 round trips plus an `UPDATE sessions` and `COMMIT` (a WAL flush) just to refresh `last_seen_at`. Each query is cheap (0.03 to 0.25 ms) but the round trips cost 17 ms of a 26 ms `/auth/me`.
2. **Audit hash-chain advisory lock** (`pg_advisory_xact_lock`): every write in a tenant serializes on it; mean wait 52 to 64 ms at only 20 users (largest single DB cost). By design (ADR-016), so not changed.
3. **Dashboard summary** scans all step verdicts on each (20 s cached) miss: 536 ms mean at 200k steps, grows linearly.
4. **Case-list `count(*)`** 158 ms, defects list 102 ms mean at 40k/20k rows.
5. **Unbounded list endpoints** (`/defects` without `page_size`, `/projects/{id}/test-runs`) grow with data, so load that writes makes later requests slower.
6. **Sign-in** costs three argon2 operations (password verify, MFA code hash, MFA code verify); 200 sign-ins took minutes.
7. `entity_counters` upsert 44 ms mean (per-tenant row lock for display ids), same serialization pattern as 2.

## 2. Change made

`backend/app/core/auth.py`, `backend/app/core/policy.py`:
- `last_seen_at` is rewritten at most once a minute (same rule platform sessions already use), removing a write and commit from every request.
- Tenant status and IP allowlist read in one query (new `check_ip_allowlist`); user and role read in one query.

A/B on identical clean database state (template restored between runs), ramp 10/25/50 users, think 0.3 s:

| Users | before: req/s, p95 | after: req/s, p95 |
|---:|---|---|
| 10 | 4.2, 5.1 s | 10.9, 1.9 s |
| 25 | 0.8, 105 s (25% errors, stall) | 10.6, 4.9 s (0 errors) |
| 50 | 7.3, 13.3 s | 11.6, 7.3 s |

Caveat: the "before" run is noisy (it includes a stall at 25 users), so treat the size of the gain as indicative; the direction was consistent across runs.

## 3. Follow-up changes (ADR-177)

Implemented after the first round: (1) the audit entry is written at commit instead of when recorded, so the per-tenant advisory lock is held for a head read, the inserts and the commit; events of a rolled-back transaction or savepoint are dropped; (2) the dashboard summary reads trigger-maintained `step_verdict_totals` instead of scanning all steps (30-day baseline cached 15 minutes per worker); (3) `GET /defects` without `page_size` is capped at 1,000 and `GET /projects/{id}/test-runs` returns the newest 200 and accepts `page`/`page_size`; the Overview dashboard and project overview now use the paged defect list; (4) dev compose runs 4 workers with 6+6 pools (as prod did).

**Verified**
- Step totals equal a direct scan exactly: after the migration backfill on the 200k-step dataset, and after live verdict writes (116,845 / 16,680 / 66,600). Reading them takes 26 ms against 474 ms for the scan (about 18x).
- New tests (`tests/test_load_optimizations.py`): events written at commit with a verifying chain, dropped by rollback, dropped by a rolled-back savepoint (kept for a released one); totals follow verdicts, changed verdicts and run soft-delete/restore; capped and paged run list. 110 related tests passed (audit, repository, imports, schema isolation, dashboard, reporting, execution, defects).

**Not verified: end-to-end gain from the second round.** The final ramp (4 workers, all changes) gave 4.2 / 6.9 / 7.4 / 8.5 req/s at 10 / 25 / 50 / 100 users with 0.6 to 3.4% errors, all `RemoteProtocolError`: one uvicorn worker died and was restarted during the run (cause not found; no OOM flag). The same host also gave 12.2 and then 4.2 req/s for identical old code on different runs, so ramp numbers on this shared laptop are not comparable between runs. Repeat the A/B on a quiet dedicated host, and look into the worker death, before trusting any throughput claim for these changes.

## 4. Recommended next steps (not done)

1. Find why a worker died under overload, and fail fast instead (the 200-user run ended in 30 s connection-pool timeouts returning 500).
2. Take `entity_counters` display-id allocation off the long-held row lock (same pattern as the audit lock).
3. Cache role permissions for a few seconds; fold the three BaseHTTPMiddleware layers into one ASGI middleware.
4. Replace argon2 on the 6-digit MFA code with a keyed HMAC (needs security review).
5. Cursor pagination for deep offsets (`page=500`, audit offset 100000).
