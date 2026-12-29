# Sequence Diagrams

**Purpose**: show the real request/response/DB-interaction order for the major workflows, including authentication checks, error branches, and background-process interleaving.
**Scope**: 10 workflows selected to cover every major module (auth, test authoring, execution, defects, CI/CD, AI, AI knowledge base, bulk data, reporting) and all three distinct auth planes.

## 1. Login + MFA

**Diagram source**: [`diagrams/seq-login-mfa.mmd`](diagrams/seq-login-mfa.mmd)
**Source**: `backend/app/api/auth.py` (`login`, `verify_mfa`), `backend/app/services/auth_service.py`, `backend/app/core/auth.py`, `frontend/src/routes/Login.tsx`

```mermaid
sequenceDiagram
    actor U as User (Browser)
    participant FE as React SPA (Login.tsx)
    participant API as FastAPI (auth.py)
    participant SVC as auth_service
    participant DB as PostgreSQL

    U->>FE: Enter email, password (no organisation id, ADR-216)
    FE->>API: POST /api/v1/auth/login {email, password, tenant_id?}
    API->>API: Postgres-backed rate limit (10/min per client IP, shared by all workers)
    alt tenant_id sent (remembered organisation)
        API->>SVC: start_login(tenant_id, email, password)
    else no tenant_id
        API->>DB: identify role: candidate tenants for email (max 5)
        API->>SVC: discover_login_tenants (verify password per candidate, dummy hash if none)
        alt no organisation accepts the credentials
            SVC->>DB: register failed attempt on every candidate
            API-->>FE: 401 generic error (no enumeration)
        else several accept
            API-->>FE: choose_tenant list, FE re-posts with the chosen tenant_id
        else exactly one
            API->>SVC: start_login(tenant_id, email, password)
        end
    end
    SVC->>DB: SELECT tenants.status, users WHERE tenant_id, email
    alt tenant not approved
        SVC-->>API: 403 Forbidden (tenant suspended/pending)
        API-->>FE: error envelope
    else account locked (locked_until in the future, ADR-212)
        SVC-->>API: 401 Unauthorized (same generic error)
    else invalid credentials
        SVC->>DB: failed_login_count + 1 (lock 15 min at 5)
        SVC-->>API: 401 Unauthorized (generic, no enumeration - ADR-017)
    else email not confirmed (self-service signup, correct password)
        SVC-->>API: 403 email_not_verified (FE offers "send the link again")
    else valid credentials
        SVC->>DB: INSERT sessions (mfa_verified=false, must_change_password copied from user)
        SVC->>DB: INSERT mfa_challenges (code_hash, expires_at)
        Note over SVC: MFA_DELIVERY_MODE=simulated:<br/>code returned in response.<br/>=real: emailed via SMTP (app/core/mfa.py)
        SVC-->>API: session_row, debug_code (simulated only)
        API-->>FE: Set-Cookie qth_session, body {mfa_required:true, debug_code?}
    end
    FE->>U: Show MFA code entry screen
    U->>FE: Enter 6-digit code
    FE->>API: POST /api/v1/auth/mfa/verify {code}
    API->>SVC: verify_mfa(session_id, code)
    SVC->>DB: SELECT mfa_challenges ... FOR UPDATE
    alt code incorrect / expired / attempt_count exceeded
        SVC->>DB: increment attempt_count
        SVC-->>API: 401 Unauthorized
    else code correct
        SVC->>DB: UPDATE sessions SET mfa_verified=true
        SVC->>DB: UPDATE mfa_challenges SET verified_at=now()
        SVC-->>API: session_row
        API-->>FE: Set-Cookie qth_session (refreshed), body {verified:true}
    end
    FE->>API: GET /api/v1/auth/me
    API->>API: get_current_context (parse cookie, resolve SessionContext)
    API-->>FE: user, tenant_id, role, permissions[], must_change_password
    Note over FE,API: must_change_password=true (after an admin reset): every route except<br/>change-password, me and logout returns 403 password_change_required
    FE->>U: Redirect to Dashboard
```

**Notes**: the `SELECT ... FOR UPDATE` row lock on the MFA challenge (GAP-17) closes a race where concurrent verify attempts could each read the same pre-increment `attempt_count`. Rate limiting is keyed by client IP (not `(tenant_id, email)`), a deliberate simplification documented in `docs/KNOWN_GAPS.md` GAP-16.

## 3. Test Case Creation, Versioning & Approval

**Diagram source**: [`diagrams/seq-testcase-approval.mmd`](diagrams/seq-testcase-approval.mmd)
**Source**: `backend/app/api/test_cases.py`, `backend/app/services/test_case_service.py`

```mermaid
sequenceDiagram
    actor Author as Test Case Author
    actor Reviewer as Reviewer (reviewer_id or testcase.approve holder)
    participant API as FastAPI (test_cases.py)
    participant SVC as test_case_service
    participant DB as PostgreSQL

    Author->>API: POST /projects/{id}/test-cases {title, priority, steps[]}
    API->>SVC: create_test_case(...)
    SVC->>DB: INSERT test_cases (status='draft')
    SVC->>DB: INSERT test_case_versions (version_number=1)
    SVC->>DB: INSERT test_case_version_steps
    SVC->>DB: UPDATE test_cases SET current_version_id
    SVC->>DB: INSERT audit_logs (action=test_case.created)
    SVC-->>API: TestCaseOut
    API-->>Author: 201 Created

    Author->>API: PATCH /test-cases/{id} {status: 'ready_for_review', reviewer_id?}
    API->>SVC: update_test_case(...) -> forks new version if content changed
    SVC->>DB: INSERT test_case_versions (version_number+1) [if edited]
    SVC->>DB: UPDATE test_cases SET status='ready_for_review'
    SVC->>DB: INSERT notifications (type=review_requested, recipient=reviewer)
    SVC-->>API: TestCaseOut

    Reviewer->>API: POST /test-cases/{id}/approve
    API->>API: require_permission(testcase.approve) OR ctx.user_id == reviewer_id
    API->>SVC: approve_test_case(...)
    SVC->>DB: UPDATE test_case_versions SET approved_by, approved_at
    SVC->>DB: UPDATE test_cases SET status='approved'
    SVC->>DB: INSERT notifications (type=review_decided)
    SVC->>DB: INSERT audit_logs (action=test_case.approved)
    SVC-->>API: TestCaseOut
    API-->>Reviewer: 200 OK

    alt Reviewer requests changes instead
        Reviewer->>API: POST /test-cases/{id}/request-changes {comment}
        API->>SVC: request_changes(...)
        SVC->>DB: UPDATE test_cases SET status='draft'
        SVC->>DB: INSERT notifications (type=review_decided)
        SVC-->>API: TestCaseOut
    end

    Note over SVC,DB: Immutable snapshot model (ADR-001/003):<br/>TestCaseVersion rows are never updated once created.<br/>Every content edit after 'approved' forks a new version.
```

## 4. Test Run Creation & Step-by-Step Execution

**Diagram source**: [`diagrams/seq-test-execution.mmd`](diagrams/seq-test-execution.mmd)
**Source**: `backend/app/api/execution.py`, `backend/app/services/execution_service.py`, `frontend/src/routes/execution/ExecutionConsole.tsx`

```mermaid
sequenceDiagram
    actor Mgr as Manager
    actor Tester as Assigned Tester
    participant API as FastAPI (execution.py)
    participant SVC as execution_service
    participant DB as PostgreSQL

    Mgr->>API: POST /projects/{id}/test-runs {name, run_type, test_case_ids[]}
    API->>SVC: create_test_run(...)
    SVC->>DB: SELECT test_cases WHERE status='approved' (only approved cases runnable)
    SVC->>DB: INSERT test_runs
    loop for each approved test case (x each data row, if parameterized)
        SVC->>DB: INSERT test_run_cases (pinned to current_version_id)
    end
    SVC->>DB: INSERT audit_logs (action=test_run.created)
    SVC-->>API: TestRunOut
    API-->>Mgr: 201 Created

    Mgr->>API: PATCH /test-run-cases/{id}/assign {assigned_to}
    API->>SVC: assign_run_case(...)
    SVC->>DB: UPDATE test_run_cases SET assigned_to
    SVC->>DB: INSERT notifications (type=run_case_assigned)
    SVC-->>API: 200 OK

    Tester->>API: GET /test-run-cases/{id}/context
    API-->>Tester: run name, project, case title, priority, version, assignee

    Tester->>API: POST /execution-steps/{id}/open
    API->>SVC: open_step(...)
    Note over SVC: Strict access control: only test_run_cases.assigned_to<br/>== ctx.user_id may act on this step (confirmed design decision)
    SVC->>DB: UPDATE execution_steps SET opened_at=now()
    SVC-->>API: ExecutionStepOut
    API-->>Tester: step opened, live elapsed timer starts (frontend)

    Tester->>API: POST /execution-steps/{id}/verdict {verdict: 'fail'}
    API->>SVC: record_verdict(...)
    SVC->>DB: SELECT test_run_cases ... FOR UPDATE (row lock, GAP-49 fix)
    SVC->>DB: UPDATE execution_steps SET verdict, closed_at, duration_ms
    SVC->>SVC: _recompute_run_case_status() (re-read all step verdicts)
    SVC->>DB: UPDATE test_run_cases SET status
    SVC->>DB: INSERT audit_logs (action=execution_step.verdict_recorded)
    SVC-->>API: ExecutionStepOut
    API-->>Tester: verdict recorded

    alt verdict == 'fail'
        Tester->>API: POST /defects (DefectQuickCreateDialog, prefilled context)
        Note over Tester,API: Expected Result defaults from the<br/>originating step's own `expected` text
        API-->>Tester: Defect created, linked via test_case_version_step_id
    end

    opt Run case fully verdicted
        SVC->>DB: INSERT notifications (type=test_run_completed) [if last case]
    end
```

**Notes**: access control here is **Strict** per an explicit product decision made during this engagement (`execution access = "Strict: assigned-to-them only"`) — a tester who is not `test_run_cases.assigned_to` cannot act on that case's steps at all, not even to view-only.

## 5. Defect Creation and Status Lifecycle

**Diagram source**: [`diagrams/seq-defect-lifecycle.mmd`](diagrams/seq-defect-lifecycle.mmd)
**Source**: `backend/app/api/defects.py`, `backend/app/services/defect_service.py`

```mermaid
sequenceDiagram
    actor Rep as Reporter
    actor Tri as Triager (Manager/Admin)
    participant API as FastAPI (defects.py)
    participant SVC as defect_service
    participant DB as PostgreSQL
    participant Worker as Background Worker

    Rep->>API: POST /defects {title, severity, priority, steps_to_reproduce, ...}
    API->>API: require_permission(defect.create)
    API->>SVC: create_defect(...)
    SVC->>DB: INSERT defects (status='New')
    SVC->>DB: INSERT audit_logs (action=defect.created)
    SVC-->>API: DefectOut
    API-->>Rep: 201 Created

    Tri->>API: PATCH /defects/{id}/status {status: 'Open'}
    API->>SVC: update_status(...)
    Note over SVC: Forward-only sequence (ADR-026):<br/>New -> Open -> Fixed -> Verified -> Closed
    SVC->>DB: UPDATE defects SET status='Open'
    SVC->>DB: INSERT audit_logs

    Tri->>API: PATCH /defects/{id} {assigned_to, root_cause, environment_id}
    API->>SVC: update_defect(...)
    SVC->>DB: UPDATE defects

    Tri->>API: PATCH /defects/{id}/status {status: 'Closed', verification_confirmed: true}
    API->>API: 422 if verification_confirmed != true
    API->>SVC: update_status(..., status='Closed')
    SVC->>DB: UPDATE defects SET status='Closed', closed_at=now()
    SVC->>DB: INSERT notifications (type=defect_closed)
    SVC->>DB: INSERT audit_logs

    alt Defect reopened later
        Tri->>API: POST /defects/{id}/reopen
        API->>SVC: reopen_defect(...)
        SVC->>DB: UPDATE defects SET status='Open', reopened_count+=1, last_reopened_at=now()
    end

    loop Every 5 minutes (worker poll)
        Worker->>SVC: sweep_sla_breaches(db)
        SVC->>DB: SELECT defects WHERE aging exceeds budget AND sla_breach_notified_at IS NULL
        alt breach found
            SVC->>DB: INSERT notifications (type=defect_sla_breach)
            SVC->>DB: UPDATE defects SET sla_breach_notified_at=now()
        end
    end
```

## 6. CI/CD Webhook Result Ingestion (M2M Auth Plane)

**Diagram source**: [`diagrams/seq-ci-webhook.mmd`](diagrams/seq-ci-webhook.mmd)
**Source**: `backend/app/api/ci.py`, `backend/app/core/service_token_auth.py`, `backend/app/services/service_token_service.py`

```mermaid
sequenceDiagram
    actor Admin as Tenant Admin
    participant API as FastAPI (service_tokens.py)
    participant SVC as service_token_service
    participant DB as PostgreSQL
    participant CI as CI/CD Pipeline
    participant CIAPI as FastAPI (ci.py)
    participant ExecSVC as execution_service

    Admin->>API: POST /service-tokens {name, scope: 'ci_results'}
    API->>SVC: create_token(...)
    SVC->>SVC: generate random secret
    SVC->>DB: INSERT service_tokens (token_hash = argon2(secret))
    SVC-->>API: plaintext secret (shown once)
    API-->>Admin: token name + secret

    Note over CI: CI pipeline stores secret, posts results<br/>at end of automated test run

    CI->>CIAPI: POST /ci/{tenant_id}/webhooks/test-results<br/>Authorization: Bearer <secret><br/>{results: [{test_run_case_id, status}, ...]}
    CIAPI->>CIAPI: slowapi rate limit (30/min)
    CIAPI->>SVC: authenticate(tenant_id, bearer_secret, scope='ci_results')
    SVC->>DB: SELECT service_tokens WHERE tenant_id, revoked_at IS NULL
    SVC->>SVC: argon2 verify hash
    alt token invalid / revoked / wrong scope
        SVC-->>CIAPI: 401 Unauthorized
    else token valid
        SVC->>DB: UPDATE service_tokens SET last_used_at=now()
        SVC-->>CIAPI: ServiceToken
        loop for each result row
            CIAPI->>ExecSVC: record_ci_result(tenant_id, test_run_case_id, status, token.id)
            ExecSVC->>DB: set_tenant_context(db, tenant_id) [re-asserted per row]
            ExecSVC->>DB: UPDATE test_run_cases / execution_steps
            ExecSVC->>DB: INSERT audit_logs (service_token_id=token.id)
            alt row fails (unknown id, finished run)
                ExecSVC-->>CIAPI: AppError (per-row, does not abort batch)
            end
        end
        CIAPI-->>CI: 200 {accepted_count, rejected_count, outcomes[]}
    end
```

**Notes**: `set_tenant_context` is re-asserted per row because the Postgres session-scoped GUC resets on every commit/rollback — a recurring bug class across this codebase, documented and fixed everywhere it was found.

## 7. AI QA Assistant Query / AI Defect Assistant Root-Cause Suggestion

**Diagram source**: [`diagrams/seq-ai-assistant.mmd`](diagrams/seq-ai-assistant.mmd)
**Source**: `backend/app/api/ai.py`, `backend/app/services/ai_service.py`, `backend/app/services/ai/` (`executions.py`, `runtime.py`, `tools.py`, `agents/`), `backend/app/worker.py`, `backend/app/core/ai/local_provider.py`, `backend/app/core/ai/prompts.py`

```mermaid
sequenceDiagram
    actor U as Tenant User
    participant FE as React SPA
    participant API as FastAPI (ai.py)
    participant DB as PostgreSQL
    participant W as worker (AI lane thread)
    participant RC as RunContext (runtime.py)
    participant Provider as local_provider.py (LocalProvider)
    participant Ollama as Ollama model server (ollama container, local)

    U->>FE: Ask QA Assistant a question
    FE->>API: POST /ai/assistant/query {question}
    API->>API: slowapi rate limit (20/min)
    API->>DB: check AI enabled, agent enabled (ai_tenant_agent_settings),\nai.agent.run + capability permissions, plan AI quota
    alt cannot succeed (AI off, agent off, no permission, quota used up)
        API-->>FE: error envelope (nothing queued)
    else same request already queued or running
        API-->>FE: 200 {execution, reused: true}
    else accepted
        API->>DB: INSERT ai_executions (status=queued, agent_version_id, input_hash)\n+ background_jobs (job_type=ai_execution)
        API->>DB: INSERT audit_logs (ai.execution.created)
        API-->>FE: 202 Accepted {execution}
    end

    loop poll with back-off (up to 5 s) until finished
        FE->>API: GET /ai/executions/{id}
        API->>DB: SELECT ai_executions (own run, or ai.agent.manage)
        API-->>FE: {status, progress, result?}
    end

    W->>DB: claim_one(only_types=[ai_execution])
    W->>DB: re-read role + project permissions, AI on, agent enabled
    W->>DB: load agent version (ai_agent_versions, pinned or latest)
    W->>DB: UPDATE ai_executions status=running
    W->>RC: run capability handler
    RC->>DB: use_tool (L0 read, e.g. search_tenant_data)\nINSERT ai_execution_steps (kind=tool)
    RC->>Provider: call_model -> complete_json(task, prompt, schema)
    Provider->>Ollama: POST /api/chat {model=LOCAL_AI_MODEL, stream=false,\nformat=JSON Schema from prompts.py}
    alt timeout / unreachable / malformed output
        Ollama-->>Provider: timeout or unparseable content
        Provider-->>RC: AIProviderError
        RC->>DB: INSERT ai_execution_steps (failed) + ai_usage_logs (success=false)
        RC->>Provider: one retry (never on a missing model)
    else success
        Ollama-->>Provider: schema-constrained JSON + token counts
        Provider-->>RC: validated Pydantic contract
        RC->>DB: INSERT ai_execution_steps (kind=model, tokens, duration)\n+ ai_usage_logs (execution_id, success=true)
    end
    RC-->>W: result (or partial result / error)
    W->>DB: UPDATE ai_executions (status completed / failed / ..., result)\nINSERT audit_logs (ai.assistant_queried, ai.execution.finished)

    FE->>U: Render conversational answer (same shape as before)

    Note over W,Ollama: Test-case generation, test-case review, requirement change<br/>impact and defect root-cause suggestion follow the identical<br/>202 -> queue -> AI lane -> tools/model -> steps -> poll pattern.<br/>Cancel (POST /ai/executions/{id}/cancel) takes effect at the next step.
```

**Notes**: since ADR-229 the model is never called inside the web request. The API only validates and queues; the worker's AI lane runs one execution at a time and re-reads the user's permissions at start, so nothing is trusted from queue time. `RunContext.use_tool` refuses any tool the capability does not declare (L0 reads and L1 drafts only), and `RunContext.call_model` is the only path to the model. `GET /api/v1/ai/status` is the one route where the API still talks to Ollama directly.

## 8. CSV Bulk Import (Flexible Field-Mapping Flow)

**Diagram source**: [`diagrams/seq-csv-bulk-import.mmd`](diagrams/seq-csv-bulk-import.mmd)
**Source**: `backend/app/api/csv_import.py`, `backend/app/services/csv_import_service.py`

```mermaid
sequenceDiagram
    actor U as Tenant User
    participant FE as React SPA (ImportDialog.tsx)
    participant API as FastAPI (csv_import.py)
    participant SVC as csv_import_service
    participant DB as PostgreSQL

    U->>FE: Select CSV file, optionally choose a tool preset\n(TestRail/Zephyr/Jira)
    FE->>API: POST /test-cases/import/detect-columns?preset=testrail (file)
    API->>API: validate extension/.csv, size <= csv_import_max_bytes, UTF-8 decode
    API->>SVC: detect_columns(csv_text, preset)
    SVC->>SVC: parse header + sample rows,\nfuzzy-match to a suggested column mapping
    SVC-->>API: {headers, sample_rows, suggested_mapping}
    API-->>FE: 200 OK (nothing written to DB yet)
    FE->>U: Show mapping confirmation UI (editable)

    U->>FE: Confirm/adjust mapping, submit
    FE->>API: POST /test-cases/import/mapped (file, mapping JSON)
    API->>API: require_permission(testcase.bulk_import_export)
    API->>SVC: import_test_cases_mapped(tenant_id, role_code, user_id, csv_text, mapping)
    SVC->>SVC: materialize all rows up front, then reject whole file if rows > csv_import_max_rows (2000)
    SVC->>DB: preload existing (project_id, title_lower) pairs
    loop for each row
        SVC->>SVC: validate required fields, detect in-batch duplicate title
        alt row invalid or duplicate
            SVC->>SVC: record row error (does not abort batch)
        else row valid
            SVC->>DB: INSERT test_cases, test_case_versions, steps
        end
    end
    SVC->>DB: INSERT audit_logs (action=test_case.bulk_imported)
    SVC-->>API: ImportReport {created_count, errors[]}
    API-->>FE: 200 OK
    FE->>U: Show results, and "Download Error Report (CSV)" if any errors
```

**Notes**: the TestRail/Zephyr/Jira preset mappings are fuzzy-matched suggestions, explicitly labeled in the UI as unverified against a real export from those tools (no real accounts/files were available in this environment to validate against).

## 9. Scheduled / Emailed Compliance PDF Report

**Diagram source**: [`diagrams/seq-scheduled-report.mmd`](diagrams/seq-scheduled-report.mmd)
**Source**: `backend/app/api/report_schedule.py`, `backend/app/services/report_schedule_service.py`, `backend/app/core/pdf_report.py`, `backend/app/worker.py`

```mermaid
sequenceDiagram
    actor Admin as Tenant Admin
    participant API as FastAPI (report_schedule.py)
    participant DB as PostgreSQL
    participant Worker as app/worker.py (sweep thread, advisory lock)
    participant SVC as report_schedule_service
    participant PDF as app/core/pdf_report.py (reportlab)
    participant SMTP as SMTP Server

    Admin->>API: POST /report-schedules {cadence: 'weekly', recipient_emails[]}
    API->>DB: INSERT report_schedules (enabled=true)
    API-->>Admin: 201 Created

    loop every 900s (worker tick)
        Worker->>SVC: run_due_schedules(db)
        SVC->>DB: SELECT report_schedules WHERE enabled\nAND due (cadence vs last_run_at)
        loop for each due schedule, per tenant
            SVC->>DB: set_tenant_context(db, schedule.tenant_id)
            SVC->>DB: claim: last_run_at=now() under FOR UPDATE SKIP LOCKED, COMMIT (ADR-213)
            SVC->>DB: gather compliance report data\n(reuses reporting_service aggregation)
            SVC->>PDF: render_compliance_pdf(report_data)
            PDF-->>SVC: PDF bytes
            SVC->>SMTP: send email (PDF attachment) to recipient_emails
            Note over SVC,DB: if build or send fails, last_run_at is restored and the next sweep retries
        end
    end

    Note over SVC,PDF: reportlab chosen over weasyprint: pure-Python,\nno system pango/cairo/gdk-pixbuf dependency,\nno Dockerfile changes needed (Pass 4 decision).
```

## 10. AI Knowledge Document Upload, Extraction, Approval and Search

**Diagram source**: [`diagrams/seq-ai-knowledge.mmd`](diagrams/seq-ai-knowledge.mmd)
**Source**: `backend/app/api/ai_knowledge.py`, `backend/app/services/ai/knowledge.py`, `backend/app/services/ai/extraction.py`, `backend/app/services/job_service.py`, `backend/app/worker.py`, `backend/app/core/storage.py`, `backend/app/services/ai/tools.py`, `frontend/src/routes/ai/KnowledgeTab.tsx`

```mermaid
sequenceDiagram
    actor M as Maker (ai.knowledge.manage)
    actor C as Checker (ai.knowledge.approve)
    participant FE as React SPA (/ai, Knowledge tab)
    participant API as FastAPI (ai_knowledge.py)
    participant ST as Storage backend (storage.py)
    participant DB as PostgreSQL
    participant W as worker (main job loop)

    M->>FE: Upload document (PDF, DOCX, TXT or MD), type, dates, project or tenant-wide
    FE->>API: POST /ai/knowledge/sources (multipart)
    API->>API: slowapi rate limit (20/min), extension, size limit,\ncontent signature, plan storage limit, malware scan
    alt rejected
        API-->>FE: error envelope (nothing stored)
    else accepted
        API->>ST: save tenant/knowledge/uuid_file
        ST-->>API: storage_path
        API->>DB: INSERT ai_knowledge_sources (status=draft, extraction_status=pending)\n+ audit_logs (ai.knowledge.uploaded)
        API->>DB: INSERT background_jobs (job_type=knowledge_extract, payload.source_id)
        API-->>FE: 201 Created {source}
    end

    loop every 3 s while extraction is pending or processing
        FE->>API: GET /ai/knowledge/sources/{id}
        API-->>FE: {status, extraction_status, chunk_count, unreadable_pages}
    end

    W->>DB: claim_one(exclude_types=AI_JOB_TYPES), main lane, not the AI lane
    W->>DB: set_tenant_context, UPDATE source extraction_status=processing
    W->>ST: read storage_path
    ST-->>W: file bytes
    W->>W: extract text (pypdf per page, DOCX via zipfile + defusedxml, TXT/MD)\nchunk to about 1200 chars, never across a page
    alt no text or unreadable file
        W->>DB: UPDATE source extraction_status=failed, extraction_error
    else text found
        W->>DB: DELETE old chunks, INSERT ai_knowledge_chunks (seq, page, section, text)\ntsv is a generated column (GIN index)
        W->>DB: UPDATE source extraction_status=extracted (or partial with unreadable_pages)
    end
    W->>DB: INSERT audit_logs (ai.knowledge.extracted), job succeeded

    C->>FE: Review extracted text, approve
    FE->>API: POST /ai/knowledge/sources/{id}/approve
    API->>DB: check draft, extracted or partial, approver is not the uploader (Admin excepted)
    alt refused
        API-->>FE: 409 or 403 error envelope
    else approved
        API->>DB: UPDATE source status=approved, approved_by\nprevious version (supersedes_id) becomes superseded
        API->>DB: INSERT audit_logs (ai.knowledge.approved, ai.knowledge.superseded)
        API-->>FE: 200 {source}
    end

    M->>FE: Search the knowledge base
    FE->>API: GET /ai/knowledge/search?q=...&project_id=...
    API->>DB: plainto_tsquery words OR-ed, tsv @@ query, ts_rank_cd\nonly approved, in date on as_of, visible projects, tenant (RLS)
    DB-->>API: chunks + source title, version, page, section
    API-->>FE: 200 [{citation, text, rank}]

    Note over API,W: Agents use the same search through the L0 tool search_knowledge in the worker AI lane,<br/>run as the initiating user. format_excerpts wraps each passage in document_excerpt<br/>delimiters, so document text stays data. No model call in extraction, approval or search.
```

**Notes**: ADR-230. No model call takes part. The extraction job runs on the worker's main job loop, so it never waits behind a model run in the AI lane. A failed or partly unreadable document is recorded on the source (`failed`, or `partial` with `unreadable_pages`), not on the job. Only approved, in-date documents are searched, and a Tester's search never returns another project's documents. Insurance rules follow the same maker-checker pattern: a version is drafted, tested against sample facts, submitted, then approved by someone else, and `POST /ai/rules/evaluate` uses the version in force on `as_of`.

## 11. AI BRD to Draft Requirements and Test Cases, and Reviews

**Diagram source**: [`diagrams/seq-ai-brd-workflow.mmd`](diagrams/seq-ai-brd-workflow.mmd)
**Source**: `backend/app/api/ai.py`, `backend/app/services/ai/workflows.py`, `backend/app/services/ai/domain.py`, `backend/app/services/ai/executions.py`, `backend/app/services/ai/tools.py`, `backend/app/services/ai/drafts.py`, `backend/app/services/ai/reviews.py`, `frontend/src/routes/ai/KnowledgeTab.tsx`, `frontend/src/routes/ai/ReviewsTab.tsx`

```mermaid
%% Sequence: BRD to draft requirements and test cases, run in turns, reviewed in AI > Reviews (ADR-231)
%% Source: backend/app/api/ai.py, backend/app/services/ai/workflows.py (brd_to_drafts),
%%         backend/app/services/ai/executions.py (run_execution, _requeue), runtime.py (CONTINUE, Consulted),
%%         backend/app/services/ai/domain.py, matching.py, rules.py (find_rules), drafts.py, reviews.py,
%%         backend/app/services/ai/tools.py, backend/app/services/ai/agents/test_architect.toml,
%%         agents/motor_domain_expert.toml, backend/app/worker.py,
%%         frontend/src/routes/ai/KnowledgeTab.tsx, ReviewsTab.tsx
sequenceDiagram
    actor U as Tenant User (ai.agent.run)
    participant FE as React SPA (/ai, Knowledge and Reviews tabs)
    participant API as FastAPI (ai.py)
    participant DB as PostgreSQL
    participant W as worker (AI lane thread)
    participant TA as Test Architect brd_to_drafts (workflows.py)
    participant DX as Motor Insurance Domain Expert (consulted, domain.py)
    participant Ollama as Ollama model server (ollama container, local)

    U->>FE: Knowledge tab, Create drafts on an approved BRD
    FE->>API: POST /ai/brd-workflows {knowledge_source_id, project_id?,\ngenerate_test_cases, cases_per_requirement}
    API->>API: slowapi rate limit (10/min)
    API->>DB: source is a BRD with extracted text, project from source or request,\nproject access, testcase.create, AI on, agent enabled, plan quota
    alt rejected (not a BRD, no text, no access)
        API-->>FE: error envelope (409 on project mismatch, nothing queued)
    else accepted
        API->>DB: INSERT ai_executions (capability=brd_to_drafts, target_type=project, status=queued)\n+ background_jobs (job_type=ai_execution)
        API-->>FE: 202 Accepted {execution}
    end

    loop every turn until done, cancelled or the 8 h cap
        W->>DB: claim_one(only_types=[ai_execution]), re-read permissions,\nUPDATE ai_executions status=running, status_changed_at
        W->>TA: run handler with saved state (stage extract, domain, test_cases)
        opt stage extract
            TA->>DB: tool read_knowledge_source (L0), chunks grouped into batches of 2400 chars
            TA->>Ollama: brd_excerpt with page markers, extract requirements
            Ollama-->>TA: requirements with BRD id and page
            TA->>DB: tool create_requirement_draft (L1, requirement.manage)\nrequirement status=draft, description ends with Source line
            TA->>DB: INSERT ai_draft_records (entity_type=requirement, status=pending,\nsource_ref, citation, duplicates by rapidfuzz)
        end
        opt stage domain (needs ai.rules.view, Domain Expert on)
            TA->>DX: consult on each requirement (step records agent and agent_version)
            DX->>DB: tool find_rules (L0), approved in-force rules sharing terms
            alt no matching rule
                DX-->>TA: not_covered (decided by code, no model call)
            else rules found
                DX->>DB: tool search_knowledge (L0), up to 3 passages from approved non-BRD documents
                DX->>Ollama: numbered rules and passages, compare with the requirement
                Ollama-->>DX: consistent, conflict, not_covered or unclear with rule and passage numbers
                DX->>DX: drop numbers not in the input, nothing left gives unclear
                DX-->>TA: findings
            end
            TA->>DB: UPDATE ai_draft_records.findings
        end
        opt stage test_cases (needs testcase.create)
            TA->>Ollama: requirement plus domain findings, 1 to 3 test cases
            Ollama-->>TA: cases with scenario type, preconditions, test data, expected result
            TA->>DB: tool create_test_case_draft (L1), test case status=draft, scenario_type custom field,\nlink to requirement, INSERT ai_draft_records (entity_type=test_case, parent_id)
        end
        alt turn time used up (600 s) and work remains
            TA-->>W: CONTINUE with state
            W->>DB: save state as result, status=queued, status_changed_at,\nINSERT new background_jobs (job_type=ai_execution) behind other AI work
        else stage done
            TA-->>W: result with counts and warnings
            W->>DB: UPDATE ai_executions status=completed (or partially_completed or failed)\nINSERT audit_logs (ai.brd_drafts_created, counts only)
        end
    end

    U->>FE: AI page, Reviews tab
    loop every 10 s while the run is working
        FE->>API: GET /ai/reviews/{execution_id}
        API->>DB: SELECT ai_draft_records, projects the user can see
        API-->>FE: requirements over test cases, citation, findings,\nduplicates, scenario type, missing fields
    end
    U->>FE: Keep or Discard (bulk)
    FE->>API: POST /ai/reviews/decisions {record_ids, decision keep or discard}
    API->>DB: keep needs record.contribute, status=kept, decided_by, decided_at\ndiscard needs requirement.manage or test case delete rule, only while draft,\ndeletes the entity and its pending test cases
    API->>DB: INSERT audit_logs (ai.draft.kept, ai.draft.discarded)
    API-->>FE: 200 {decided, skipped with reasons}
    U->>FE: Submit kept test cases for review (bulk)
    FE->>API: existing test case submit endpoint, per kept test case

    Note over TA,DX: One execution of the Test Architect. Rule lookup, not_covered, duplicates and page checks are code.<br/>The AI never edits existing records, never submits and never approves.<br/>POST /requirements/{id}/ai-domain-check (check_requirement) and POST /ai/domain/questions<br/>(answer_domain_question) run the Domain Expert alone through the same 202 and poll pattern.
```

**Notes**: ADR-231. The run is one execution of the Test Architect's `brd_to_drafts`, worked in turns of up to `AI_WORKFLOW_TURN_SECONDS`; between turns it is re-queued behind other AI work. Rule lookup, "not covered" findings, duplicates and citations are plain code; the model extracts requirements, compares them with the rules found, and writes test cases. Everything it creates is a draft registered in `ai_draft_records`; people keep or discard drafts in AI › Reviews.

## Not Identified in Current Implementation

- GDPR physical-erasure and WORM audit-log-shipping sequences do not exist because the underlying features do not exist yet (see `PROCESS_FLOW_DIAGRAMS.md`'s GDPR flowchart and `docs/KNOWN_GAPS.md` GAP-01/GAP-03).
