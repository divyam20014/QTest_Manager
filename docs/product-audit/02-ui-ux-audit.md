# 02 · UI/UX audit (first-time-user lens)

**Stage 1 audit, read-only. Findings come from reading page code, not from watching the app run; nothing was tested with a Tester or Manager role or with a screen reader.** Severity: P0 critical, P1 major usability, P2 important, P3 polish.

## 0. Where the product already is
Earlier audits (`docs/UI_UX_AUDIT_REPORT.md`, 39 issues UX-001..039) are all marked fixed: one PageHeader, shared status tones, confirmations on destructive actions, 24/44px targets, grouped navigation, one Test Cases list, one Test Runs list, Settings in five tabs, column picker, saved Views. Also already done and **not to be re-proposed**: optional-details disclosure on the project form, collapsible sections on the test case and defect forms, dashboard checklist/skeletons/empty states, requirements folded into Tasks.

What no earlier audit addressed is **whole-product coherence**: the same job is done by several parallel surfaces, and the earlier audits only drove the Admin role. That is the focus here.

## 1. The core finding: it still feels like several tools
| Symptom | Evidence |
|---|---|
| Two "test case" places with unclear difference | Sidebar "Test Cases" → `/test-repository` (per-project cases across projects); sidebar "Repository" → `/repository` (organisation library, 10 tabs). Only small text links connect them. Shortcut `g r` labelled "Test repository" opens `/repository`. |
| Four vocabularies for "a set of tests to run" | Suites & plans (Planning), Repository "Test Suites", Test Runs, Repository "Allocation". No visible map. |
| Five dashboard-like surfaces | Dashboard (`/`), Manage Dashboards, Reporting, Metrics definitions, Project Overview |
| One entity, several create surfaces | Test case: quick dialog (7 required fields), full page (~28 inputs), Repository dialog. Defect: full page (6 sections, ~25 fields), console quick dialog, pop-up route. Allocation: wizard plus stacked dialogs. |
| Three import wizards | `components/import/ImportWizard` (4 steps), `RepositoryImportWizard` (3 steps), `MappedImportFlow` |
| Project context is lost | Project "Defects" and "Reports" tabs navigate to `/defects?projectId=` and `/reporting?project=`, re-adding the header; no global current project |
| Terminology drift | Ignore / N/A / Ignored; Bug ID vs Defect; Component vs Module; Reports vs Reporting vs Analytics; "Layout" page at `/admin/workspace` |

## 2. Screen-by-screen

### Login / Signup / first run
- **P2** Login hides the password behind a "Continue" step (`Login.tsx:202`), two clicks for the 95% single-organisation case and awkward for password managers. Show email and password together; add organisation picker or MFA only when needed.
- **P1** Signup has five fields; the optional *Insurance Domain* with long helper text sits before the person's own details (`Signup.tsx:97-160`) and only pre-selects a domain on new projects. Move to the first-run checklist or Settings.
- **P2** After signup the Dashboard is a wall of zeros with a dismissible checklist above it. While the checklist is incomplete show one "Create your first project" hero instead of KPIs.
- **P3** Card title "Q-Vera" repeats the brand; title should be "Sign in". Checklist dismissal lives in localStorage (lost per browser).

### Dashboard (`Dashboard.tsx`)
Good: one primary CTA, four KPIs, every block has skeleton/error/empty states.
- **P2** "Needs attention" is defects-only and overlaps My Work; make it role-aware (due run cases, pending reviews).
- **P3** "Recent activity" links to admin-only Audit Logs; hide for others. Activity text uses raw entity names.

### Projects
- **P2** New Project dialog has ~11 fields. Up front: Name, Domain, Copy-from. Default priority/status.
- **P3** Manager name and "linked manager account" are two fields for one concept. Cost-per-scan: one column holds three numbers (cases/runs/defects).
- **P1** Overview has 14 widget types by default (`widgets.tsx`), most empty for a new project. Default to ~6 that answer "is this project healthy?"; offer the rest as an opt-in gallery in the existing Customise panel.
- **P2** Eight project tabs; Defects/Reports leave the project context; Planning tab routes to `/test-plans`.

### Tasks
- **P1** A six-way toggle mixes layouts (Hierarchy, Flat, Board) with different entities (Backlog, Sprints, Requirements). Split into layout switch and entity tabs.
- **P1** Task dialog ~13 fields in a modal, only Title required. Show Title, Description, Assignee, Due; rest behind "More details".
- **P2** Hand-rolled Previous/Next instead of the shared pagination; no row drawer though Defects/Runs/Projects have one; detail page has 7 tabs and a Description card repeating Overview.
- **P3** Agile jargon (Backlog, Hierarchy) without hints.

### Test cases
- **P1** The list has ~10 controls; the "More" menu mixes Quick add, Import, legacy CSV export, Modules, Templates, Shared steps. Promote Import; group the library items; remove the legacy export.
- **P2** "All / Assigned to me" toggle, status tabs and the filter popover duplicate the same filters.
- **P1** Three create surfaces with different required fields; "Quick add" requires seven fields. One "Draft" schema: title only; the rest is required at Submit for Review.
- **P2** Primary button is "Save as Draft", secondary "Save & Submit for Review"; the read-only ID field shows on create; requirement reference is free text although Requirements exist.

### Repository
- **P1** Up to ten tabs (Overview, My Repository, Suites, Approvals, Allocation, Workload, Global Library, Trash, Import/Export, Settings). Group: Library · Plan · Govern, or one task-led start screen.
- **P1** My Repository uses a hand-built filter bar with fixed widths, no chips/Views/column picker, unlike Test Cases.
- **P1** Allocation screens stack up to four modal layers (`AllocationsTab.tsx`); make an allocation a page or drawer.
- **P2** "Approve everything in view" sits next to Export; the wizard asks five inputs where two would do; two loading states are bare text with no skeleton and no error state.

### Execution
- **P1** Run detail shows up to seven same-looking actions (Edit, Add Cases, Pause, Rerun failed, Reopen, Finish, Delete). One state-driven primary action, the rest in "More", red Delete.
- **P1** Console: verdict is `ignore` in code, "N/A" on the button, "Ignored" in summaries. Pick one word.
- **P1** One-key P/F/I verdicts have **no visible undo**. Add a five-second "Marked Pass · Undo" toast.
- **P2** The right rail shows 6+ context rows mid-run; collapse by default. A third defect-create form lives here.
- Good: keyboard flow disabled while typing; clear Finish/Reopen consequence text.

### Defects
- **P1** ~25 fields in six sections; Reporter and Date Reported are read-only yet on the form.
- **P2** About 14 filters and an over-specified Export submenu (formats × field sets). "Bug ID" vs "Defect"; "Component/Module".
- **P3** Status change is a dialog rather than inline; Linked Cases, Retests and Traceability tabs overlap.

### My Work
Best first-time tester landing page in the product. **P2** The default home is still the Dashboard for every role; make My Work the default for the Tester role. **P3** Card inside card.

### Reporting
- **P1** The builder exposes filter/operator/group-by/sort/column order on the same page as presets. Lead with presets ("Release readiness", "Run summary", "Defects by severity"); "Build your own" behind Advanced.
- **P2** Five report entry points (Execution, Defects, Quality, Compliance, Builder) and no "which report do I need?".

### Requirements
**P2** Discoverable only if you know Tasks has a Requirements mode; add a project-tab/sidebar deep link. No aria attributes found in `RequirementsView.tsx`.

### Admin
- **P1** Three adjacent buttons: "New User (set password directly)", "Invite from CSV", "Invite User". Make one **Add user** menu with Invite by email as default.
- **P2** Inline text row actions do not scale; no bulk user actions.
- **P1** Permission matrix is a wide table of codes like `repository.edit`; group into plain-language areas with "copy from role".
- **P2** Settings tab names (Fields, Rules, Integrations) are not self-explanatory.

## 3. Design-system findings
| # | Sev | Finding | Fix |
|---|---|---|---|
| D1 | P1 | No rule for dialog vs page vs drawer: 55 files use `<Dialog`, 2 use `FormModal` | Dialog ≤ 5 fields, page for sectioned forms, drawer for peeking at a row |
| D2 | P1 | Five tab-like controls (`Tabs/UrlTabs`, `FilterTabs`, `SegmentedToggle`, `ViewSwitcher`, All/Assigned toggle) | One rule; merge `ViewSwitcher` into `SegmentedToggle` |
| D3 | P2 | Six overlapping pickers (`SearchPicker`, `PickOrType`, `TaskPicker`, `Combobox`, `MultiCombobox`, defect `pickers`) | One async entity picker |
| D4 | P2 | `size="sm"` used 282× and is the real default; headers mix sizes; destructive variant used 6× while deletes are outline buttons | Make one size the default; tint delete red |
| D5 | P2 | Pagination: numbered, Load more, hand-rolled | Documented decision, but Tasks breaks it |
| D6 | P2 | Skeletons on some screens, bare "Loading…" on others | Standard loading block |
| D7 | P3 | Raw `<table>` in Roles matrix and print view; column picker/Views missing on Repository, Users, Roles, Audit | Wire or hide consistently |
| D8 | P3 | Glossary needed: Allocation, Allocation group, Quarantine, Global Library, Repository version, Traceability matrix, Shared steps, Run case | Tooltips + glossary page |
| D9 | P3 | Accessibility flags: fixed widths (`w-64/w-40/w-36`), `min-w-[7rem]` matrix columns, arrow-key support on custom steppers unchecked | Check with a screen reader in Stage 3 |
Good: lucide icons used consistently; `useConfirm` everywhere (none use `window.confirm`); dialogs trap focus.

## 4. Top ten simplifications (benefit ÷ risk)
1. Dialog/page/drawer rule, applied to new work and the worst offenders.
2. One test-case schema: Draft needs a title only.
3. Repository: three tab groups; My Repository onto the standard list toolbar.
4. Run detail: one state-based primary action; red Delete.
5. One word for N/A; Undo toast after one-key verdicts.
6. Users: one "Add user" menu.
7. Tasks: layout switch vs entity tabs; four-field quick add.
8. Project overview: six default widgets.
9. Signup without Insurance Domain; Login with email and password together.
10. Reports led by presets; grouped permission matrix.

## 5. Not verified
Visual density, responsive behaviour, real-data behaviour, Tester/Manager role views, screen-reader behaviour. Line numbers are from a single pass.
