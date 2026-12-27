# 10 · Product assessment

The first part is the assessment **before** any change (Stage 1). **After Stage 2 and 3** at the end of this document says what changed, with the evidence and what is still open.

## Where Q-Vera stands
A mature, hardened, feature-rich QA and project-management platform. Security fundamentals are strong (forced RLS, Argon2, hash-chained audit log, strict upload and header controls, route-permission guard tests); no P0 or P1 security or data-integrity finding turned up. The core loop **fail a step → prefilled defect → fix → retest → close** is genuinely joined up. Earlier UX audits (39 issues) were all fixed.

## The honest weakness: it still reads as a suite of tools
The product owner's concern is correct, and the evidence is specific:
1. **Scope changes from page to page.** "Test Cases" is cross-project, "Repository" is organisational, Defects and Reports are cross-project until a query parameter says otherwise, and there is no project switcher in the shell.
2. **One job, several surfaces.** Three test-case creation forms, three defect-creation paths, three import wizards, four ways to say "set of tests to run", five dashboard-like pages.
3. **Structured-looking links that are not.** Manager account that does not grant access, fix version stored three ways, requirement ID as plain text, repository lineage hidden, defects with no requirement.
4. **Hidden depth.** Sprints, Backlog and Requirements are modes of Tasks; Planning lives at `test-plans`; the Repository has ten tabs.
5. **First-run friction.** ~10 screens to a first executing user, invitees arrive with no project, sample cases are drafts that cannot be run until approved.
6. **A few trust gaps in numbers.** Release readiness can pass with unverified fixes or miss defects from its own runs; project health is manual.

## What is not a problem
Permissions, tenant isolation, the failed-step-to-defect flow, My Work, the execution console keyboard flow, the design-token foundation and the CI discipline. The roadmap deliberately leaves these alone.

## Recommended path
1. **Wave 0 (days):** guard rails: restore the route-permission test, fail-safe production config, DB-owner credentials out of the API container, export auditing.
2. **Wave 1 (≈2 weeks):** make links trustworthy and shorten daily paths: run-from-selection, structured release/requirement links, project-first set-up, readiness correctness.
3. **Waves 2–3:** naming, project switcher, Plan tab, then screen-by-screen simplification with progressive disclosure.
4. **Waves 4–5:** split the big services and components and unify imports once behaviour is protected by tests; metrics and hardening.

Success looks like: a new tester signs in, lands on My Work, runs a case and raises a defect without leaving the project context or learning the word "allocation"; a manager can answer "is this release ready, and why?" from one screen whose numbers match every other report; and every route and capability listed in doc 01 is still present.

## Residual risk of this assessment
Static only: no screen was observed, no role other than Admin was exercised, no test was run. Treat each finding as a hypothesis with a file reference, to be re-checked in the batch that addresses it.


## After Stage 2 and 3

Evidence for every line is in doc 09 (what changed, batch by batch), doc 08 (what was run) and doc 12 (what is still there). Nothing from document 01 was removed.

### The six weaknesses, one by one

| Weakness at Stage 1 | What changed | Still open |
|---|---|---|
| 1. Scope changes from page to page | A project switcher at the top of the sidebar (2.3); a project's own access is returned with the project and used by the UI (1.10). | Test Cases and Repository are still different spaces by design; Reports and Defects are still cross-project until a project is chosen. |
| 2. One job, several surfaces | Three test-case forms are one rule set (a draft needs only a title, 3.4); defect form and list simplified (3.5); one "+ New" list shared by the menu and the palette, now including sprint, suite and release (2.9); import preview sessions are written once (4.3b). | Three import stacks still exist behind it; the legacy CSV presets path and the repository wizard keep their own steps. |
| 3. Structured-looking links that are not | Manager linked to a project becomes a member (1.1); fix version links to a release (1.2); requirement ID on a test case becomes a real link (1.4); defects and requirements linked both ways (1.3); repository lineage visible on project copies (1.8). | Older rows keep their text values until they are edited or imported again. |
| 4. Hidden depth | Sprints, Backlog and Requirements are visible sub-tabs of **Plan** (2.4); the Tasks tab is named **Work items** (2.9); the Test Library's ten tabs are three groups (3.8); allocation opens in one drawer (3.8b). | The Library still has ten tabs, now grouped. |
| 5. First-run friction | An invite can name projects, in the form and in a CSV (1.7, 2.9); a one-screen sign-in (3.9); a first-run hero; a Tester lands on My Work (2.5). | Sample cases becoming runnable was not part of Stage 2; I did not check it again. |
| 6. Trust gaps in numbers | Release readiness counts defects found in the release's runs and unverified fixes (1.9); one word for "not applicable" everywhere (3.2). | Project health being entered by hand was not part of Stage 2; I did not check it again. |

### What was hardened without being asked for a screen

Fail-safe production config, DB-owner credentials out of the API container, export auditing (Wave 0); signals that reach the app, locked-down containers, scheduled backups, a metrics endpoint (5.1 to 5.2); blocking lint and types and a coverage floor (5.3, 5.5); hashed session tokens, a 60-minute idle window and no raw email in audit events (5.4); Starlette moved off a release with 14 advisories (5.5). `pip-audit` now reports only a Pillow CVE with no published fix.

### Honest limits

- **Browser evidence is the Playwright suite only.** A full run on a throwaway stack passed (313 of 328; the three failing files were fixed and re-run clean, see doc 08). It found three real defects in Stage 2 work (the switcher's accessible name, two favourites/recents data-loss races, a corner click on dashboard cards), all fixed. No person has clicked through the changed screens, and the run was not one uninterrupted pass after the last spec edits.
- **Some audit items were decided against or left:** AI (Phase 8) and SaaS-readiness (Phase 9) were skipped on purpose; failed-login auditing, session user-agent binding and a lock file for dependencies are open (docs 09 and 11).
- **The file size problem moved, it did not vanish.** Four services became packages, but the biggest files in the frontend and the import services are still large.
- **Success test from Stage 1** ("a new tester signs in, lands on My Work, runs a case and raises a defect without leaving the project context") has the pieces in place; it has not been walked through by a person.
