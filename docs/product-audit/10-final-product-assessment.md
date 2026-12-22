# 10 · Product assessment (Stage 1, pre-implementation)

This is the assessment **before** any change. It will be updated at the end of Stage 3 with before/after evidence.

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
