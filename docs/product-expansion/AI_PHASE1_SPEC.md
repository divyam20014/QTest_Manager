# AI platform Phase 1: foundation (spec)

Status: **built (2026-12-27)**, awaiting the owner's review. Plan: `AI_INTELLIGENCE_AUDIT_AND_PLAN.md`, section 6. ADR-229 records the result.

Differences from the draft below, decided during the build:
- `ai.agent.run` went to **every** role, not only roles holding `record.contribute`. The Viewer role would otherwise have lost the assistant, which needed no permission before.
- The gateway lives in `app/services/ai/runtime.py` (`RunContext.call_model`), not a separate module.
- A run past its time limit ends as `failed`, or as `partially_completed` if it had produced something. `expired` is kept for runs that waited too long in the queue.
- User erasure also removes the text of a user's assistant questions and the answers (ADR-086).

## Goal

One shared, auditable way to run AI work: an agent registry, background executions with steps, a model gateway, a tool layer, and permissions. The five existing AI features move onto it, with the same screens, and stop blocking web requests. Two new screens, **AI › Agents** and **AI › Tasks**, show the catalogue and every run.

## Scope

| # | Item | Notes |
|---|---|---|
| F1 | **Agent registry** | Agent definitions are TOML files in `backend/app/services/ai/agents/`. A shared instruction layer (`_shared.toml`) is prepended to every prompt. Each file is synced to `ai_agents` / `ai_agent_versions` with a content hash. A version row is immutable (the app role may only insert). Every execution records the exact version it used. |
| F2 | **First agents** | Only what exists today, no placeholder agents. **AI Test Architect** (generate test cases, review a test case, requirement change impact), **QA Manager Copilot** (answer a question about your data), **AI Defect Intelligence** (suggest a possible root cause). Phases 3–5 add capabilities and agents. |
| F3 | **Tenant agent settings** | An admin (`ai.agent.manage`) can enable or disable an agent for the organization, and pin it to an earlier version (rollback). All agents are enabled by default once AI is on. |
| F4 | **Executions** | `ai_executions` and `ai_execution_steps`. Statuses: created, queued, running, completed, completed_with_warnings, partially_completed, failed, cancelled, expired; waiting_for_input and waiting_for_approval are reserved for later phases. Each execution keeps its input, the input hash, its target, its result and its error. |
| F5 | **Runner** | Executions run on the existing job queue (`job_type = ai_execution`), in a dedicated **AI lane** thread of the worker, one at a time. Other jobs never wait behind a model call. The runner checks cancellation and the overall time limit between steps, retries a failed model call once, keeps partial results, and marks queued runs older than the queue limit as expired. |
| F6 | **Model gateway** | `AIProvider.complete_json(prompt, schema, max_tokens)` is the only model entry point. Output schemas come from Pydantic models in code, so the contract the code relies on is the one the model is constrained to. Every call is validated, recorded as a step (model, prompt version, tokens, time) and metered in `ai_usage_logs` (new `execution_id` column). |
| F7 | **Tool layer** | Typed tools wrap existing services. L0 tools read: requirement, test case, defect, tenant data for the assistant. L1 tools create drafts: test case draft, requirement–test case link. Each tool declares its level and permission, runs as the initiating user (access re-checked at run time), and is recorded as a step. There are no L2/L3 tools, so agents cannot change or delete existing records. |
| F8 | **Duplicate guard** | The same user, capability and input while one is still queued or running returns the existing execution instead of a second one. A partial unique index enforces this. |
| F9 | **API** | `GET /ai/agents`, `GET /ai/agents/{key}`, `PATCH /ai/agents/{key}`, `POST /ai/agents/{key}/run`, `GET /ai/executions`, `GET /ai/executions/{id}`, `POST /ai/executions/{id}/cancel`. The five existing routes keep their paths and now return `202` with the execution. |
| F10 | **Frontend** | The existing AI buttons start the execution and follow it until it finishes, with the same dialogs and results. They also say the work can take 1–2 minutes and continues if the user leaves. New page `/ai`: **Agents** tab (catalogue, search, category filter, details; admins can enable, disable or pin) and **Tasks** tab (my runs, all runs for managers, status, steps, cancel). |
| F11 | **Remove the Phase 0 stopgap** | The long nginx, browser and server timeouts for the five routes go. The per-call model limit is now a worker setting. |

## Rules

- **Permissions.**
  - New codes: `ai.agent.run`, granted to every existing role (the assistant needed no permission before, and each capability still checks its own permissions); and `ai.agent.manage`, granted to every role that has `tenant.settings.manage`.
  - Every run checks: AI on for the tenant, agent enabled, `ai.agent.run`, the capability's own permissions (the same ones the old routes needed, with project role overrides), project access to the target, and the plan's AI quota.
  - The checks run when the run is created and again in the worker before any tool acts.
- **Visibility.** Users see their own executions. Holders of `ai.agent.manage` see every execution in the organization. Row-level security keeps tenants apart.
- **Untrusted content.** Documents and records are delimited as data in every prompt (shared layer). Safety comes from the tool levels, not the prompt.
- **Labels.** Results stay suggestions or drafts, exactly as before. Root cause is labelled "possible cause".
- **Audit.** Audit events for execution created, finished (with status) and cancelled, and for agent settings changed. Tool actions keep their existing audit events (for example, test case created).
- **Retention.** Steps and results older than `AI_EXECUTION_RETENTION_DAYS` (default 90) are purged by the worker.

## Acceptance tests (automated)

- **Registry:** files sync to versions, hashes are stable, a changed file creates a new version, an old version is still readable, and the app role cannot update a version.
- **Lifecycle:** queued → running → completed, with steps recorded. Also covered: failure, partially_completed, cancel while queued, cancel while running (takes effect at the next step), time limit, and expiry of old queued runs.
- **Gateway:** malformed output and an unavailable model each retry once, then fail cleanly. Usage is recorded on success and failure.
- **Permissions:** no `ai.agent.run`, a missing capability permission, no project access, AI off, agent disabled and quota used up are each refused. Another tenant's execution is invisible. Non-managers cannot see others' runs.
- **Duplicate guard:** the same request twice gives one execution.
- **The five features, end to end (fake provider, job run inline):** same results as before. Generated cases are drafts linked to the requirement; review and change impact change nothing.
- **Prompt injection:** content inside a record cannot reach a tool the capability does not declare.
- **Audit events** are created.
- **Route-permission guard and tenant export completeness** are updated.
- **Frontend:** the follow-until-done helper (completed, failed, cancelled), the Agents and Tasks tabs, and the existing AI dialogs.

## Not in Phase 1

- Knowledge base, documents and the rule engine (Phase 2).
- New agents and capabilities (Phases 3–5).
- L2 approvals (Phase 5).
- Analytics (Phase 6).
