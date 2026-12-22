# 07 · Prioritised improvement roadmap

**Stage 1 deliverable. Nothing here is implemented.** Stage 2 starts only after you approve this plan (or an amended version). Each batch is small and independently reviewable: problem → change → files → tests → regression check → documented outcome. No batch removes a feature, changes a URL without a redirect, or weakens a security control. Per your standing preferences: scoped tests per batch, full suites once at the end, no commits unless you ask, docs/mirror/portal synced after each change.

Findings IDs refer to docs 02 (UX), 03 (N), 04 (F), 05 (FE/BE/IN), 06 (C/S).

## Priority legend
P0 critical security/data integrity (none found) · P1 major functional/usability · P2 important · P3 polish.
Effort: S ≤ ½ day, M ≈ 1–2 days, L ≈ 3+ days. Risk: L/M/H.

## Wave 0 — Guard rails and safe defaults (do first; small, no UX change)
| Batch | Change | Findings | Effort/Risk |
|---|---|---|---|
| 0.1 | Repair `PUBLIC_ROUTES` in the route-permission test and make it blocking, so every later batch is protected by it | C7 | S/L |
| 0.2 | Production validator: require real email mode and SMTP host; default `ENVIRONMENT` safely; `debug_code` only in development | C3, C4 | S/L |
| 0.3 | Prod compose: remove DB-owner and role passwords from `api`; keep on `migrate` | C5 | S/M (deployment test needed) |
| 0.4 | Audit events for tenant/CSV/XLSX exports | C1 | S/L |
| 0.5 | Mentions: only notify users who can see the record | C2 | S/L |
| 0.6 | SMTP certificate verification; escape PDF text; length caps (password, comment); redact invite token in logs; reject/sanitise SVG logo | C6, C8, C9, C12, S1 | M/L |
| 0.7 | Gate AI assistant by permission; dev-password startup warning | S5, IN3 | S/L |

## Wave 1 — Make the links trustworthy (P1 functional; biggest "one product" gain per effort)
| Batch | Change | Findings | Effort/Risk |
|---|---|---|---|
| 1.1 | Linked manager is added as member; one manager control | F2 | S/L |
| 1.2 | Defect form writes the structured release; text kept as fallback | F6 | S/L |
| 1.3 | Show requirements on defects (derived through linked case) and results/defects on requirements | F11 | M/L |
| 1.4 | Resolve "Requirement ID" text to a real link on save/import | F10 | M/M (data) |
| 1.5 | Searchable, paged case picker; "Create run / Add to suite" from the case bulk bar | F3 | M/L |
| 1.6 | Run-from-suite opens the prefilled New Run dialog; skip/warn on ineligible cases | F8 | M/L |
| 1.7 | After project create, go into the project and offer "Add team"; invite with projects/team | F9, F30 | M/L |
| 1.8 | Expose repository lineage ("From repository" chip, allocation on run) | F7 | S/L |
| 1.9 | Release readiness: include run/task-linked defects, "awaiting verification", count approved cases only, one computation | F5, F19, F20 | M/M (announce changed sign-off numbers) |
| 1.10 | Effective project permissions to the UI; replace `isManagerOrAbove` | F1 | L/M |
| 1.11 | Notify on Fixed; widen notification types to tasks/releases | F15, F16 | M/L (migration) |

## Wave 2 — Navigation and information architecture (doc 03)
| Batch | Change | Findings | Effort/Risk |
|---|---|---|---|
| 2.1 | Naming pass: "Repository" → "Test Library" with subtitle; Reports everywhere; "Layout" → "Navigation & layout"; `g r` label; admin titles | N1, N8 | S/L (labels only; redirects intact) |
| 2.2 | Palette/quick-create/shortcut discoverability; Metrics and Dashboards linked; mobile bar and badges | N4, N5, N6, N11 | M/L |
| 2.3 | Project switcher at the top of the sidebar; lists default to the chosen project | N2, N7 | L/M |
| 2.4 | Plan tab: Sprints, Backlog, Requirements, Releases, Milestones as visible sub-tabs; rename `test-plans` tab | N3, F18 | M/M |
| 2.5 | Role-based landing (Tester → My Work); server-synced Favourites/Recents | UX, N12 | M/L |
| 2.6 | Full lifecycle sidebar (Plan/Design/Run/Fix/Report) behind a tenant setting | doc 03 §3 | L/M (second wave only) |

## Wave 3 — Screen simplification (doc 02)
Ordered by benefit ÷ risk. All use progressive disclosure; no field removed from the data model.
| Batch | Change | Findings | Effort/Risk |
|---|---|---|---|
| 3.1 | Run detail: one state-driven primary action, "More" menu, red Delete | UX | S/L |
| 3.2 | One word for N/A across code, UI, reports; **Undo toast** after one-key verdicts | UX | M/L |
| 3.3 | Users: single "Add user" menu; row menu; bulk actions | UX | M/L |
| 3.4 | Test case: Draft requires a title only; one schema for quick add, full page, Repository dialog; fix button order and ID/requirement fields | UX, F10 | L/M |
| 3.5 | Defect form: drop read-only fields from the form; simplify Export; "Defect" and "Module" wording; inline status | UX | M/L |
| 3.6 | Task dialog to four fields + More; split layout switch from entity tabs; shared pagination | UX | M/L |
| 3.7 | Project overview: six default widgets, rest opt-in; New Project with three fields up front | UX | M/L |
| 3.8 | Repository: group ten tabs into three; My Repository on the standard toolbar; allocation as drawer/page instead of stacked dialogs | UX | L/M |
| 3.9 | Signup without Insurance Domain; login email+password together; first-run hero instead of zero KPIs | UX | M/L |
| 3.10 | Reports lead with presets; builder behind Advanced; grouped permission matrix; Settings tab subtitles | UX | M/L |
| 3.11 | Design-system rules: dialog/page/drawer, tabs-vs-toggle, one picker, button size default, loading block; glossary tooltips | D1–D8 | M (rules + gradual) |

## Wave 4 — Architecture (only where the benefit is clear)
| Batch | Change | Findings | Effort/Risk |
|---|---|---|---|
| 4.1 | Raw `fetch` callers through `apiFetch` | FE2 | S/L |
| 4.2 | Split `defect_service` behind a facade (then reporting, allocation, test_case) | BE1 | L each/M |
| 4.3 | One import pipeline + one frontend wizard shell; first confirm unused legacy `csv_import` routes | BE2, FE5, F23 | L/M |
| 4.4 | Extract shared list shell from case and defect lists; split the four largest components | FE3, FE4 | L/M |
| 4.5 | Remove import cycles; make `_accessible_project_ids` public | BE4 | M/L |
| 4.6 | Pagination caps on unbounded lists; batch N+1 hot spots after measurement | BE9, BE10 | M/L |
| 4.7 | Merge `routes/testrepository` into `testcases`; delete duplicate nginx copy; Alembic filename template | FE11, IN4 | S/L |

## Wave 5 — Operations and quality gates
| Batch | Change | Findings |
|---|---|---|
| 5.1 | Metrics endpoint, pool gauges, alert rules, tenant/user in logs | BE7, BE6 |
| 5.2 | Compose hardening, `exec` for uvicorn, backup schedule | IN1, IN2, IN5 |
| 5.3 | Lint/mypy blocking subset, coverage floor, Makefile targets, dependency upgrade plan (FastAPI/Starlette) | IN6, IN7, S2, BE13 |
| 5.4 | Session token hashing and shorter idle timeout; audit PII pseudonymisation | C10, C11 |

## Explicitly out of scope
- Phases 8 (AI) and 9 (SaaS readiness) from the earlier programme stay skipped (recorded decision); the AI permission gate in 0.7 is a one-line control, not new AI work.
- No new external services, no rewrite, no data deletion, no merging of the repository and project data models (F17 is documented in-product, not re-modelled).

## Decisions I need from you before Stage 2
1. **Naming:** "Repository" → "Test Library" — acceptable? (Brand-facing label.)
2. **Navigation depth:** approve Wave 2.1–2.5 now and hold 2.6 (lifecycle sidebar) until after you have seen the project switcher?
3. **Release-readiness change (1.9)** alters sign-off numbers; fine to ship with a visible "what changed" note?
4. **Order:** start with Wave 0 + Wave 1 (recommended), or UX-first (Waves 2–3)?
5. **Database/deployment items** (0.3, 1.11, 4.7, 5.x): need a throwaway stack to verify; confirm I may use an isolated environment (never your real database).

## Per-batch definition of done
Targeted backend and frontend tests added/updated and run; route-permission and tenant-isolation tests pass; docs, `docs_content` mirror, architecture portal and ADR entry updated; entry appended to `09-change-log.md`; regression result recorded in `08-regression-test-report.md`. Full backend, frontend, type check, lint, build and a throwaway-stack e2e run once at the end of Stage 2, then Stage 3 compares the feature inventory in doc 01 against the result.
