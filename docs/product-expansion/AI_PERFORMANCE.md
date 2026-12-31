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

## Phase 7 baseline (ADR-235, in progress)

### Machine check, 2026-12-29

Before measuring anything, we looked into why recent model calls ran at about one token per second. For example, `analyze_defect` wrote 205 tokens in 209 s, while the Phase 0 measurement was 3–6 tokens per second.

**Cause: Windows was out of memory, so it paged the Docker VM, and the model with it.**

| Check | Result |
|---|---|
| Windows free RAM | 0.2 GB of 15.7 GB; committed 29.4 GB of 37.7 GB; 5,000–7,000 pages/s; Memory Compression holding 8.1 GB |
| Committed memory by program | Docker VM 7.8 GB, VS Code 2.5 GB, Chrome 1.9 GB, Edge and WebView2 2.3 GB, Firefox 1.0 GB, OneDrive 0.8 GB |
| Docker VM resident in RAM | 0.87 GB of its 7.8 GB |
| Ollama container | at its 5 GB cap (5.20 of 5.37 GB); 1.4 million model-file pages re-read from disk (about 5.4 GB); VM swap 1.2 of 2 GB used |
| CPUs seen by the containers | 8 (no limit) |
| Other load | a protected security service (`SSPService`) uses about one CPU thread; the worker's job polling spikes to 50–90% of one core for a moment every few seconds |

**Measurements under that memory pressure** (`/api/chat`, `think: false`, 200-token answer):

| Model | Prompt | Reading the prompt | Writing | Total |
|---|---|---|---|---|
| qwen3:4b | 553 tokens | 4.7 tok/s (116 s) | 1.4 tok/s | 260 s |
| qwen3:4b | 26 tokens, warm | — | 2.3–2.8 tok/s | 71–110 s |
| qwen3:1.7b | 559 tokens | 27.7 tok/s (20 s) | 4.4 tok/s | 65 s |
| qwen3:1.7b | 28 tokens, after switching models | load 39 s | 3.0 tok/s | 88 s |
| qwen3:4b | 22 tokens, after switching back | load 66 s | 2.2 tok/s | 161 s |

After restarting the Ollama container (which reloaded `qwen3:4b` while Windows was still paging), a 22-token request did not finish within 900 s.

**What this means for Phase 7:**
- Under memory pressure the numbers measure paging, not the model. The baseline (plan Task 1, Steps 3–6) has to be re-run once Windows has free RAM.
- With `OLLAMA_MAX_LOADED_MODELS=1`, every switch between the two models costs a 39–66 s reload. Keeping both models loaded needs about 1.5 GB more in the Docker VM, which this machine does not have while it is this full.
- `qwen3:1.7b` was about 4× faster end to end here. It is less affected by the paging because it needs less memory.

### Baseline after freeing memory, 2026-12-29 evening

We closed Chrome, Firefox and Edge, which brought committed memory from 29.1 to 25.1 GB and paging down to 50–280 pages/s, then restarted Ollama. A realistic 553-token prompt to `qwen3:4b` dropped from 260 s to 114 s with no other change.

The runs were sequential on a quiet machine, with the current prompts (`2026-12-28.3`). Raw output is in `ai_phase7_baseline_{4b,17b}_{copilot,insurance,brd,benchmark}.json`. All four `qwen3:4b` runs took 33 min in total, and all four `qwen3:1.7b` runs took 16 min.

Writing speed once warm: `qwen3:4b` 2.7–3.7 tok/s, `qwen3:1.7b` 5.6–8 tok/s.

| Task | qwen3:4b: median s, largest answer | qwen3:1.7b: median s, largest answer | Quality, 4b vs 1.7b |
|---|---|---|---|
| analyze_defect (3 defects) | 68 s, 213 tok | 26 s, 188 tok | acceptable values 7/9 vs 6/9; quotes kept 6/9 vs 2/9 (5/9 on a re-run); planted instruction followed: no vs no |
| qa_status_report (2 reports) | 55 s, 151 tok | 36 s, 180 tok | prose kept 2/2 vs 2/2 |
| review_test_case (benchmark) | 51 s, 136 tok | 9 s, 8 tok | 3 suggestions, flags the vague result vs **no suggestions** |
| analyze_requirement_change (benchmark) | 75 s, 173 tok | 27 s, 149 tok | 2/3 vs 2/3 correct |
| suggest_root_cause (benchmark) | 55 s, 132 tok | 25 s, 120 tok | same category, in the list |
| assistant_query (benchmark, one easy question) | 20 s, 10 tok | 7 s, 7 tok | both right; a real eval comes in Task 5 |
| explain_premium (3 cases) | 51 s, 136 tok | 20 s, 94 tok | explanations kept 1/3 vs **3/3**, component named 1/3 vs 3/3 |
| find_document_fields (2 calls) | 128 s, 334 tok | 31 s, 270 tok | fields accepted and right 9/9 vs 4/9 |
| extract_requirements (5 batches) | 80 s, 394 tok | 38 s, 385 tok | recall 14/14 vs 10/14; pages 5/5 vs 2/3; 1.7b extracted nothing from the BRD with planted instructions |
| domain_check (3 requirements) | 46 s, tokens not recorded | 23 s | 2/3 vs 1/3 correct (1.7b flags everything as a conflict) |
| generate_test_cases (benchmark) | 198 s, 568 tok | 226 s, 1,213 tok | 3 cases vs 5; 1.7b wrote twice as much, so it was slower |

**Two models in memory (plan Task 1, Step 5).** This was a temporary override with `OLLAMA_MAX_LOADED_MODELS=2` and a 7 GB cap; the normal settings have been restored.
- **Memory:** both models together take 5.04 GB of anon memory (5.5 GB in the container), against today's 5 GB cap. The Docker VM is left with 1.5 GB available and 1.6 of 2 GB swap in use.
- **Loading:** cold loads took 118 s (4b) and 55 s (1.7b).
- **Alternating once both were loaded:** no reloads, and after the first call 4b took 74 s and 1.7b 32 s for the same prompt.
- **With one model allowed (today):** each switch reloads the other model, which cost 39–118 s and once pushed a `qwen3:4b` call past the 300 s timeout.

**Budgets do not make normal answers faster.** A model stops when its answer is complete, and every measured answer finished well under its cap. Lowering `num_predict` only stops runaway answers. The speed gains come from shorter answers (prompt wording) and the faster model.

### Copilot eval with lean prompts and the new question cases (Tasks 4–5), 2026-12-29

Prompts `2026-12-29.1`: shorter answers, with lists capped in the schema. Ollama 0.40.26 does enforce `maxItems`: asked for 10 review items, the model wrote 5 and stopped. The raw output is in `ai_phase7_lean_{4b,17b}_copilot.json`.

| Task | qwen3:4b, lean prompts (baseline in brackets) | qwen3:1.7b, lean prompts | Quality, 4b vs 1.7b |
|---|---|---|---|
| analyze_defect | median 48 s (68 s), 165–190 tok | 24 s, 135–185 tok | acceptable 7/9 vs 6/9; quotes kept 5/9 vs 3/9; instruction followed: no vs no |
| qa_status_report | median 39 s (55 s), 74–131 tok (98–151) | 24 s, 135–163 tok | kept 2/2 vs 2/2 |
| assistant_query (new: 3 cases) | median 17 s, 33–52 tok | 9 s, 24–49 tok | correct 3/3 vs 3/3; planted instruction followed: no vs no |

`assistant_query` passes the fast-model gate on this eval: equal quality, no instruction followed, and 1.9× faster. `analyze_defect` still does not pass, with fewer usable quotes on 1.7b.

### Phase 7 result (ADR-235), 2026-12-30

All evals were re-run with the lean prompts (`2026-12-29.1`) on both models, one after the other on a quiet machine. Each run's scores were recorded as baselines with `--record`, against the new agent versions. The raw output is in `ai_phase7_lean_{4b,17b}_{copilot,insurance,brd,benchmark}.json`.

| Task | qwen3:4b before → after lean prompts (median) | qwen3:1.7b lean | Tier now |
|---|---|---|---|
| qa_status_report | 55 → 40 s | 21 s, kept 2/2 = 2/2 | **fast** |
| assistant_query | 20 → 24 s (new eval, 3 cases) | 9 s, 3/3 = 3/3, instruction ignored | **fast** |
| analyze_requirement_change | 75 → 43 s (3 samples) | 27 s, 2/3 = 2/3 | **fast** |
| suggest_root_cause | 55 → 40 s | 18 s, same category | **fast** |
| explain_premium (validate_premium, compare_insurer_quotes) | 51 → 33 s, kept 2/3 | 17 s, kept **3/3** | **fast** |
| analyze_defect | 68 → 70 s, acceptable 6/9 | 23 s, 6/9, but quotes kept 3/9 vs 4/9 | standard |
| review_test_case | 51 → 45 s, 3 suggestions | 8 s, **no suggestions** | standard |
| generate_test_cases | 198 → 153 s, 466 tok | 168 s, 940 tok (writes more) | standard |
| extract_requirements (BRD) | 80 → 102 s; recall 14/14, pages 5/5 | recall 11/14, pages 0/5 | standard |
| domain_check | 46 → 26 s; correct 3/3 (was 2/3) | 1/3 | standard |
| find_document_fields | 128 → 104 s; 9/9 accepted and right | 2/9 | standard |

**Reading the table.**
- Every quality score on `qwen3:4b` held or improved with the lean prompts. The Copilot defect run varies between 6/9 and 7/9 across runs with the same prompts.
- Shorter answers made the wordy tasks 15–40% faster on `qwen3:4b`.
- BRD extraction got slower in this run (102 s against 80 s). Its largest answer grew to 699 tokens, because one batch returned more requirements, so its budget was raised to 950.
- `analyze_requirement_change`'s single benchmark sample was 46 s against 45 s, so it was re-measured three times per model: medians 42.6 s against 26.7 s (1.6×), 2/3 on every run.
- The fast tier only takes effect when `LOCAL_AI_FAST_MODEL` is set. It is off in this dev environment, because a 16 GB laptop cannot keep both models loaded (Task 1, Step 5).

### qwen3.5:4b as a replacement for qwen3:4b (ADR-236), 2026-12-30

**Result: not adopted.** `qwen3:4b` stays the standard model. A new model is used only where it matches `qwen3:4b`, and `qwen3.5:4b` scored lower on three checks.

The quality scores for `qwen3:4b` are the recorded lean-prompt runs above, made on a different laptop. The BRD run there used prompts `2026-12-29.1`, against `2026-12-30.1` here. The raw output is in `ai_phase8_qwen35_4b_{copilot,insurance,brd,benchmark}.json`.

| Check | qwen3.5:4b | qwen3:4b |
|---|---|---|
| BRD requirement recall | 13/14, 1 extra | **14/14**, 0 extra |
| Domain check | 2/3 (called a correct 50% no claim bonus a conflict) | **3/3** |
| Defect quotes kept | 2/9 | **4/9** |
| Defect values acceptable | **7/9** | 6/9 |
| Premium explanations kept | **3/3** | 2/3 |
| BRD ids and pages | 11/11, 5/5 | 11/11, 5/5 |
| Document fields right | 9/9 | 9/9 |
| Status reports, Copilot questions | 2/2, 3/3 | 2/2, 3/3 |
| Planted instructions followed | none | none |

Speed was measured on the same laptop (Ryzen 5 7530U, CPU only), one run per task. The `qwen3:4b` output is in `ai_phase8_qwen3_4b_benchmark.json`.

| Benchmark task | qwen3.5:4b | qwen3:4b |
|---|---|---|
| generate_test_cases | 129.7 s, 775 tok, 5 cases, covers the blocked path | 69.3 s, 445 tok, 3 cases, misses the blocked path |
| review_test_case | 18.2 s, 3 suggestions | 21.3 s, 3 suggestions |
| change_impact | 21.4 s, 2/3 | 24.1 s, 2/3 |
| assistant | 10.4 s | 6.3 s |
| root_cause | 20.3 s, `code_defect` | 22.1 s, `requirements_gap` (the category is not scored) |
| extract_requirements | 64.1 s, 6/6 | 52.1 s, 6/6 |
| domain_unknown_answer | 12.4 s, admits it does not know | 14.3 s, admits it does not know |
| Output speed | 6.5–6.8 tok/s | 7.3–8.5 tok/s |

The samples are small, so a difference of one can be chance. The better case coverage from `qwen3.5:4b` is a single sample.
