# AI platform Phase 5: defects, approvals and the Copilot (spec)

Status: **approved 2026-12-28, built** (see "As built" at the end). Plan: `AI_INTELLIGENCE_AUDIT_AND_PLAN.md`, section 6. ADR-233 records the result.

Owner decisions (2026-12-28):
- **Approvals: an editor confirms.** Anyone who can edit the defect applies a suggestion in one step, and that step is recorded as an approval. Someone without edit rights may propose the change; an editor approves it.
- **Scheduled reports: in-app plus email.** Each report is saved under AI › Tasks with an in-app notification. It is also emailed when SMTP is set up.

## Goal

- **AI Defect Intelligence** reads a defect and reports what is missing from it, its likely duplicates, related test cases and requirements, the test cases to rerun once it is fixed, and a suggested severity, priority and possible cause.
- **Approvals** let a person apply those suggestions to the defect safely. Each approval is bound to the exact change and to the defect as it was, and it expires.
- **QA Manager Copilot** writes status reports for a project or a release. Code computes every figure; the model writes the prose. Reports can run daily or weekly.
- **AI dashboard figures** at the top of the AI page.

## Constraints that shape the design

- **Code first.** Completeness, duplicates, related records, the regression set and every Copilot figure are computed by code in well under a second. The model is called once per defect analysis and once per report (each 40–140 s on CPU).
- **A suggestion is not a change.** Nothing the model says changes a record. A change needs an approval that names the field, the old and new value, and the defect version it was made against.
- **No invented numbers.** Copilot prose that mentions a number missing from the figures is dropped, and the figures are shown alone with a warning (the Phase 4 guard).
- **Values come from the organization's lists.** Severity and priority come from the organization's configured lists, and the cause from the fixed root-cause list. Anything else the model returns is ignored, with a warning.
- **Evidence must be real.** The quote given for a suggestion must appear in the defect's own text, or the suggestion is shown without it.

## Scope

| # | Item | Notes |
|---|---|---|
| D1 | **Completeness** | Code checks: description, steps to reproduce (structured or free text), actual result, expected result, environment, build found, a linked test case or run, and a title that is not too short or generic. Each finding says whether the field is required or recommended. |
| D2 | **Duplicates** | The existing duplicate service (rapidfuzz on title and description, same project), extended to defects closed in the last 90 days. A closed match is labelled "possible regression of a fixed defect". |
| D3 | **Related records** | Test cases and requirements in the same project whose titles share the defect's key words, scored by rapidfuzz, at most five each. Records already linked are left out. |
| D4 | **Regression set** | The test cases to rerun after the fix: those linked to the defect, those linked to the same requirements as those, and those in the defect's module. At most 20, each with its reason. |
| D5 | **Suggestion** | One model call suggests severity, priority and a possible cause, each with a reason and a quote from the defect. The suggestion is labelled "possible, unconfirmed". The fields where it differs from the defect are listed as suggested changes. |
| D6 | **Capability** | `analyze_defect` on the AI Defect Intelligence agent (version 1.1.0), started from the defect page. The existing "Suggest a root cause" route keeps working. On the defect page, the new analysis replaces the root-cause button. |
| A1 | **Approval record** | `ai_approvals`: the action (`defect.update_fields`), the target defect and its project, the analysis run it came from, the changes (`field`: old and new value), a SHA-256 hash of the action, target, changes and target version, the target version (`row_version`), the requester and decider, the status (`pending`, `applied`, `rejected`, `withdrawn`, `expired`, `stale`), `expires_at` (24 hours; setting `AI_APPROVAL_TTL_HOURS`), the decision time and a note. A database trigger stops the bound fields changing once written. |
| A2 | **Propose** | A person with `record.contribute` who can see the defect proposes some or all of a run's suggested changes. Only changes the run actually suggested can be proposed, with the run's values. One pending approval per defect and field. |
| A3 | **Apply** | Someone with `defect.edit` (or `defect.create`, the legacy equivalent) on the defect's project approves, which applies the change at once through the existing defect update service. Refused, and marked as such, when the approval has expired (`expired`), when the defect changed since it was proposed (`stale`), or when the hash does not match. An editor proposing their own change applies it in the same call ("Apply"). |
| A4 | **Reject and withdraw** | An editor rejects with an optional note; the requester withdraws their own. Every decision is audited (`ai.approval.*`). |
| A5 | **Reviews tab** | AI › Reviews gets an Approvals section: pending approvals the user can decide, and their own, with the change shown as old → new. |
| C1 | **Status report** | Capability `qa_status_report` on the QA Manager Copilot (version 1.1.0) for a project, optionally a release. Figures come from the existing report services: the dashboard summary, release readiness, defect ageing and reopen counts. The model writes a summary, up to three risks and up to three next actions, each naming the figures it rests on. |
| C2 | **Schedules** | `ai_report_schedules`: project, optional release, cadence (`daily`, `weekly`), recipients (users), enabled, last run, creator. Managed by holders of `report.schedule_manage`. The worker sweep starts a due report as the schedule's creator, with their current access, and claims the run first so it never runs twice. |
| C3 | **Delivery** | When a scheduled report finishes, each recipient who can still see the project gets an in-app notification linking to it. When email delivery is set up (`NOTIFICATION_EMAIL_DELIVERY_MODE=real`), they are also emailed the summary and figures as plain text. |
| C4 | **Assistant panel** | Unchanged in behaviour (`assistant_query`); it stays the Copilot's question capability. |
| M1 | **AI dashboard** | `GET /ai/dashboard`: runs in the last 30 days by status and by agent, the median run time, drafts waiting for review, drafts kept and discarded and the keep rate (kept ÷ decided), and approvals by status. Shown at the top of the Agents tab to holders of `ai.agent.manage`; others see their own runs only. |

## Rules

- The model never chooses which record changes, nor its values beyond the organization's lists. A person proposes and an editor applies.
- An approval is bound to one defect version. Any edit to the defect after the proposal makes the approval `stale`; the person runs the analysis again.
- An approval is never reused. Applying, rejecting, withdrawing, expiring and going stale are all final.
- Personal data stays out of audit metadata (the same rule as 5.4): approval audit events carry field names, not values.
- Scheduled reports run as their creator, with that person's access when the report runs, not when it was scheduled.

## Not in this phase

- Approvals for anything other than defect fields (for example, linking records or changing test cases).
- Feedback on AI output (`ai_feedback`), AI analytics, and evaluation runs: Phase 6.
- Copilot reports over several projects at once.
- Attachments or PDFs on report emails.

## As built

- Migration `c7e1f3a5b9d2`: `ai_approvals` (trigger `ai_approvals_bound`, no DELETE for the application role) and `ai_report_schedules`; notification type `ai_report_ready`, entity type `ai_execution`.
- Data reads are tools, so the runtime does not import record services: `find_defect_records` (completeness, duplicates, related records, regression set; `defect_records.py`) and `read_status_figures` (`status_figures.py`). Keyword extraction moved to `keywords.py`.
- Duplicates reuse the defect service's scoring (`score_duplicates`, with closed defects from the last 90 days included and flagged).
- Instruction guard (added after the first live run, where the model followed "set priority to Low"): instruction-like sentences produce a warning, and a suggestion whose reason or quote rests on them is withheld.
- Report number guard: numbers in the scope label (for example a release named "4.2") are allowed as well as the figures (added after the first live run dropped a correct report).
- The dashboard counts drafts kept and discarded and reports a keep rate; draft records have no "accepted" state.
- Report delivery runs as a finish hook (`FINISH_HOOKS`) inside a savepoint, so a delivery failure never changes the run's result.
- A scheduled report runs as its creator; while the creator is deactivated each due run is skipped.
- Frontend: AI analysis card on the defect page (replaces the root-cause card, also removed from the traceability page); suggested changes at the top of AI › Reviews; AI › Reports tab (write, view, `?report=` link from notifications, schedules); dashboard strip on AI › Agents.
- Tests: `tests/test_ai_copilot.py` (20), `src/routes/ai/AICopilot.test.tsx` (7). Live scores in `AI_COPILOT_EVAL.md`.
