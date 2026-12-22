# 03 · Navigation and information-architecture audit

**Stage 1, read-only.** Source: `App.tsx`, `SidebarNav.tsx`, `lib/navRegistry.ts`, `MobileNav.tsx`, `TopBar.tsx`, `CommandPalette.tsx`, `lib/projectNav.ts`, `lib/quickCreate.ts`, `lib/breadcrumbs.ts`, `lib/pageTitle.ts`. Proposals here change **where things are reached from and what they are called**; no feature is removed and no URL stops working (old paths stay as redirects).

## 1. Existing structure

### Sidebar (9 entries, 6 groups)
| Group | Entries |
|---|---|
| Overview | Dashboard · My Work |
| Project Management | Projects |
| Test Management | **Test Cases** (`/test-repository`) · **Repository** (`/repository`) · Test Runs |
| Defect Management | Defects |
| Reports & Analytics | Reports (submenu: Execution, Defects, Quality, Compliance, Report builder) |
| Administration | Admin (submenu: one per admin page) |

Footer: User Guide, Profile. Below: Favourites and Recent (localStorage only, not synced between browsers). Order/hiding is tenant-wide (Admin → Layout) and applies only inside a group.

### Project area
Header (name, switcher, status, priority, owner, progress, Activity, Settings) + 8 tabs: Overview · Tasks · Test Cases · Test Runs · Defects · Planning · Team · Reports. Tasks/Planning/Team can be hidden per project. Defects and Reports tabs leave the project route.

### Other surfaces
Top bar (breadcrumbs, search/palette, `+ New`, bell, user menu); command palette; mobile bottom bar with four tabs and a "More" sheet; `?` shortcuts and `g`+letter jumps.

## 2. Problems

| # | Sev | Problem | Evidence |
|---|---|---|---|
| N1 | P1 | **Two entries both mean "test cases."** "Test Cases" is the cross-project list of project cases; "Repository" is the organisation library with its own approvals, suites, allocation and global library. A newcomer cannot guess which holds "my tests". | `navRegistry.ts`; `RepositoryPage.tsx:33`; `shortcuts.ts:14` (`g r` "Test repository" → `/repository`) |
| N2 | P1 | **No project context in the shell.** The sidebar has no project switcher; Test Cases, Test Runs, Defects, Reports all work "across projects" unless a query parameter is present, so "which project am I in?" differs per page. | `TopBar`, `ProjectScoped` |
| N3 | P1 | **Hidden sub-products.** Sprints, Backlog and Requirements exist only as `?view=` modes of Tasks. Releases, Milestones, Workload, Suites and Plans sit under a tab called Planning whose URL is `test-plans`. Traceability matrix is a header button on Tasks. | `TasksList.tsx:362-375`, `ProjectPlanning.tsx:46` |
| N4 | P2 | **Orphans and near-orphans.** `/metrics` has one text link; `/dashboards` only via "Customise"; `/platform-admin` only via Login footer; keyboard shortcuts have no visible entry; Admin submenu is collapsed by default. | `Dashboards.tsx:202`, `Login.tsx:347` |
| N5 | P2 | **Quick create is incomplete and misrouted.** No New task / suite / sprint / release. "New test case" opens the cross-project list, not the project the user is working in. | `lib/quickCreate.ts` |
| N6 | P2 | **Mobile hides primary modules.** Test Cases, Repository, Test Runs, Reports and Admin exist only in "More"; the notification badge is on More while defect and My Work badges are elsewhere. | `MobileNav.tsx:60-65` |
| N7 | P2 | **Same page, different chrome.** Project test cases = `/projects/:id/test-cases` = `/test-repository?projectId=`; Defects and Reports likewise. | `App.tsx` |
| N8 | P2 | **Inconsistent names.** Reports / Reporting / Analytics; Layout vs `/admin/workspace`; Admin "Settings" at `/settings`; "Manage" breadcrumb for `/dashboards`; Test Run vs Test Run Detail; `/admin/roles` and `/admin/access-rules` share one title. | `pageTitle.ts`, `breadcrumbs.ts` |
| N9 | P2 | **Five dashboard-like destinations**: Dashboard, Manage Dashboards, Reports, Metrics, Project Overview. | see 02 |
| N10 | P3 | Page headings are not uniform: Reports puts tabs above the header; Repository puts the h1 in the tab row; only Overview uses the project name as h1. | |
| N11 | P3 | Global search covers cases, defects, requirements, tasks; not runs (separate call), releases or repository cases. Palette cannot reach Dashboards, Metrics, Sprints, Backlog, Planning, Traceability or Team. | `CommandPalette.tsx`, `search_service.py:56-114` |
| N12 | P3 | Favourites/Recents are per browser. | `RecordPin.tsx` |

## 3. Proposed structure (one product, one lifecycle)

Principle: the sidebar mirrors the quality lifecycle a first-time user already understands, and **the project is the spine**.

```
HOME
  Home (Dashboard)          ← default for admins/managers
  My Work                   ← default for testers
WORK  (in the selected project; project switcher at the top of the sidebar)
  Plan         Tasks · Sprints · Requirements · Releases & milestones
  Design       Test cases · Suites · Library (the Repository)
  Run          Test runs · Executions · Allocations
  Fix          Defects
  Report       Overview · Reports · Traceability
LIBRARY  (organisation level)
  Test Library (was "Repository")   — My library · Global · Approvals
ADMIN
  People & access · Configuration · Compliance
```

### Concrete, low-risk changes (nothing removed)
| # | Change | Addresses |
|---|---|---|
| P-N1 | Keep sidebar **"Test Cases"**, rename **"Repository" → "Test Library"** with a one-line subtitle ("Reusable, approved tests shared across projects"); fix `g r` label; add a "Where are my tests?" explainer to both pages | N1 |
| P-N2 | Add a **project switcher at the top of the sidebar** (reuse `ProjectSwitcher`); remember the last project; list pages default to it with an "All projects" option | N2, N7 |
| P-N3 | Promote **Sprints, Backlog, Requirements** to sub-tabs of a renamed **Plan** tab (Tasks becomes "Work items"); rename `test-plans` tab to match; move Releases/Milestones under Plan; keep Suites/Plans under **Test Cases**. Old URLs keep redirecting | N3, F18 |
| P-N4 | Add Dashboards, Metrics, Traceability, Planning, Team to the palette; link Metrics from Reports; visible "Keyboard shortcuts" item in the user menu | N4, N11 |
| P-N5 | Quick create becomes context-aware (inside a project: New task, test case, run, defect, requirement, suite, release) | N5 |
| P-N6 | Mobile bottom bar: Home, My Work, Projects, Runs, More; badges on the items they belong to | N6 |
| P-N7 | Use one term: **Reports** (title, breadcrumb, tabs); rename "Layout" → "Navigation & layout"; consistent `Admin › X` titles | N8 |
| P-N8 | Role-based landing: Tester → My Work, others → Dashboard | 02 |
| P-N9 | Sync Favourites/Recents to the server (per user) | N12 |

### Why not a bigger rebuild
A full re-grouping (the diagram above, with Plan/Design/Run/Fix/Report as top-level sidebar sections) is the target end state but needs the project switcher (P-N2) first; doing it in one step would break muscle memory for existing users. Roadmap sequences it as a second wave behind a "new navigation" tenant setting.

## 4. Role-based menu visibility (verified behaviour)
Visibility uses the same `canAccessPath` as the route gate, so a hidden entry can never be reached by URL either. Testers without edit rights see only "My Repository" inside Repository. Core entries (Dashboard, Projects, My Work, Admin) can be reordered but never hidden. **Not verified:** palette contents per role (depends on `/search` permissions).

## 5. Acceptance checks for Stage 2
- Every route in doc 01 still resolves (redirect test over the full path list).
- Every sidebar/palette entry a role could reach before is still reachable.
- No page changes meaning without a visible label change.
