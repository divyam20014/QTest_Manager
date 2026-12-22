# 04 · Functional and workflow audit

**Stage 1, read-only.** Traces were done in code (routes → components → backend services); nothing was run. Findings that rest on "not found in a search" are marked *absence* and must be re-checked before acting. Severity: P0 critical security/data integrity, P1 major, P2 important, P3 polish. **No P0 functional or data-integrity issue was found.** Spot-verified during synthesis: F3 (picker fetches only 100 cases, `NewTestRunDialog.tsx:62`) and the release-readiness open-status filter (`release_service.py:205`).

## 1. Verdict
The central loop **fail a step → prefilled defect → fix → retest → close** is well built and genuinely connected. The seams are at the edges: set-up, selecting cases for a run, release gates, and links that look structured but are free text. The product reads as separate tools mainly because *scope* (project / organisation / repository) changes from page to page, and because several concepts overlap.

Strengths to protect: failed-step → defect dialog (`ExecutionConsole.tsx:187-203`); retest runs linked to the defect (`defect_retest_service.py`); defect Traceability card (project, case+version, run, failed step); task page rolls up requirements/cases/defects/runs; maker-checker on case approval and defect verification; My Work.

## 2. Journey traces

**A · Project set-up (≈10 screens to a first executing user).** New project (name only required) → dialog closes with a toast, *no navigation into the project* (`ProjectsList.tsx:230-236`) → find it in the list → Team tab (one member at a time or snapshot-add a team) → Settings/Environments/Planning. Invited users arrive with no project or team (invite carries email, name and one of three roles only), so first-run for a second user is an empty project list. Signup seeds a sample project with three **draft** cases, but runs accept only approved cases, and the checklist never mentions approval.

**B · Requirement → run → result → defect → retest → report.**
Requirement must live in a task (`requirement.task_id` NOT NULL; a hidden "Unassigned requirements" task is created) → test case (author cannot approve own case; admin exempt) → link to requirement only from either detail page → organise via modules, suites, plans (project) or domain/product/module and repo suites (repository) → New Run with flat 100-case checkbox list → console → fail forces actual result and opens prefilled defect (title, severity, priority, description, expected, actual, environment required) → Assign → In Progress → Fixed → "Start retest" → run retest → return to defect and click "Retest passed: Close" (manual confirmation) → reports.

**C · Defect lifecycle.** New → Assigned → In Progress → Fixed → Retest → Closed, plus Reopened, Rejected, Deferred (11 values incl. legacy Open/Verified, `field_standards.py:121-150`). Comments/attachments on detail. Links to task, test case, run case; **no requirement link**.

**D · Reporting.** Eight entry points: Dashboard, Manage Dashboards, Project Overview, Reports (Execution/Defects/Quality), Report builder, Compliance print, Release readiness, Repository analytics, Metrics.

## 3. Traceability matrix
| From → To | Status |
|---|---|
| Test case → requirement, runs, defects | Yes |
| Test case → source repository case | **No** (`source_repo_case_id` stored, never exposed) |
| Defect → case, run, failed step, task | Yes |
| Defect → requirement | **No** |
| Defect → release | Weak (see F5/F6) |
| Requirement → test cases | Yes (with review flag) |
| Requirement → results, defects | Only in the matrix, not on its page |
| Run → defects | Yes |
| Run → originating allocation | Not shown on run page |
| Project → health | Manual status only |

## 4. Findings

### P1
| ID | Finding | Fix | Risk |
|---|---|---|---|
| F1 | **Project-scoped roles are enforced by the API but ignored by the UI.** Buttons use tenant-level `hasPermission` / `isManagerOrAbove` (`auth.ts:32`, `TestRunDetail.tsx:199`, `ProjectPlanning.tsx:44`, `ProjectTeam.tsx:58`); a tester made Manager on one project sees no manage buttons, a downgraded manager sees buttons that 403. `isManagerOrAbove` also hides *Create project* from a custom role holding `project.create` (`ProjectsList.tsx:242` vs `api/projects.py:64`). | Return caller's effective project permissions from the project endpoint; gate on them | Medium (many call sites; server enforcement stays) |
| F2 | **"Linked manager account" does not give access.** Helper text says the manager "can sign in and see the project" (`ProjectForm.tsx:177`), but the service only validates the user (`project_service.py:269`); no `ProjectMember` row is added. Free-text `manager_name` duplicates it. | Auto-add as member, derive name; or fix the text | Low |
| F3 | **Run creation from the case list is a dead end and the picker is capped.** No "create run / add to suite" in the case bulk bar (`TestCaseBulkBar.tsx:155-185`). New-run and Add-cases pickers fetch `page_size: 100`, then filter approved client-side, with no search, module, suite or select-all (`NewTestRunDialog.tsx:62`, `TestRunDetail.tsx:652`). Beyond 100 cases, approved cases silently cannot be picked. | Selection → run/suite; searchable paged picker | Low–Medium |
| F4 | **Project health is not computed.** `Project.status` is manual; nothing derives it from pass rate, overdue work, open critical defects or milestones, so list status can contradict the Overview widgets. | Computed health signal beside manual status | Medium (product decision) |
| F5 | **Release readiness can pass wrongly.** Counts defects only if `target_release_id`/`fixed_in_release_id` is set (`release_service.py:60-136`), omitting defects from the release's own runs/tasks; only `OPEN_DEFECT_STATUSES` block (`:205`), so *Fixed-unverified* and *Deferred* stop blocking. | Include run/task-linked defects; show "awaiting verification" | Medium (changes sign-off numbers; announce) |
| F6 | **Release/fix version stored three ways.** Form "Fix Version / Target Milestone" saves free text (`Section5.tsx:41-48`); structured `target_release_id` is set only on the detail Fix card; readiness reads only the structured field. | Form writes `target_release_id` | Low |
| F7 | **Repository→project lineage invisible.** Allocation copies cases and stores `source_repo_case_id` (`allocation_service.py:471`) but no schema/UI exposes it; runs from an allocation are not labelled. | "From repository" chip, link, drift flag | Low |
| F8 | **Run-from-suite is half-wired.** Creates "Run from suite <timestamp>" with only a toast (`ProjectPlanning.tsx:147-150`); request has no environment/build/release/due date, so creation fails where tenant requires run context (`execution_service.py:372`); suite picker lists non-approved cases and one draft fails the run (`:267-272`); suite membership cannot be edited. | Open the New Run dialog prefilled; skip/warn on ineligible | Low |
| F9 | **Invited users arrive with nothing**; checklist sends testers to an empty `/test-repository` (`onboarding_service.py:78`). | Invite with projects/team; "not on any project yet" state | Low–Medium |
| F10 | **"Requirement / User Story ID" on test cases is dead text** (`TestCaseFormPage.tsx:391-397`, `import_columns.py:60`) never resolved to a real requirement. | Resolve by display ID on save/import, or remove | Medium (data) |
| F11 | **Defects have no requirement dimension** (`Traceability.tsx:15-40`). | Derive via linked case; show both ways | Low |
| F12 | **Scheduled delivery is narrow and hidden**: only the Compliance PDF (`report_schedule_service.py:53`), configured in Admin → Settings → Integrations; monthly = 30 days; no time/timezone; failures retry every sweep with no UI state. | "Schedule" on saved reports/dashboards; show last error | Medium |

### P2
| ID | Finding |
|---|---|
| F13 | Test run detail has no export/summary action (*absence*). |
| F14 | Retest outcome needs a manual round trip to the defect; add a console banner. Keep the confirm (maker-checker). |
| F15 | No notification when a defect is set to **Fixed**; the tester hears only after Retest (`defect_service.py:1710-1730`). |
| F16 | Notification types limited to defect/test-case/review/allocation/run (`models/notification.py:27-35`); none for tasks, sprints, releases, milestones. |
| F17 | **Overlapping concepts:** folders (TestModule vs repo domain/product/module); suites (flat vs versioned RepoSuite); approvals (project vs ApprovalWorkflow); run groupers (plan, release, allocation); workload (two tabs); three case lists. Merging is high-risk; document the model in-product and unify UX where cheap. |
| F18 | Planning is split: Sprints/Backlog under Tasks; Milestones/Releases/Suites/Plans/Workload under "Planning" (`test-plans`); calendar only in Test Runs; no global Tasks page. |
| F19 | Release "covered requirement" means *any link exists*, ignoring case status/result (`release_service.py:186-193`). |
| F20 | Two readiness computations (`release_service.figures` vs `reporting_service.get_release_readiness`) can disagree. |
| F21 | Task can reach Done with uncovered requirements, failing tests or open defects; only open sub-tasks block. Consider a configurable warning. |
| F22 | Custom fields only on test case/defect/requirement (DB constraint); saved views for six lists but **not Tasks**; templates are a static insurance set with no user-saved templates. |
| F23 | Duplicate import/export paths: `csv_import`, `import_export`, `repository_io`; exports in four places. Confirm legacy endpoints are unused by the UI, then deprecate. |
| F24 | Status vocabularies differ (case: draft/ready_for_review/approved/deprecated; requirement: draft/approved/retired; defect: 11 values; run case includes `ignored`; allocation: active/completed/cancelled; project: On Track/At Risk/Delayed/Completed). Shared vocabulary and tone map would help reports. |

### P3
F25 onboarding checklist inaccuracies (`_has_project` ignores the user, `_created_run` uses `executed_by`, dismissal key is per browser not per user); F26 search excludes runs/projects/releases/repository cases; F27 "Unassigned requirements" auto-task appears in task lists and counts; F28 `/metrics` orphan; F29 defect "Description" and "Actual result" overlap and are both required; F30 Overview's *New test run* goes to the list, not the dialog.

## 5. Module notes (beyond journeys)
- **Project management:** creation, team, settings sound; tabs partly hideable; Tasks/Sprints/Backlog/Requirements viable but hidden (doc 03).
- **Test management:** import/export present in three stacks; shared steps, templates, test data sets, modules present; test plans exist (project) and overlap with allocations.
- **Defects:** SLA, retests, dedupe (rapidfuzz), bulk actions present; quick dialog duplicates form fields.
- **Reporting:** broad but scattered; Compliance is the only schedulable report.
- **Administration:** audit logs, access rules, custom roles, task statuses, environments present; no bulk user actions.
- **AI:** routes/service/UI exist (`ai.py`, `AIAssistantPanel`) although project memory records the AI phase as skipped. Status unverified; any tester can spend tenant AI quota (security S5).

## 6. Not verified
Runtime behaviour; seed data for who holds `project.create` / `defect.close` (affects how often F1 bites); AI behaviour; whether `docs/KNOWN_GAPS.md` already records some of these.
