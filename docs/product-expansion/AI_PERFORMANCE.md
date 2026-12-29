# AI platform: performance and sizing (ADR-234)

Date: 2026-12-29. Machine: Intel i5-1145G7 (4 cores, 8 threads), 15.7 GB RAM, no GPU. Postgres 16 and Ollama in Docker Desktop (WSL2).

## Non-model endpoints at volume

`backend/tests/test_ai_perf.py` (opt-in: `QTEST_TEST_DB=qtesthub_perf AI_PERF=1`) seeds one organization on a throwaway database with:
- 5,000 AI runs over 85 days, across three agents;
- 20,000 run steps (one model call and three tool calls per run);
- 2,000 draft records;
- 1,000 ratings.

It then times each endpoint through the API: the median of 7 calls after one warm-up, including authentication and serialization.

| Endpoint | First measurement | After the fix | Without table statistics |
|---|---|---|---|
| Task list, first page | 66 ms | 61 ms | 66 ms |
| Task list, filtered by status | 67 ms | 64 ms | 59 ms |
| Dashboard (30 days) | 80 ms | 74 ms | 82 ms |
| Analytics, 30 days | **1,047 ms** | 112 ms | 132 ms |
| Analytics, 90 days | **2,908 ms** | 130 ms | 154 ms |
| Reviews list | 105 ms | 96 ms | 106 ms |
| Approvals, all | 65 ms | 52 ms | 61 ms |

**Found and fixed.** Analytics counted model calls by joining every run in the period to its steps. The planner looped over all of the organization's steps once per run: 4.9 seconds in `EXPLAIN ANALYZE`, with 115,000 buffer hits for 5,000 rows. Steps are now summed per run in one pass, then joined to the runs. That brought analytics to about 0.13 s, and it stays there even without table statistics (the "without" column), so a stale plan cannot bring the problem back.

The test fails if any endpoint takes more than 1.5 s, which would catch a regression like this one. The run purge and analytics also use the new index `ix_ai_executions_tenant_finished`.

## Model calls

Timings from the evaluation runs of 2026-12-29: `qwen3:4b`, CPU, model already loaded, nothing else running. They were recorded as baselines with `--record`.

| Task | Calls | Time per call |
|---|---|---|
| Defect suggestion (`analyze_defect`) | 3 | 45–132 s (median 57 s) |
| Status report prose (`qa_status_report`) | 2 | 35–52 s |
| BRD extraction, one fixture (`brd_to_drafts`) | 5 | 44–152 s |
| Domain check (`check_requirement`) | 3 | 36–45 s |
| Premium explanation (`validate_premium`) | 3 | 41–50 s |
| Document field search (`validate_policy_document`) | 2 | 97–110 s |

The three evaluation suites took 5.6, 8.6 and 5.9 minutes. Earlier phases found that calls take more than twice as long when other heavy work shares the CPU (`AI_INSURANCE_EVAL.md`).

## Sizing

- **One model call at a time.** The worker's AI lane runs one AI task at a time for the whole installation, and Ollama loads one model. On this CPU a model call takes 35 seconds to about 2½ minutes, so the lane completes roughly 30–100 single-call tasks an hour. A BRD takes about a minute per batch of text plus a minute per requirement checked, in turns, behind other tasks.
- **Memory.** `qwen3:4b` at 4-bit takes 3.2 GB once loaded (4,096-token context). The `ollama` container used 4.5 GB of its 5 GB cap with the model loaded.
- **What makes it faster.** A GPU, or a CPU with more cores and memory bandwidth. Generation speed depends mostly on memory bandwidth, so a server with more memory channels than this two-channel laptop generates faster. A bigger model gives better answers but is slower on the same hardware; measure with `scripts/ai_benchmark.py` before switching.
- **The rest of the product is not affected.** AI work runs only in the worker's AI lane, and the API answers in under 0.2 s at the volume above. Retention keeps the run tables near 90 days of use.
