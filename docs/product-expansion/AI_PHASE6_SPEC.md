# AI platform Phase 6: hardening and release (spec)

Status: **approved 2026-12-29, built** (see "As built" at the end). Plan: `AI_INTELLIGENCE_AUDIT_AND_PLAN.md`, section 6. ADR-234 records the result.

Owner decisions (2026-12-29):
- **Regression: all 92 browser test files** on a throwaway database, plus a new AI browser test.
- **Documents to validate are deleted after 30 days.** Setting `AI_VALIDATION_DOC_RETENTION_DAYS`; 0 keeps them.
- **Feedback: helpful / not helpful.** One rating per person per result, with an optional reason and comment, changeable.
- **Baselines are stored and shown.** Each scripted evaluation run is saved, and Analytics shows the latest scores beside real use.

## Goal

Make the AI platform measurable, safe to keep running, and documented for release:
- people rate AI results, and managers see how each agent performs in real use next to its measured baseline;
- retention keeps the data the platform needs and drops what it should not keep;
- a security and permission sweep covers every AI table and route;
- the whole product passes its full backend, frontend and browser suites;
- the guides and a final report describe what was built, how well it works and its limits.

## Constraints that shape the design

- **No new model calls.** Analytics, feedback, retention and baselines are code and SQL. The model is used only by the evaluation scripts, which already exist.
- **Analytics never shows content.** Figures are counts, rates and durations. No prompt, answer, document text or comment appears in Analytics, and audit events carry no free text.
- **Baselines are not tenant data.** Evaluation runs score fixture files in the repo, not any organization's records, so one global table serves every organization.
- **Retention must not break review.** A run is purged only when nothing still waits on it.

## Scope

| # | Item | Notes |
|---|---|---|
| F1 | **Feedback record** | `ai_feedback`: the run (`execution_id`, kept as null when the run is purged), the agent key, agent version, capability and project copied from the run (so analytics outlives retention), the person, `rating` (`helpful`, `not_helpful`), `reason` (`wrong`, `incomplete`, `made_up`, `too_slow`, `other`; only with `not_helpful`), `comment` (up to 1000 characters), created and updated times. One row per person and run. |
| F2 | **Rate a result** | `PUT /ai/executions/{execution_id}/feedback` sets or changes the caller's rating; `DELETE` removes it. Only a finished run (completed, with warnings, partly completed, failed) can be rated, by anyone who can open that run. The run's detail returns the caller's own rating. Audited as `ai.feedback.recorded` with the rating and reason, never the comment. |
| F3 | **Where** | Helpful / Not helpful buttons in the task dialog (AI › Tasks, every run), on the defect AI analysis card and on a status report. "Not helpful" opens the reason and an optional comment. |
| N1 | **Analytics** | `GET /ai/analytics?days=7|30|90`, for holders of `ai.agent.manage`. Per agent and capability: runs by outcome, success rate (completed, with warnings or partly completed ÷ finished), runs with warnings, median and 90th-percentile duration, model calls and tokens per run, ratings (helpful, not helpful, helpful rate, the most common reasons), and, where it applies, the draft keep rate and approval apply rate. Also per agent version, so a new version can be compared with the last. |
| N2 | **Analytics tab** | AI › Analytics (holders of `ai.agent.manage`): period choice, summary figures, the per-agent table with the latest baseline beside real use, and a per-version table. |
| B1 | **Evaluation runs** | `ai_eval_runs` (global, like `ai_agents`; the application role may read and add, never change): suite (`brd`, `insurance`, `copilot`), agent key and version, capability, model, prompt version, number of cases, metrics (list of `{key, label, value, unit, target}`), run time and a note. |
| B2 | **Record** | `ai_eval_brd.py`, `ai_eval_insurance.py` and `ai_eval_copilot.py` gain `--record`, which saves the run's scores as one evaluation run per capability. Analytics shows the latest per capability and model, with the date. |
| R1 | **Run retention keeps review intact** | The 90-day purge skips runs that still have pending drafts or a pending approval. Feedback, approvals and schedules keep their figures when a run goes (their link becomes null). |
| R2 | **Documents to validate** | A daily sweep deletes documents of the "to validate" types (quotation, proposal, policy schedule, invoice, endorsement, cancellation) older than `AI_VALIDATION_DOC_RETENTION_DAYS` (30): the record, its text and the stored file. A document still being read is skipped. Audited as `ai.knowledge.purged` with the count. Check results already saved stay, without the document. |
| R3 | **Erasure covers AI free text** | Erasing a user also clears their feedback comments and the notes on approvals they decided. The approval trigger allows exactly that change (note set to null) after a decision. |
| S1 | **Security and permission sweep** | One test file that checks, for every AI table: forced row-level security (global tables named), tenant export coverage, a user of another organization getting 404 on each kind of AI record by id, a non-member getting 404 on a project's runs, approvals and schedules, every AI route carrying a permission, and no free text in the metadata of any `ai.*` audit event after each capability has run. |
| P1 | **Performance** | `scripts/ai_perf.py` seeds a throwaway database with a realistic volume (5,000 runs, 20,000 steps, 2,000 drafts, 1,000 ratings in one organization) and times the non-model AI endpoints (task list, dashboard, analytics, reviews, approvals). Results, plus model timings from the evaluation runs, go to `AI_PERFORMANCE.md` with sizing advice. A missing index found here is added in this phase's migration. |
| E1 | **AI browser test** | `e2e/ai-platform.spec.ts`: switch AI on, the Agents tab and dashboard, Analytics for a manager and not for a tester, a knowledge document uploaded and approved by a second person, a report schedule created, paused and deleted, and one real status report run on the local model (up to 4 minutes). |
| E2 | **Full regression** | Backend, frontend and all browser tests on a throwaway database, results reported as they are. |
| G1 | **Guides and final report** | User, administrator and deployment guides brought together for AI; `AI_FINAL_REPORT.md`: what each phase built, measured quality and speed, known limits and recommendations. |

## Rules

- Ratings belong to the person who gave them. Analytics shows counts, never who rated what.
- Analytics and baselines are read-only. Nothing in this phase changes how an agent behaves.
- Evaluation runs are written only by the scripts, never through the API.
- A purge removes only what nothing else waits on, and every purge is counted in the worker log and the audit log.

## Not in this phase

- Automatic prompt or model changes driven by feedback (people read the figures and decide).
- Charts beyond simple figures and tables.
- Showing a task's place in the AI queue (the queue is shared by every organization).
- A cloud or GPU model option.

## As built

- Migration `d4e6f8a0b2c5`: `ai_feedback`, `ai_eval_runs`, index `ix_ai_executions_tenant_finished`, and `ai_approvals_bound` allowing a decided approval's note to be cleared (erasure).
- Routes in `app/api/ai_quality.py`; the run detail returns `my_feedback`. `days` is an integer checked in the service (7, 30, 90).
- R2 and R3 write to rows that may belong to an archived project, so both set `app.allow_archived_write` for their transaction (ADR-234 records why).
- Erasure also redacts domain-expert questions (`answer_domain_question`), which ADR-229's erasure had missed.
- Fixed during the build: recipients of a scheduled report could not open it, because the notification linked to a run that only its creator and AI managers could open. Current recipients who can see the project now can.
- P1 is an opt-in test (`tests/test_ai_perf.py`, `AI_PERF=1`, its own database via `QTEST_TEST_DB`), not a separate script. It reuses the test setup and stays out of normal runs.
- The security sweep names three login-only routes with their reasons; any other `/ai` route without a permission fails it.
- The e2e runner sets `LOCAL_AI_BASE_URL=http://127.0.0.1:11434` for its stack, so the browser test's report reaches the model on this computer.
- Tests: `tests/test_ai_quality.py` (8), `tests/test_ai_security_sweep.py` (4), `tests/test_ai_perf.py` (opt-in); frontend `src/routes/ai/AIQuality.test.tsx` (7); browser `e2e/ai-platform.spec.ts`.
