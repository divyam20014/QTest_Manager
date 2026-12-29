# AI Intelligence: repository audit and implementation plan

Status: **approved 2026-12-27 (decisions A–F; Ollama in Docker). Phase 0 built (ADR-228, benchmark in `AI_MODEL_BENCHMARK.md`): Gemini replaced by a local model (`qwen3:4b`), the five AI features kept. Phase 1 built (ADR-229, spec `AI_PHASE1_SPEC.md`): agent registry, background executions with steps, model gateway, L0/L1 tools, AI page. Phase 2 built (ADR-230, spec `AI_PHASE2_SPEC.md`, measurement `AI_RETRIEVAL_EVAL.md`): knowledge base with citations, insurance rule engine, Knowledge and Insurance rules tabs; full-text search met the bar, so no pgvector (decision C). Phase 3 built (ADR-231, spec `AI_PHASE3_SPEC.md`, live scores `AI_BRD_EVAL.md`): BRD to draft requirements and test cases in turns, the Motor Insurance Domain Expert, the Reviews tab and the Scenario type field. Phase 4 built (ADR-232, spec `AI_PHASE4_SPEC.md`, live scores `AI_INSURANCE_EVAL.md`): premium plans and engine, Insurance Premium Validation, Policy Document Validation, the Insurance checks tab. Phase 5 built (ADR-233, spec `AI_PHASE5_SPEC.md`, live scores `AI_COPILOT_EVAL.md`): Defect Intelligence, approvals for suggested defect changes, QA Manager Copilot status reports and schedules, AI dashboard. Phase 6 built (ADR-234, spec `AI_PHASE6_SPEC.md`, measurements `AI_PERFORMANCE.md`, final report `AI_FINAL_REPORT.md`): feedback, AI analytics and baselines, retention, erasure of AI free text, the security sweep and the release regression. All six phases are built.**
Date: 2026-12-27. Branch audited: `stage2-wave2` at `96f2bb0` (clean).
Source request: the three AI Intelligence prompts (technical, product, agent build-up).

The prompts say "QTestHub". The product is branded **Q-Vera** (ADR-218). Internal identifiers stay `qtesthub`. All new user-facing text will say Q-Vera.

> **Note on an earlier decision.** On 2026-11-29 the owner skipped roadmap Phase 8 (AI and automation). This request reverses that decision for the scope below. Gemini is replaced by local AI; the existing AI features are kept (section 5).

---

## 1. Existing architecture summary

| Area | What exists (verified) |
|---|---|
| Shape | Modular monolith. FastAPI API (`backend/app/api`, 56 routers), service layer (`backend/app/services`, about 33k lines), SQLAlchemy 2 models, Alembic (118 migrations), separate `worker` container |
| Frontend | React + TypeScript + Vite + Tailwind. Routes in `frontend/src/routes/*`, navigation in `frontend/src/lib/navRegistry.ts` (users can reorder it) |
| Database | PostgreSQL 16 (`postgres:16-alpine` in both compose files). Multi-tenant with row-level security (`set_tenant_context`) |
| Auth | Hashed session tokens in a cookie, 60-minute idle window, Argon2id, MFA/TOTP, CSRF, IP allow-list, service tokens, separate platform-admin auth |
| Authorization | Table-driven roles and permissions (`models/identity.py`). System roles are `admin`, `manager`, `qa_lead` and `tester`, plus custom roles. Checks: `require_permission`, `require_project_permission` and `require_resource_permission` (`core/auth.py`), and project access tiers in `core/project_access.py`. A route-permission guard test is in `tests/route_permissions.txt` |
| Audit | Hash-chained audit events (`core/audit.py`, `record_audit_event`), audit checkpoints, platform audit, field diffs (`core/audit_diff.py`) |
| Background work | DB-backed job queue `background_jobs` (queued/running/succeeded/failed, retries, `run_after`, stale-job reaper, purge). Polling worker `app/worker.py` with periodic sweeps. No Redis or Celery, by design (ADR-053) |
| Storage | `core/storage.py`: local filesystem or S3-compatible backend. Malware scan through ClamAV in production (`core/malware_scan.py`) |
| Documents | Attachments accept `.pdf .doc .docx .xls .xlsx .csv .txt .log` and images. **No text extraction exists.** No PDF/DOCX parsing library is installed |
| Requirements | `requirements` with versions, acceptance criteria, types and priorities, Draft/Approved/Retired status, `requirement_test_case_links` with version baselines, a traceability service, and Excel/CSV import |
| Test cases | `test_cases` (status `draft / ready_for_review / approved / deprecated`) and `test_case_versions`, which already hold `scenario_id`, `scenario_description`, `prerequisite`, `test_data` and steps with expected results. `requirement_ref`, `test_type` (tenant-configurable list), custom fields, repository scope with an approval workflow (ADR-165), and import/export |
| Defects | Rich defect model (repro steps, actual/expected, severity, priority, root cause, links, SLA) plus **existing duplicate detection** (`services/defect_service/duplicates.py`, rapidfuzz) |
| Reporting | Dashboards, project dashboards, report builder, scheduled reports, PDF/XLSX output, delivery reports, My Work |
| Existing AI | Provider abstraction `core/ai/base.py` and `registry.py` with one provider, `gemini_provider.py`. `services/ai_service.py` provides: generate test cases from a requirement, review a test case, analyze a requirement change, a QA assistant (keyword context), and a defect root-cause suggestion. The tenant settings `ai_enabled` / `ai_provider` / an encrypted API key, usage metering in `ai_usage_logs`, and tests in `tests/test_ai.py` |
| Tests | 181 backend test files (about 2,100 tests), vitest suites, Playwright e2e, and a coverage floor (5.3/5.5) |

### Hardware finding that shapes the AI design

The machine has an **Intel Iris Xe integrated GPU** (shared memory, no CUDA), an i5-1145G7 (4 cores) and 15.7 GB RAM. No local model runtime is installed: neither Ollama nor llama.cpp is present.

Local inference will therefore run on the CPU. Rough expectation, **to be measured, not assumed**: a 3–4B model quantized to 4 bits produces a few tokens per second. Generating test cases for a whole BRD would take minutes, not seconds. This means:
- every agent run must be a background job with progress, never a request-time call;
- work must be chunked (one requirement or section per model call);
- only one model call may run at a time;
- Gemini is replaced by local inference (section 5), so there is no cloud fallback. If the Phase 0 benchmark fails, adding one is a decision for the owner, not a default.

---

## 2. Reuse map

Legend: **E** = exists as is, **R** = reuse, **M** = modify, **N** = new.

| Needed capability | Decision | Basis |
|---|---|---|
| Model gateway | **M** | Keep `AIProvider`. Add a generic `complete_json(system, user, schema, limits)` method. Add a `LocalProvider` that talks to Ollama. The Gemini provider is removed; the five existing features run on the local model, then move into agents (section 5) |
| Execution engine | **R + N** | Use the existing `background_jobs` and worker for execution. Add `ai_executions` and `ai_execution_steps` for the richer AI statuses, steps, cancellation and partial results. No new queue |
| Agent registry | **N** | `ai_agents`, `ai_agent_versions` (capabilities, schemas, tools, permissions and prompt template stored as versioned rows, not in Python) |
| Tool layer | **N, calling existing services** | Each tool wraps an existing service (`requirement_service`, `test_case_service`, `defect_service.duplicates`, `traceability_service`, `project_dashboard_service`). No SQL from agents |
| Permissions | **R + M** | New permission codes in the existing table: `ai.agent.run`, `ai.agent.manage`, `ai.approval.decide`, `ai.knowledge.manage`, `insurance.rule.manage`, `insurance.rule.approve`. Project scope through `access_for_project`. Route guard file updated |
| Approvals | **R first, N only where needed** | Publishing test cases already goes through `draft → ready_for_review → approved` (and the repository approval workflow). AI output enters as `draft`, so no second approval system is needed for publishing. A small `ai_approvals` table covers L2 actions that have no existing workflow (for example, applying a suggested defect priority). It is bound to the action, the target, a parameter hash, the initiator, the approver, an expiry and the result |
| Audit | **R + N** | `record_audit_event` for every run, tool call and decision. Execution steps hold the detail: prompt version, model, sources and rules. Add `execution_id` to `ai_usage_logs` |
| Document upload | **R** | Attachment upload path, storage backend, malware scan and size limits |
| Text extraction | **N** | Add `pypdf` (pure Python) and `python-docx`. Text is extracted page by page so citations can name a page. Scanned PDFs report "unable to extract" (OCR is out of scope at first) |
| Knowledge base | **N** | `ai_knowledge_sources` (with version, effective date, approval status and supersedes), `ai_knowledge_chunks`, `ai_citations` |
| Search | **N, built-in first** | Postgres full-text search (`tsvector` with a GIN index) works on the current image. Semantic search with pgvector needs a different Postgres image and CPU embeddings. It is deferred until keyword retrieval quality has been measured (decision C) |
| Rule engine | **N** | `insurance_rules` plus `insurance_rule_versions` (conditions as a JSON expression tree, outcome, product/insurer applicability, source, effective dates, approval status). A pure-Python evaluator with no `eval`. Premium formulas use `Decimal` and versioned rate tables |
| Requirements register | **R** | Extracted requirements become **draft requirements** in the existing module, linked to the source document. There is no parallel register |
| Test case output | **R + small M** | Map: Requirement ID → requirement link plus `requirement_ref`; Scenario ID / Description → existing version fields; Test Case ID → existing `display_id`; steps and expected result → existing steps. **Positive / Negative / Edge has no field today.** Proposal: a seeded tenant custom field "Scenario type" via the existing custom-field mechanism, with no schema change to `test_cases` |
| Defect duplicates | **R** | Reuse `duplicates.py`. The agent adds an explanation and completeness checks on top |
| Existing AI features | **M** | Kept. They switch to the local model in Phase 0, then become agent capabilities: generate, review and change impact go to the Test Architect (Phase 3); the assistant and root cause go to the Copilot and Defect Intelligence (Phase 5) |
| QA reporting | **R** | Copilot reads existing dashboard and report services. The model only summarizes numbers the services computed |
| Notifications | **R** | Existing notification service for "run finished" and "approval needed" |

Nothing in this plan duplicates test case management, requirements, defects, reports or the job queue.

---

## 3. Gaps and risks

| # | Gap or risk | Impact | Mitigation |
|---|---|---|---|
| G1 | No discrete GPU; CPU inference is slow | BRD runs take minutes | Background jobs, chunking, progress, concurrency of 1, deterministic code wherever possible, measured benchmarks before any target |
| G2 | No document text extraction | Blocks Agents 1 and 5 | `pypdf` plus `python-docx`, page-level extraction, explicit "unable to extract" |
| G3 | No vector search on the current Postgres image | Semantic search unavailable | Full-text search first, measured; pgvector only with approval (image change) |
| G4 | No Positive/Negative/Edge field | Preferred format incomplete | Seeded custom field (decision D) |
| G5 | No approved insurance rules or rate tables exist | Agents 3 and 4 have nothing to evaluate | Rules entered by authorized users. Until then, results say "no approved rule / rate: incomplete". The CPA/driving-licence example becomes a **test fixture**, not seeded production data |
| G6 | Prompt injection via uploaded documents | Agent misuse | Documents are passed as delimited data. Tools are authorized in the backend, never by the model. The agent cannot call write tools beyond L1 drafts. Dedicated tests |
| G7 | Model output quality on small local models is unknown | Poor test cases | Evaluation datasets and baselines (Phase 6) before calling anything production-ready. Schema validation and repair-retry |
| G8 | The `background_jobs` status set has no "cancelled" | Cancellation | Cancellation lives on `ai_executions`. The worker checks it between steps. `background_jobs` is unchanged |
| G9 | Large execution logs and extracted text | DB growth | Retention setting plus purge in the existing worker sweep |
| G10 | Route guard and tester-visibility tests must list new routes | CI | Update `tests/route_permissions.txt` and the visibility lists in each phase |
| G11 | Policy documents hold personal data (names, addresses, engine and chassis numbers) | Privacy | Local inference only, so documents never leave the server. No raw personal data in audit metadata (same rule as 5.4) |

---

## 4. Target architecture

```
frontend  AI Intelligence section (one nav group)
   │
api/ai_*.py  ── auth, permission, project-scope checks on every call
   │
services/ai/
   orchestrator.py        picks workflow, creates execution + steps, enqueues job
   registry.py            loads enabled agent version (prompt, schemas, tools)
   runner.py              runs steps in the worker; cancel/timeout/retry; partial results
   tools/                 typed wrappers over existing services (read, draft-create)
   knowledge/             extract → chunk → index (FTS) → retrieve with ACL → cite
   rules/                 deterministic evaluator + Decimal premium engine
   approvals.py           L2 approvals bound to action+target+param hash, expiry
   output.py              common envelope + per-agent schemas, validation
   agents/                test_architect, domain_expert, premium, policy_doc, defect, copilot
core/ai/                  provider gateway (Ollama LocalProvider), schema-constrained JSON, limits
worker.py                 already runs jobs → new job_type "ai_execution"
```

**Statuses on `ai_executions`:** created, queued, running, waiting_for_input, waiting_for_approval, completed, completed_with_warnings, partially_completed, failed, cancelled, expired.

**Autonomy levels, enforced in `tools/` and `approvals.py`:**
- L0: read and analyze.
- L1: create drafts (draft requirement, draft test case, draft defect, report).
- L2: anything that changes an existing record needs an `ai_approvals` row in state approved, unexpired, with a matching parameter hash.
- L3: release sign-off, permissions, deletes, rule approval. No tool exists for these, so an agent cannot call one.

**Output envelope:** the common wrapper from the prompt (summary, findings, recommendations, assumptions, missing_information, unverified_items, evidence, citations, suggested_actions, approval_required, limitations). Every finding carries `basis` ∈ {source, rule, ai_recommendation, assumption, unable_to_verify}.

---

## 4b. Proposed database changes (all additive, reversible migrations, except dropping the Gemini API-key column, section 5)

New tables. All are tenant-scoped with row-level security, except where noted.

The consolidated table list is in section 6, principle 5. Field detail:

- `ai_agents`, `ai_agent_versions` (capabilities, input/output schema, tool list, required permissions, autonomy ceiling, prompt template, model settings, enabled flag, content hash). Per-project enablement is a JSON setting on the agent.
- `ai_executions` (agent version, project, initiator, workflow, status, input hash for duplicate-run prevention, cancel flag, timings, result envelope, parent execution for workflows), `ai_execution_steps` (step, model, prompt version, tokens, duration, sources, rules, tool calls, citations, error).
- `ai_approvals` (Phase 5) (action, target type and id, parameter hash, initiator, approver, status, expires_at, decided_at, execution result). Decisions are also written to the audit log.
- `ai_feedback` (accept / reject / edit / incorrect / unsupported assumption, with correction text).
- `ai_knowledge_sources` (attachment reference, doc type, version, effective date, approval status, supersedes_id, project or tenant scope), `ai_knowledge_chunks` (page, section, text, `tsvector`). Citations are stored on steps and results.
- `insurance_rules`, `insurance_rule_versions`, `insurance_rate_tables` (versioned rates, rounding rule, effective dates).
- `ai_eval_runs`; golden datasets are fixture files in the repo.

Reused without change: tenants, users, roles, permissions, projects, requirements (+versions, links), test_cases (+versions), defects, attachments, background_jobs, audit events, notifications.

Small modifications: `ai_usage_logs` gets `execution_id` (nullable). New permission rows. A seeded custom field "Scenario type" (decision D). `tenants.ai_api_key_encrypted` is dropped and `tenants.ai_provider` becomes `local` (section 5, decision A).

---

## 5. Replacing Gemini with local AI (owner request, 2026-12-27)

The owner clarified: **remove Gemini, not AI.** The Gemini provider goes. The AI features users already have stay, without a gap. First they switch to the local model, then they move onto the agents.

### What happens to each existing AI feature

| Existing feature (today on Gemini) | Phase 0 | Final home |
|---|---|---|
| Generate test cases from a requirement (requirement page) | Same button, runs on the local model | **AI Test Architect** capability (Phase 3): runs as a background task, creates `draft` test cases with requirement links and Scenario type |
| AI review of a test case (test case page) | Same dialog, local model | **AI Test Architect** capability (Phase 3) |
| Requirement change impact (requirement page) | Same, local model | **AI Test Architect** capability (Phase 3), working alongside the existing "link needs review" flags |
| AI assistant panel (user menu and mobile nav) | Same panel, local model | **QA Manager Copilot** (Phase 5): figures come from report services, the model writes the prose, with source references |
| Defect root-cause suggestion (defect form/detail) | Same, local model | **AI Defect Intelligence** (Phase 5): labelled "possible cause, unconfirmed", with evidence |

The buttons, routes and screens stay. Behind them, the implementation moves from `ai_service.py` into agents. The endpoints keep their paths and create agent executions. When they are slow they return a task the screen can follow, instead of blocking the request.

### Removed

| Layer | Items |
|---|---|
| Backend | `core/ai/gemini_provider.py`, the Gemini registry entry, and the `gemini_*` settings in `core/config.py` |
| Settings | The tenant API key: `settings_service.py`, `schemas/settings.py`, and the key field in `routes/admin/settings/AISettings.tsx` |
| Database (one migration) | Drop `tenants.ai_api_key_encrypted` (decision A). `tenants.ai_provider` stays, its value becomes `local`, and it is limited to known providers |
| Tests | `test_gemini_provider.py` is replaced by LocalProvider tests. `test_ai.py` is changed to use a fake local provider, and the key-related cases in `test_settings.py` and `Settings.test.tsx` are adjusted |
| Docs | A new ADR supersedes the Gemini parts of ADR-045 and ADR-060. Update the API spec, schema, admin guide, user guide, docs mirror and portal. Marketing text keeps the AI claims but says they run on the organization's own server. Agent claims are added only once those agents are built |

### Kept

- `AI_CREDENTIAL_ENCRYPTION_KEY` and `core/crypto.py`. The same key encrypts **platform-admin MFA secrets**, so it stays.
- The `AIProvider` abstraction (`core/ai/`), now with `LocalProvider` (Ollama).
- `tenants.ai_enabled` (tenant master switch), `ai_usage_logs`, `plans.ai_monthly_request_limit` and `enforce_ai_quota`, all reused by the agents.
- The AI Settings screen in admin Settings. It shows the enable switch, model status (reachable, model name) and usage. In Phase 1 it gains per-agent enablement.

### Risk created by the switch

Today's features are synchronous with a 30-second timeout. On this CPU a local model may need longer for five test cases. Phase 0 measures this. If a feature is too slow for a request, Phase 0 caps its output (for example, fewer cases per call) and raises the timeout within safe limits. Phase 1 then moves all five features onto background executions.

---

## 6. Optimal build plan

### Principles that make it faster and safer than building the prompts in order

1. **Risk first.** The biggest unknown is whether a small model on this CPU produces usable requirements and test cases at an acceptable speed. That is measured in Phase 0, before a single table is built. If it fails, the plan changes (bigger model, longer runs, or an opt-in cloud provider) at the cheapest possible moment.
2. **Use the model only where judgement is needed.** Rule evaluation, premium arithmetic, field comparison, duplicate detection and every Copilot number are deterministic code. The model reads documents, writes scenarios and test cases, and explains results. On a CPU this is the difference between seconds and minutes, and it removes whole classes of wrong answers.
3. **Constrained output instead of repair.** Ollama can force the model's output to match a JSON schema (grammar-constrained). Malformed output becomes rare; validation plus one retry handles the rest.
4. **Vertical slice to the first milestone.** Build each framework piece only as deep as the BRD → drafts workflow needs, then widen. L2 approvals are not needed until an agent proposes a change to an existing record (Phase 5), so they are built then, not up front.
5. **Fewer tables, same guarantees.** The prompts list 19 entities. About 11 cover them, without losing auditability:

   | Prompt entities | Built as |
   |---|---|
   | agents, versions, capabilities, permissions, configurations | `ai_agents` + `ai_agent_versions` (capabilities, permissions, tools, model settings and prompt as versioned fields) |
   | tasks, executions, execution steps, tool executions | `ai_executions` (a workflow is a parent execution with child executions) + `ai_execution_steps` (model call, tool call, rule run, retrieval) |
   | tool registry | Code registry (typed functions with permission and scope declarations), listed by API. A DB table adds nothing |
   | approvals, approval decisions | `ai_approvals` (Phase 5). Decisions are also written to the audit log |
   | audit events | Existing hash-chained audit log |
   | knowledge sources, chunks, citations | `ai_knowledge_sources`, `ai_knowledge_chunks`; citations stored on steps and results (JSON), plus an index to find results that cite a superseded document |
   | business rules, rule versions | `insurance_rules`, `insurance_rule_versions`, `insurance_rate_tables` |
   | evaluations | `ai_eval_runs`, with golden datasets kept as fixture files in the repo |
   | (new) feedback | `ai_feedback` |

6. **Prompts as files, versions in the database.** Prompt and agent definitions live as YAML in the repo (reviewed like code) and are seeded into `ai_agent_versions` with a content hash. Every result records the exact version. Admins can enable, disable or roll back a version; they do not edit prompts in a text box.
7. **Five screens, not eleven.** One nav entry, "AI", with tabs: **Agents** (catalogue with search and filters, which is the marketplace, plus agent detail and run); **Tasks** (my tasks, workflows and history, with filters); **Reviews** (AI drafts awaiting review and, from Phase 5, approvals); **Knowledge** (documents); **Insurance rules** (rules and rate tables). The dashboard is the top of the Agents tab. Configuration goes into the existing admin Settings, where the AI tab is reused. Analytics is a tab added in Phase 6.
8. **Specs written per phase.** Instead of a PRD, a BRD and an FRS up front (largely overlapping and soon stale), each phase starts with a short spec covering user stories, acceptance criteria, permission and approval rows, and UAT scenarios for that phase only. These accumulate into one product spec.
9. **Evaluation alongside each agent.** Every agent ships with a small golden dataset and a scored test in the same phase. Phase 6 adds the analytics view and baselines; it is not where evaluation starts.

### Phases

Every phase ends with targeted tests, docs (ADR, schema, API spec, guides, diagrams, docs mirror and portal) and a stop for your review. Full suites and e2e run once at the end. No commits unless you ask. Session counts are rough guesses.

| Phase | Scope | Exit check | Rough size |
|---|---|---|---|
| **0. Local AI switch and model spike** | (a) Replace Gemini with `LocalProvider` (Ollama), so the five existing AI features keep working on the local model; drop the API-key column (section 5). (b) Install Ollama. Benchmark two or three small instruct models (for example 3B and 4B classes, Q4) on three fixed tasks from a sample motor-insurance BRD: requirement extraction, test case generation, and a domain question. Record tokens/s, RAM, JSON validity, time per BRD section and a quality score. Write a benchmark report | The five existing AI features work on the local model; the existing suites still pass. Benchmark report with a recommended model. **Go/no-go gate** | 1–2 sessions |
| **1. Foundation** | Gateway (`complete_json`, schema-constrained output, timeouts, token limits, one call at a time, model and prompt version recorded); agent registry seeded from YAML; executions and steps run by the existing worker (progress, cancel, timeout, retry, partial results, duplicate-run guard by input hash); tool registry with L0/L1 tools wrapping existing services; the five existing AI endpoints move onto background executions (same screens, progress shown); permissions and project isolation; audit; Agents tab and Tasks tab | Tests: registry, versioning, lifecycle, cancel, retry, timeout, malformed output, model unavailable, permissions, project isolation, duplicate-run, audit events | 2 sessions |
| **2. Documents, knowledge, rules** | PDF/DOCX/TXT extraction by page, with "unable to extract" for scanned pages; chunking; Postgres full-text retrieval filtered by tenant, project and approval status; citations; document versions and supersede; rule engine (JSON condition trees, versions, approval, effective dates, applicability) and rules admin; Knowledge and Insurance rules tabs | Source filtering, citations, superseded documents, prompt injection inside documents, rule evaluation, rule versioning, effective dates. Retrieval quality measured on fixtures (this decides on pgvector) | 2 sessions |
| **3. First milestone: BRD → drafts** | AI Test Architect (which absorbs the existing generate, review and change-impact features) and Motor Insurance Domain Expert, plus the BRD workflow: extract requirements (as draft requirements) → domain check against approved rules (missing rule = reported, never invented) → scenarios and test cases (as `draft` test cases with Scenario type) → duplicates (existing rapidfuzz) → traceability (existing service) → Reviews tab → publish through the existing review workflow | End-to-end test on fixture BRDs (simple, large, conflicting, missing IDs, rule tables, injection). Golden-set scores recorded. Nothing published without the existing approval | 2–3 sessions |
| **4. Insurance validation** | Premium engine (`Decimal`, versioned rate tables, rounding rules, "incomplete" when an input is missing) and Premium Validation agent (component check, NCB, insurer comparison, quote → proposal → policy → ledger); Policy Document Validation (label and pattern extraction first, model only as fallback, field-level results with page refs and the seven result types) | Calculation fixtures to the paisa; extraction-failure cases; false-mismatch checks | 2 sessions |
| **5. Defects, Copilot, approvals** | Defect Intelligence (absorbs the existing root-cause suggestion; completeness, duplicates via the existing service, severity/priority suggestion, links, regression set, possible causes labelled unconfirmed); L2 approvals (bound to action, target, parameter hash and expiry) for applying suggestions to existing defects; QA Manager Copilot (absorbs the existing assistant panel; numbers from existing report services, model writes prose only, daily/weekly reports via the existing scheduler); AI dashboard figures | Approval expiry and parameter-change tests; duplicate precision/recall; Copilot numbers equal service numbers | 2 sessions |
| **6. Hardening and release** | Analytics tab and baselines, feedback loop, retention purge, performance measurements, security and permission sweep, full backend/frontend/e2e regression on a throwaway database, admin, user and deployment guides, final report | Results reported as they are | 1–2 sessions |

---

## 7. Decisions needed

A. **Gemini API-key column.** Recommended: drop `tenants.ai_api_key_encrypted` in Phase 0; keep `tenants.ai_provider` (set to `local`). Stored Gemini keys are deleted, and that cannot be undone. Alternative: blank the column now and drop it later.
B. **Where Ollama runs.** Recommended: support both. The app reads `LOCAL_AI_BASE_URL`; Docker Compose gets an optional `ai` profile with an Ollama service for servers. On this laptop, Phase 0 benchmarks native Windows Ollama against the Docker one (Docker runs inside a memory-limited WSL VM, and native may be able to use the Iris Xe GPU through Vulkan) and keeps the faster one.
C. **Search.** Start with Postgres full-text search; decide on pgvector after the Phase 2 measurement.
D. **Positive / Negative / Edge.** Store it as a seeded tenant custom field, "Scenario type".
E. **New libraries.** `pypdf` and `python-docx`.
F. **Specs.** Write a short spec per phase instead of the full PRD, BRD and FRS set up front.
