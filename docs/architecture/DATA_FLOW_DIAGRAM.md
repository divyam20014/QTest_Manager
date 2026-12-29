# Data Flow Diagrams (DFD)

**Purpose**: trace how data moves between external entities, processes, and data stores, at increasing levels of detail.
**Scope**: Level 0 (whole-system context), Level 1 (application-wide process map), Level 2 (per-module detail for Test Execution, Defect Management, RBAC/Auth, and AI Assistant Services — the four modules judged most structurally significant; Project/Test-Case-Authoring and Reporting flows are covered at Level 1 granularity and in the Sequence Diagrams document instead of a dedicated Level 2, to avoid near-duplicate diagrams).

## Level 0 — Context Diagram

**Diagram source**: [`diagrams/dfd-level0.mmd`](diagrams/dfd-level0.mmd)

```mermaid
flowchart LR
    TenantUser(["Tenant User\n(Admin/Manager/Tester/Custom Role)"])
    PlatformAdmin(["Platform Administrator"])
    CISystemEnt(["CI/CD Pipeline"])
    EmailRecipients(["Report Email Recipients"])

    subgraph Deployment["Organization's own server (inside the deployment)"]
        Q-Vera{{"Q-Vera\nTest Management Platform"}}
        OllamaSrv["Ollama model server\n(ollama container, local)"]
    end

    TenantUser -- "Login, test authoring, execution,\ndefect triage, reporting,\nknowledge documents, insurance rules" --> Q-Vera
    Q-Vera -- "Dashboards, test/defect data,\nnotifications, reports" --> TenantUser

    PlatformAdmin -- "Tenant provisioning,\napprove/suspend" --> Q-Vera
    Q-Vera -- "Tenant status, audit trail" --> PlatformAdmin

    CISystemEnt -- "Automated test result webhooks\n(bearer service token)" --> Q-Vera
    Q-Vera -- "Accept/reject outcomes" --> CISystemEnt


    Q-Vera -- "Scheduled compliance report (PDF)" --> EmailRecipients

    Q-Vera -- "Test-case generation / review /\nassistant query prompts\n(worker AI lane, background executions;\ninternal, never leaves the server)" --> OllamaSrv
    OllamaSrv -- "Schema-constrained JSON" --> Q-Vera
```

**External entities**: Tenant User, Platform Administrator, CI/CD Pipeline, Report Email Recipients. The Ollama model server that answers the AI features is **not** an external entity: it runs as the `ollama` container inside the same deployment (ADR-228), so prompts and tenant data never leave the organization's server. **Observation**: Q-Vera has one fully machine-to-machine entry point (the CI webhook), deliberately separate from the human session-cookie plane.

## Level 1 — Application Data Flow

**Diagram source**: [`diagrams/dfd-level1.mmd`](diagrams/dfd-level1.mmd)

```mermaid
flowchart TB
    TenantUser(["Tenant User"])
    PlatformAdmin(["Platform Admin"])
    CISystemEnt(["CI/CD System"])

    P1["1.0 Authentication &\nSession Management\napp/api/auth.py"]
    P2["2.0 RBAC & Permission\nEnforcement\napp/core/auth.py, roles.py"]
    P3["3.0 Project & Portfolio\nManagement\napp/api/projects.py"]
    P4["4.0 Test Case Authoring &\nVersioning\napp/api/test_cases.py"]
    P5["5.0 Test Execution\nEngine\napp/api/execution.py"]
    P6["6.0 Defect\nManagement\napp/api/defects.py"]
    P7["7.0 Reporting &\nAnalytics\napp/api/reporting.py"]
    P8["8.0 AI Assistant\nServices\napp/api/ai.py,\nai_knowledge.py"]
    P9["9.0 CI/CD Result\nIngestion\napp/api/ci.py"]
    P10["10.0 Audit Logging\napp/services/audit_service.py"]
    P11["11.0 Background Job\nProcessing\napp/worker.py"]

    DS1[("D1 users / sessions /\nroles / permissions")]
    DS2[("D2 projects /\ntest_modules")]
    DS3[("D3 test_cases /\ntest_case_versions / steps")]
    DS4[("D4 test_runs /\ntest_run_cases / execution_steps")]
    DS5[("D5 defects /\ndefect_links")]
    DS6[("D6 audit_logs\n(hash-chained, insert-only)")]
    DS7[("D7 background_jobs")]
    DS8[("D8 attachments\n(disk/S3)")]

    TenantUser --> P1
    P1 --> DS1
    P1 --> P2
    P2 --> DS1

    PlatformAdmin --> P3
    TenantUser --> P3
    P3 --> DS2
    P2 -.authorizes.-> P3

    TenantUser --> P4
    P4 --> DS3
    P4 --> DS2
    P2 -.authorizes.-> P4

    TenantUser --> P5
    P5 --> DS4
    P5 --> DS3
    P2 -.authorizes.-> P5
    CISystemEnt --> P9
    P9 --> P5

    TenantUser --> P6
    P5 -- "Fail verdict triggers\nquick-create" --> P6
    P6 --> DS5

    TenantUser --> P7
    DS3 --> P7
    DS4 --> P7
    DS5 --> P7
    P7 -- "scheduled PDF" --> P11

    TenantUser --> P8
    DS3 --> P8
    P8 -- "token usage" --> DS1
    P8 -- "queue ai_execution /\nknowledge_extract jobs" --> DS7
    P8 -- "knowledge document files" --> DS8
    P11 -- "knowledge_extract:\nread file, write chunks" --> P8

    P3 --> P10
    P4 --> P10
    P5 --> P10
    P6 --> P10
    P1 --> P10
    P10 --> DS6

    P11 --> DS7
    P11 --> P9
    P11 --> P7
    P11 --> DS8
```

**Key observation**: Process 2.0 (RBAC) is a cross-cutting authorization gate on nearly every other process rather than a standalone feature — modeled here with dashed "authorizes" edges into 3.0/4.0/5.0 to avoid implying it's a sequential pipeline stage. Process 10.0 (Audit Logging) is similarly cross-cutting: every mutating process writes to the same insert-only, hash-chained store.

## Level 2 — Test Execution Module

**Diagram source**: [`diagrams/dfd-level2-execution.mmd`](diagrams/dfd-level2-execution.mmd)
**Source code**: `backend/app/api/execution.py`, `backend/app/services/execution_service.py`

```mermaid
flowchart TB
    Tester(["Tester / assigned user"])
    Manager(["Manager / Admin"])
    CI(["CI system"])

    P5_1["5.1 Create Run\n(from Project, Suite, or ad hoc)\nexecution_service.create_test_run /\ncreate_run_from_suite"]
    P5_2["5.2 Assign Run Cases\nPATCH /test-run-cases/{id}/assign"]
    P5_3["5.3 Open Step\n(record opened_at, enforce\nStrict assignee-only access)"]
    P5_4["5.4 Record Verdict\n(pass/fail/ignore,\nrow-locked rollup recompute)"]
    P5_5["5.5 Pause / Resume Run\n(Admin/Manager only)"]
    P5_6["5.6 Recompute Run Case\nStatus Rollup"]
    P5_7["5.7 CI Result Ingestion\nrecord_ci_result()"]

    DS_Cases[("test_cases /\ntest_case_versions / steps")]
    DS_Suites[("test_suites /\ntest_suite_cases")]
    DS_DataSets[("test_data_sets /\ntest_data_set_rows")]
    DS_Runs[("test_runs /\ntest_run_cases")]
    DS_Steps[("execution_steps")]
    DS_Defects[("defects (quick-create\non Fail verdict)")]
    DS_Notif[("notifications")]
    DS_Audit[("audit_logs")]

    Manager --> P5_1
    DS_Cases --> P5_1
    DS_Suites -. "optional source" .-> P5_1
    DS_DataSets -. "optional parameterization,\none TestRunCase per selected row" .-> P5_1
    P5_1 --> DS_Runs

    Manager --> P5_2
    P5_2 --> DS_Runs
    P5_2 --> DS_Notif

    Tester --> P5_3
    DS_Runs --> P5_3
    P5_3 --> DS_Steps

    Tester --> P5_4
    DS_Steps --> P5_4
    P5_4 --> DS_Steps
    P5_4 --> P5_6
    P5_4 -- "on Fail" --> DS_Defects
    P5_6 --> DS_Runs
    P5_6 -- "run_case completed" --> DS_Notif

    Manager --> P5_5
    P5_5 --> DS_Runs

    CI --> P5_7
    P5_7 --> DS_Steps
    P5_7 --> P5_6

    P5_1 --> DS_Audit
    P5_4 --> DS_Audit
    P5_5 --> DS_Audit
```

**Technical observation**: 5.6 (rollup recompute) is drawn as a distinct process because it is a genuine shared sub-routine (`_recompute_run_case_status`) invoked from two independent entry points — human verdict recording (5.4) and automated CI ingestion (5.7) — and a real concurrency bug was once found and fixed exactly at this convergence point (two concurrent verdicts on different steps of the same run case corrupting the rollup; fixed with `SELECT ... FOR UPDATE`).

## Level 2 — Defect Management Module

**Diagram source**: [`diagrams/dfd-level2-defects.mmd`](diagrams/dfd-level2-defects.mmd)
**Source code**: `backend/app/api/defects.py`, `backend/app/services/defect_service/` (a package)

```mermaid
flowchart TB
    Reporter(["Reporter (any role with defect.create)"])
    Assignee(["Assigned user (project member)"])
    Triager(["Manager / Admin"])
    WorkerProc(["Background Worker\n(SLA sweep)"])

    P6_1["6.1 Create Defect\n(manual or Fail-verdict quick-create,\nor linked to existing)"]
    P6_2["6.2 Update Status\n(forward-only sequence:\nNew->Open->Fixed->Verified->Closed)"]
    P6_3["6.3 Reopen Defect\n(dedicated path, increments\nreopened_count)"]
    P6_4["6.4 Assign / Triage\n(root_cause, environment,\nbuild/release linkage)"]
    P6_5["6.5 SLA Breach Sweep\n(periodic, aging-based)"]
    P6_6["6.6 Bulk Import / Export\nCSV"]

    DS_Defects[("defects / defect_links")]
    DS_Envs[("environments / builds / releases")]
    DS_Notif[("notifications")]
    DS_Audit[("audit_logs")]
    DS_Comments[("comments / comment_mentions")]

    Reporter --> P6_1
    P6_1 --> DS_Defects
    P6_1 --> DS_Audit

    Triager --> P6_2
    DS_Defects --> P6_2
    P6_2 --> DS_Defects
    P6_2 -- "on Closed" --> DS_Notif
    P6_2 --> DS_Audit

    Triager --> P6_3
    P6_3 --> DS_Defects

    Triager --> P6_4
    DS_Envs --> P6_4
    P6_4 --> DS_Defects

    WorkerProc --> P6_5
    DS_Defects --> P6_5
    P6_5 --> DS_Notif
    P6_5 --> DS_Defects

    Reporter --> P6_6
    P6_6 --> DS_Defects

    Assignee --> DS_Comments
    DS_Comments --> DS_Notif
```

**Technical observation**: status update (6.2) is deliberately forward-only (ADR-026) — reopening (6.3) is modeled as a separate process because it is implemented as a distinct code path (`defect_service.reopen_defect`) rather than a reverse transition of 6.2, preserving the forward-only invariant everywhere else in the state machine.

## Level 2 — RBAC / Authentication Module

**Diagram source**: [`diagrams/dfd-level2-rbac.mmd`](diagrams/dfd-level2-rbac.mmd)
**Source code**: `backend/app/core/auth.py`, `backend/app/api/roles.py`, `backend/app/services/role_service.py`

```mermaid
flowchart TB
    User(["Any authenticated caller"])
    Admin(["Tenant Admin"])

    P2_1["2.1 Parse Session Cookie\nparse_session_cookie()"]
    P2_2["2.2 Resolve Session\n(expiry, idle timeout,\nrevocation, MFA-verified check)"]
    P2_3["2.3 Load Role & Permissions\n_load_role_and_permissions()"]
    P2_4["2.4 Compute Effective\nAccess Tier (ADR-059)\n(system role code, or\nmanager/tester-equivalent\nfor custom roles)"]
    P2_5["2.5 IP Allowlist\nEnforcement"]
    P2_6["2.6 require_permission(code)\nDependency Check"]
    P2_7["2.7 Role Builder\n(create/edit custom role +\npermission set)"]

    DS_Sessions[("sessions")]
    DS_Users[("users")]
    DS_Roles[("roles / permissions /\nrole_permissions")]
    DS_Tenants[("tenants.ip_allowlist")]

    User --> P2_1
    P2_1 --> P2_2
    DS_Sessions --> P2_2
    P2_2 -- "update last_seen_at" --> DS_Sessions
    P2_2 --> P2_5
    DS_Tenants --> P2_5
    P2_5 --> P2_3
    DS_Users --> P2_3
    DS_Roles --> P2_3
    P2_3 --> P2_4
    P2_4 -- "SessionContext\n(role_code, display_role, permissions)" --> P2_6
    P2_6 -- "403 ForbiddenError if missing" --> User

    Admin --> P2_7
    P2_7 --> DS_Roles
```

## Level 2 — AI Assistant Services Module

**Diagram source**: [`diagrams/dfd-level2-ai.mmd`](diagrams/dfd-level2-ai.mmd)
**Source code**: `backend/app/api/ai.py`, `backend/app/api/ai_knowledge.py`, `backend/app/services/ai_service.py`, `backend/app/services/ai/`, `backend/app/services/job_service.py`, `backend/app/worker.py`, `backend/app/core/ai/`, `backend/app/core/storage.py`

```mermaid
flowchart TB
    User(["Tenant User"])

    P8_7["8.7 Start AI Execution\n(feature route or POST /ai/agents/{key}/run)\npermission, agent, quota checks -> 202"]
    P8_8["8.8 Worker AI Lane\n(one run at a time)\nre-check permissions, load agent version,\nRunContext: use_tool / call_model"]
    P8_9["8.9 Poll Execution\nGET /ai/executions/{id}"]

    P8_1["8.1 Generate Test Cases\nfrom Requirement\ngenerate_test_cases_for_requirement()"]
    P8_2["8.2 AI Review\nof Test Case\nreview_test_case()"]
    P8_3["8.3 Analyze Requirement\nChange Impact\nanalyze_requirement_change()"]
    P8_4["8.4 QA Assistant\nConversational Query\nanswer_assistant_question()"]
    P8_5["8.5 Defect Root-Cause\nSuggestion\n(part of AI Defect Assistant)"]
    P8_6["8.6 Usage Metering &\nLimit Enforcement"]

    P8_10["8.10 Upload Knowledge Document\nPOST /ai/knowledge/sources (or /versions)\nPDF, DOCX, TXT, MD -> draft"]
    P8_11["8.11 Extract Text\n(worker main lane, job knowledge_extract)\npypdf per page, DOCX, TXT/MD\nchunks of about 1200 chars, never across pages"]
    P8_12["8.12 Approve / Retire Document\n(maker-checker, not the uploader)\napproving a new version supersedes the old one"]
    P8_13["8.13 Search Knowledge\nGET /ai/knowledge/search, tool search_knowledge\nPostgres full-text, approved + in date,\nproject visibility, citations"]
    P8_14["8.14 Author & Approve Rule Versions\ndraft, test, submit, approve / reject / retire\n(maker-checker, frozen once submitted,\nauto end-dates the open approved version)"]
    P8_15["8.15 Evaluate Rules\nPOST /ai/rules/evaluate, tool evaluate_rules\nversion in force on as_of,\nthree-valued conditions (Decimal)"]

    DS_Tenant[("tenants.ai_enabled /\nai_provider = local")]
    DS_AgentSettings[("ai_tenant_agent_settings")]
    DS_Agents[("ai_agents /\nai_agent_versions\n(global, synced from TOML)")]
    DS_Exec[("ai_executions")]
    DS_Steps[("ai_execution_steps")]
    DS_Jobs[("background_jobs\n(job_type = ai_execution)")]
    DS_Reqs[("requirements /\nrequirement_versions")]
    DS_Cases[("test_cases /\ntest_case_versions")]
    DS_Defects[("defects")]
    DS_Usage[("ai_usage_logs")]
    DS_Files[("Storage backend\n(local volume or S3)\nuploaded document files")]
    DS_KSources[("ai_knowledge_sources")]
    DS_KChunks[("ai_knowledge_chunks\n(tsv, GIN index)")]
    DS_KJobs[("background_jobs\n(job_type = knowledge_extract)")]
    DS_Rules[("insurance_rules /\ninsurance_rule_versions")]
    Ollama["Ollama model server\n(ollama container, local)\nPOST /api/chat"]

    User --> P8_7
    DS_Tenant --> P8_7
    DS_AgentSettings --> P8_7
    P8_7 --> DS_Exec
    P8_7 --> DS_Jobs

    User --> P8_9
    DS_Exec --> P8_9
    P8_9 -- "status, progress, result" --> User

    DS_Jobs --> P8_8
    DS_Agents --> P8_8
    DS_AgentSettings --> P8_8
    P8_8 --> DS_Exec
    P8_8 --> DS_Steps
    P8_8 --> P8_1
    P8_8 --> P8_2
    P8_8 --> P8_3
    P8_8 --> P8_4
    P8_8 --> P8_5

    DS_Reqs --> P8_1
    P8_1 --> Ollama
    Ollama --> P8_1
    P8_1 --> DS_Cases
    P8_1 --> P8_6

    DS_Cases --> P8_2
    P8_2 --> Ollama
    P8_2 --> P8_6

    DS_Reqs --> P8_3
    P8_3 --> Ollama
    P8_3 --> P8_6

    DS_Cases --> P8_4
    DS_Defects --> P8_4
    P8_4 --> Ollama
    P8_4 --> P8_6

    DS_Defects --> P8_5
    P8_5 --> Ollama
    P8_5 --> P8_6

    P8_6 --> DS_Usage
    DS_Tenant -. "ai_monthly_request_limit\n(Plan)" .-> P8_6
    DS_Tenant -. "ai_monthly_request_limit\n(checked before queueing)" .-> P8_7

    User --> P8_10
    P8_10 -- "file bytes" --> DS_Files
    P8_10 -- "draft row, extraction pending" --> DS_KSources
    P8_10 --> DS_KJobs
    DS_KJobs --> P8_11
    DS_Files --> P8_11
    P8_11 -- "replace chunks" --> DS_KChunks
    P8_11 -- "extraction_status, unreadable_pages" --> DS_KSources

    User --> P8_12
    P8_12 -- "approved / superseded / retired" --> DS_KSources

    User --> P8_13
    DS_KSources --> P8_13
    DS_KChunks --> P8_13
    P8_13 -- "passages with citations" --> User

    User --> P8_14
    P8_14 --> DS_Rules
    DS_KSources -. "cited document must be approved" .-> P8_14

    User --> P8_15
    DS_Rules --> P8_15
    P8_15 -- "per rule: pass / fail / refer / warn /\nnot_applicable / incomplete /\nno_approved_version" --> User

    P8_8 -. "L0 tool search_knowledge" .-> P8_13
    P8_8 -. "L0 tool evaluate_rules" .-> P8_15
```

**Background executions (ADR-229)**: none of 8.1–8.5 runs inside the web request any more. 8.7 checks AI on, agent enabled, permissions and quota, writes an `ai_executions` row (queued) plus a `background_jobs` row (`ai_execution`) and returns 202. 8.8 is the worker's AI lane thread (one run at a time): it re-checks the user's permissions, loads the agent version and runs the capability through `RunContext`, recording every tool use and model attempt in `ai_execution_steps`. The browser follows the run through 8.9 (`GET /ai/executions/{id}`, back-off up to 5 s). Worker sweeps expire runs queued longer than 30 minutes, fail runs abandoned by a dead worker and purge finished runs after 90 days.

**Knowledge base and insurance rules (ADR-230)**: 8.10 to 8.15 never call the model. 8.10 stores the uploaded file in the storage backend, writes a draft `ai_knowledge_sources` row and queues a `knowledge_extract` job. 8.11 runs that job on the worker's main job loop, not the AI lane. It reads the file, extracts text page by page and writes `ai_knowledge_chunks` (about 1,200 characters each, never across a page). 8.12 is maker-checker: the uploader cannot approve (an Admin excepted), and approving a new version marks the old one superseded. 8.13 searches only approved, in-date documents the caller may see, with Postgres full-text search, and returns each passage with its citation. 8.14 keeps rule versions: a version is frozen once submitted, and approving one ends the open approved version the day before. 8.15 evaluates each rule with the version in force on `as_of`; a missing fact gives `incomplete`, never a guess. Agents reach 8.13 and 8.15 through the L0 tools `search_knowledge` and `evaluate_rules`, run as the initiating user.

**Technical observation**: every AI sub-process converges on 8.6 (usage metering) before returning to the caller — `ai_usage_logs` records both successful and failed calls (`success: bool` column), so usage auditing works even when the provider call itself fails. There is no AI API key (ADR-228): the provider, called only from the worker AI lane through `RunContext.call_model`, calls the local Ollama model server (`ollama` container, `POST /api/chat` with a JSON Schema in `format`) on the internal network, and the only tenant-level gate is `tenants.ai_enabled` plus the plan's monthly AI request limit.

## Not Identified in Current Implementation

- A dedicated Level 2 DFD for Reporting/Analytics was not produced separately — its data flows (aggregation across `test_cases`/`defects`/`execution_steps`, scheduled PDF generation) are fully covered by Level 1 Process 7.0/11.0 and by the Scheduled Report sequence diagram; a standalone Level 2 would have substantially duplicated that content.
- External tracker sync (Jira/GitHub/GitLab) data flows are **not shown** — per `docs/KNOWN_GAPS.md`, this integration was explicitly declined/deferred by the user during a prior phase of this engagement and no corresponding code path exists to diagram.
