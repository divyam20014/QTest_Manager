# Q-Vera Design System

Single reference for how the signed-in Q-Vera application looks and behaves. It formalises the tokens and components that already exist (flat Swiss/Linear look since ADR-201; the tactile / embossed layer was retired) so new screens stay consistent.

- **Source of truth for tokens:** `frontend/src/index.css`
- **Shared components:** `frontend/src/components/ui/` and `frontend/src/components/table/`
- **Living catalogue (dev server only):** `http://localhost:5173/_design-system` — every section renders the real shared component, in light and dark. It is registered only when `import.meta.env.DEV` is true and is absent from production builds.
- **Guardrails:** `frontend/src/test/designSystem.test.ts` (run with `npm test`)
- **Scope:** the signed-in app. The public marketing site has its own palette in `routes/marketing/marketing.css` and is deliberately separate.

## Brand (ADR-218)

The product is **Q-Vera**, tagline "Quality you can verify." The default palette is Vera Teal (`--primary` `#0F766E` light, `#5EEAD4` dark; gradient `#0F766E → #0369A1`) and the logo mark is `frontend/src/components/BrandMark.tsx` (a Q whose bowl holds a tick). Full guide: `design-system/BRAND.md`.

## 1. Principles

1. **Tokens, not literals.** Colours, radii, type sizes and z-indexes come from tokens. No new `#rrggbb` values or Tailwind palette classes (`text-red-700`) in screens.
2. **One component per job.** Use the shared Button, Badge/StatusBadge, Dialog/ConfirmDialog, Pagination, EmptyState/ErrorState/Skeleton. Do not hand-roll a second version.
3. **Flat and calm.** 1px borders, no card shadow; only floating layers (menus, dialogs) get a shadow. The raised/embossed (tactile) layer was retired in ADR-201.
4. **State is never colour alone.** Status colours are reserved for state and always travel with text, and with an icon when using `StatusBadge`.
5. **Mobile is a layout, not a shrink.** Below `md` (768px): bottom tab bar, bottom-sheet dialogs, card rows instead of tables, 44px touch targets, 16px inputs.
6. **Both themes, always.** Every colour token has a light and a dark value. Check new UI in both.

## 2. Colour

All colours are CSS custom properties on `:root`, overridden for dark mode. Dark values live in **one** block (`:root[data-theme="dark"]`; `public/theme-init.js` always sets the attribute, OS preference included); the test suite fails if a second dark block appears or if a status/chart token lacks a dark value.

**Which theme applies, and when.** The saved choice (`localStorage` key `qtesthub:theme`, written by the theme toggle through `useThemePreference`) wins over the OS preference; with nothing saved the OS preference applies. `public/theme-init.js` sets `<html data-theme>` from that rule **before first paint**, loaded from `index.html` as a separate file because the production Content-Security-Policy is `script-src 'self'` (an inline script would be blocked). That makes the choice apply to every page, including the signed-out sign-in, sign-up, invite and Platform Admin pages; before it, only the signed-in shell applied the saved choice. The marketing site keeps its own palette and is unaffected. `themeInit.test.ts` keeps the script and the store in step; `e2e/theme-public-pages.spec.ts` checks the pages in a real browser with the OS preference set opposite to the saved choice.

| Role | Token(s) | Light | Notes |
|---|---|---|---|
| Page / text | `--background`, `--foreground` | `#f8fafc` / `#0f172a` | |
| Surfaces | `--surface`, `--surface-raised` | `#ffffff` | card; popover and dialog |
| Secondary text | `--muted-foreground` | `#475569` | 6.9:1 |
| Muted surface | `--muted` | `#f1f5f9` | table header, hover |
| Border | `--border` | `#e2e8f0` | cards, dividers |
| Control border | `--border-strong`, `--control-border` | `#74829a` | inputs, selects, checkboxes; at least 3:1 |
| Primary | `--primary` / `--primary-foreground` | `#1e40af` / `#ffffff` | brand blue is the primary action |
| Brand | `--brand`, `--brand-muted`, `--link` | `#1e40af`, `#e0e9fb`, `#1e40af` | |
| Accent | `--accent` | `#f59e0b` | rare highlight, never text |
| Destructive | `--destructive` | `#dc2626` | |
| Focus ring | `--ring` | `#1e40af` | at least 3:1 on every surface; applied as `outline` |
| Sidebar | `--sidebar-*` | follows the theme | |
| Marketing bands | `--band-*` | always dark | marketing dark sections only |

### Status colours (reserved)

Each has a foreground and a tinted background. Never reuse them as chart series colours.

| State | Tokens | Light fg on bg | Dark fg on bg |
|---|---|---|---|
| Success | `--status-good` / `-bg` | 5.45 : 1 | 8.16 : 1 |
| Warning | `--status-warning` / `-bg` | 4.58 : 1 | 7.48 : 1 |
| Error | `--status-serious` / `-bg` | 5.51 : 1 | 5.88 : 1 |
| Information | `--status-info` / `-bg` | 5.85 : 1 | 7.69 : 1 |
| Critical | `--status-critical` / `-bg` | 7.77 : 1 | 7.10 : 1 |
| Neutral | `--status-neutral` / `-bg` | 6.85 : 1 | 6.12 : 1 |

(Ratios computed from the token values; WCAG AA for text is 4.5 : 1.)

### Chart chrome

`--chart-grid`, `--chart-axis-text`, `--chart-axis-line`, `--chart-tooltip-bg`, `--chart-tooltip-border` replace the per-page `isDark ? '#…' : '#…'` ternaries in Recharts props. Series colours follow the dataviz rules (fixed order, validated palette) and are not tokens here. Colour follows the entity (a status keeps its palette slot whichever statuses exist). Charts must read the theme from `useThemePreference()` (the in-app toggle), never from `prefers-color-scheme` alone.

## 3. Typography

Font: **Inter Variable**, self-hosted from `@fontsource-variable/inter` (imported once in `main.tsx`; no external font CDN), at a 15px base. The token is `--font-sans: "Inter Variable", "Inter Fallback", system-ui, "Segoe UI", Roboto, sans-serif`. "Inter Fallback" is a local Arial face with `size-adjust: 107.4%` and matched ascent/descent so the swap from fallback to Inter does not move layout; `font-display: swap` comes from the fontsource face, and the latin subset (about 48 KB) is preloaded from `index.html`. Other subsets download only when a page needs those characters. The marketing site uses the same font family. Use the token (`var(--font-sans)`), never a hard-coded font stack.

| Role | Class | Size / line / weight | Tailwind equivalent |
|---|---|---|---|
| Page title | `qth-type-page-title` | 18 / 28 / 600 | `text-lg font-semibold` |
| Section title | `qth-type-section-title` | 16 / 24 / 600 | `text-base font-semibold` |
| Card heading | `qth-type-card-heading` | 14 / 20 / 600 | `text-sm font-semibold` |
| Body | `qth-type-body` | 14 / 20 / 400 | `text-sm` |
| Label | `qth-type-label` | 12 / 16 / 500 | `text-xs font-medium` |
| Helper | `qth-type-helper` | 12 / 16, muted | `text-xs text-[var(--muted-foreground)]` |
| Table header | `qth-type-table-head` | 12 / – / 500, muted | `text-xs font-medium` |
| Table value | `qth-type-table-value` | 14 | `text-sm` |
| Button | – | 14 / 500 | built into `Button` |
| Overline | `qth-type-overline` | 11 / 600, uppercase | nav group labels only |

The classes sit in `@layer components`, so a Tailwind utility on the same element still wins for a genuine one-off. Scale 12 / 14 / 15 / 22 px; page title 22px. 12px (`--type-micro-size`) is the floor: no `text-[9|10|11px]`.

## 4. Spacing, radius, elevation, motion, layers

- **Spacing:** Tailwind's 4px scale. Page gutter 16px (`p-4`) below `md`, 24px (`p-6`) from `md`. Stack page sections with `gap-4`. Tokens: `--space-1…--space-10`, `--page-gutter`.
- **Control height:** one scale — small 32px (toolbar and row actions, menu triggers), default 36px (inputs, header actions), large 40px (page tabs), **44px on phones** (`max-md:`). Anything else (30px, 38px) is a defect; the Phase G sweep found none on any route at 1280px.
- **Minimum click target:** 24 by 24px at every width (WCAG 2.2 2.5.8). Text can stay small: give the link or button `min-h-6` (and `min-w-6` if its label can be a single digit) or `leading-6`. A checkbox or radio is operated through its wrapping `<label>`, which is 24px by default; wrap a bare one in `<label className="grid size-6 place-items-center">`. Links inside running text are exempt. On phones the minimum is 44px. `e2e/a11y-sweep.spec.ts` fails on a smaller target at either size (ADR-197).
- **Radius:** `--radius-control` 6px (buttons, inputs, tabs) · `--radius-card` 8px (cards, tables, menus) · `--radius-panel` 12px (dialogs, embossed cards) · `--radius-sheet` 16px (phone sheets) · `--radius-pill` (badges).
- **Elevation:** `qth-raised-sm|md|lg`, `qth-pressed-sm|md`, `qth-texture`. Light source is fixed top-left. Flat `Card` uses `shadow-sm`.
- **Motion:** `--motion-fast` 120ms, `--motion-base` 150ms, `--motion-slow` 200ms, `--ease-standard`. All collapse to 0 under `prefers-reduced-motion`; use `motion-reduce:` on any new transition. Animate only to explain a state change.
- **Z-index ladder:** sticky 10 · dropdown 30 · backdrop 40 · overlay (dialogs, sidebar) 50 · toast and skip-link 100. Do not invent other values.
- **Breakpoints:** `sm` 640 · `md` 768 (phone ↔ tablet; shell, sheets and card lists switch here) · `lg` 1024 · `xl` 1280 · `2xl` 1536.

## 5. Component catalogue

| Need | Component | File | Rules |
|---|---|---|---|
| Action | `Button` (`default`, `outline`, `ghost`, `destructive`; sizes `sm`, `default`, `lg`, `icon`) | `ui/button.tsx` | One primary per view, rightmost. `outline` = secondary, `ghost` = tertiary. Icon-only buttons need `aria-label`. For link-as-button use `buttonVariants()`. |
| Text input | `Input`, `Textarea`, `Select`, `Label` | `ui/input.tsx` … | Inset "well" look; 36px on desktop (32px `h-8` only for an inline control inside a table row), 44px / 16px text on phones. `aria-invalid="true"` turns the border red. Every field has a visible label or `aria-label` — a placeholder is never the label. |
| Form row | `FormField`, `FormError` | `ui/form-field.tsx` | Label (+ required marker), the control, helper text and the error under it, wired with `aria-describedby` / `aria-invalid`; errors are `role="alert"`. `FormError` is the form-level (server) message above the submit button. |
| Date range | `DateRangePicker` | `ui/date-range-picker.tsx` | |
| Page title block | `PageHeader` | `ui/PageHeader.tsx` | One `<h1>`, optional description and meta, actions right, optional `back` link above the title and `actionsClassName` (e.g. a phone grid). Breadcrumb lives in the shell header. Used on every signed-in screen except the Execution Console workspace panel, the print-only Compliance report and the 404. |
| Card | `Card` / `CardHeader` / `CardTitle` / `CardContent` | `ui/card.tsx` | Flat, for dense screens. `CardTitle` renders an `<h2>` by default; pass `as="h3"` when the card sits under another section heading so levels never skip. |
| Gauge | `GaugeDial` | `ui/` | Dashboard widgets. |
| Card | `Card` | `ui/card.tsx` | The one card surface; `interactive` for single-link summary cards. |
| Tabs | `Tabs` | `ui/tabs.tsx` | |
| Filter tabs | `FilterTabs` (a tab strip that filters one list; the page owns the panel) | `ui/filter-tabs.tsx` | Defects status tabs |
| Segmented toggle | `SegmentedToggle` (one-click two/three-way switch, `aria-pressed`) | `ui/segmented.tsx` | "All cases / Assigned to me" |
| Label / count | `Badge` (`neutral`, `positive`, `warning`, `critical`, `info`) | `ui/badge.tsx` | Plain labels, roles, counts. |
| State | `StatusBadge` | `ui/StatusBadge.tsx` | Anything that is a state; adds an icon. Pick the tone from one mapping per domain (`statusDisplay.ts`), never at the call site. |
| Chart card | `ChartPanel`, `ChartLegend`, `RangeControl` | `ui/ChartPanel.tsx` | Every chart: title, optional range control, "View as table" alternative, screen-reader summary, fixed-height body, HTML legend with values beside labels. Loading, empty and error states go inside it. |
| Export button | `ExportButton` | `ui/ExportButton.tsx` | "Export Excel"-style download: fetches through the authenticated API (`downloadFile`), shows a busy state, blocks double clicks, toasts success and failure (403 gets its own message). Pass `ariaLabel` when a page has several ("Export aggregate report to Excel"). Use it for any new binary export instead of an `<a download>` link, which navigates to a raw JSON page on failure. |
| Table | `ResponsiveTable` (+ `FilterBar`, `FilterField`) | `table/` | Table on desktop, cards on phones. Column config drives both. `label` names the `<table>` (and the card list) for screen readers — always pass it. Above 25 rows the table scrolls inside a 70svh box so the header row stays visible. With `fill` (desktop) it instead fills the height its parent gives it and scrolls inside, header kept (ADR-177; `Tabs` has matching `fill` and `leading` props for window-fitting pages). Links and buttons inside a phone card are 44px tall (`.qth-card`). Cards leave out empty fields; `cardLabel: ''` hides a label visually, `cardActions="corner"` puts one small button beside the title (ADR-239). |
| Pagination | `Pagination` (page numbers) · "Load more" (cursor lists) | `ui/pagination.tsx` | |
| Dialog | `Dialog`, `DialogFooter`, `Drawer`, `useReportDirty` | `ui/dialog.tsx`, `ui/dirtyForm.ts` | Bottom sheet on phones. Always end with `DialogFooter`. A form inside calls `useReportDirty(form.formState.isDirty)`; Escape, the backdrop and the X then ask "Discard unsaved changes?" instead of dropping the edits. |
| Form pop-up | `FormModal` | `ui/FormModal.tsx` | Route-backed pop-up for the large create forms (New Test Case, New Defect): wide panel, bottom sheet on phones, pinned header, scrolling body, sticky action bar. The caller routes close through its unsaved-changes guard. |
| Confirmation | `ConfirmDialog` | `ui/confirm-dialog.tsx` | Required before deleting, deactivating, revoking, removing. `requireText` for irreversible/high-impact actions. |
| Tooltip | `Tooltip` | `ui/tooltip.tsx` | Keyboard + hover; replaces `title=` for anything that matters (`content={null}` renders just the trigger, for a conditional hint). The trigger keeps its own accessible name; if the text must reach a disabled control, put it in the control's `aria-label`. |
| Loading | `Skeleton`, `TableSkeleton`, `ChartSkeleton`, `CardSkeleton` | `ui/skeleton.tsx` | Never a bare "Loading…". |
| Empty / error | `EmptyState`, `ErrorState` | `ui/empty-state.tsx` | Every list: loading → error (with retry) → empty (with next action) → data. |
| Feedback | `useToast().show('success' \| 'error' \| 'info' \| 'warning', msg)` | `lib/toast.tsx` | Confirm every mutation outcome. Errors are `role="alert"`, the rest `role="status"`; the 4s timer pauses on hover/focus, each toast has a dismiss button and Escape clears them; below `md` the stack sits above the tab bar and safe area. |
| Navigation | `AppShell`, `MobileNav`, `Breadcrumbs`, `CommandPalette`, `GlobalSearch` | `routes/AppShell.tsx`, `components/` | See "Shell rules" below. |

## 6. Patterns

**List screen:** `PageHeader` → `FilterBar` (+ search) → `ResponsiveTable` → `Pagination`. States: skeleton while loading, `ErrorState` on failure, `EmptyState` when nothing matches (distinguish "no data yet" from "no results for these filters").

**Detail screen:** `PageHeader` (title, status `StatusBadge`, actions) → main content with side panels stacking below on phones → tabs for secondary data.

**Form:** build each row with `FormField` (label above, required marker, helper text and the validation message under the control, `aria-invalid` / `aria-describedby` wired for you). Show every validation message — never let a field fail silently. Use `noValidate` with a zod resolver so the browser's own popups don't compete. Group with section headings; primary submit rightmost (pinned in `DialogFooter` on phones); disable submit while pending; keep entered values on failure; report dirtiness with `useReportDirty` so a stray Escape cannot discard work. Server errors go in `FormError`.

**Destructive action:** `Button variant="destructive"` opens `ConfirmDialog`; the mutation runs only on confirm; success toast; failure toast and the dialog stays open.

### Shell rules (Phase C)

- **Header controls by width:** below `md` the header is breadcrumb + search icon + bell (the rest lives in the More sheet); `md`–`lg` adds Ask AI (icon), theme and account (icon); the inline search field starts at `lg`; the "Jump to… Ctrl K" hint, the "Ask AI" label and the visible "Name · role" account text start at `xl`. Header height is fixed at 56px from `md`. Never add a control to the header without checking 768px.
- **Account menu:** the accessible name starts with the visible text ("Name · role account menu") so voice-control users can say what they see (WCAG 2.5.3).
- **Sidebar:** one entry per destination (Settings is only in Administration; Profile has its own icon). The active item has a tinted fill **and** a 3px accent bar. Collapsed links keep an `aria-label` and show a tooltip on hover and focus (Escape hides it). Items that leave the shell (`newTab: true`, e.g. Compliance Reports) open in a new tab, show an external-link icon and announce "(opens in a new tab)". Groups are not collapsible: the longest group has five items, so collapsing would only add clicks.
- **Tablet layouts:** three-panel workspaces (Execution Console) switch from stacked to side-by-side at `xl` (1280px), not `md`/`lg`: next to the sidebar only ~480px (768) or ~740px (1024) of content width remain, which clips the verdict buttons in three columns.

## 7. Accessibility baseline

- Visible focus on every interactive element (outline, `--ring`).
- One `<h1>` per page; headings do not skip levels.
- Icon-only controls have an accessible name.
- Dialogs trap focus, close on Escape, return focus (built into `Dialog`).
- Contrast: text ≥ 4.5 : 1, status pairs verified above.
- Touch targets ≥ 44px on phones.
- Respect `prefers-reduced-motion`.

## 8. Do and don't

| Do | Don't |
|---|---|
| `bg-[var(--status-good-bg)]` / `<StatusBadge tone="positive">` | `bg-emerald-50`, `#10b981` |
| Chart axis `fill="var(--chart-axis-text)"` | `isDark ? '#c3c2b7' : '#52514e'` |
| `<ConfirmDialog destructive>` before delete | `onClick={() => deleteMutation.mutate()}` |
| `<PageHeader title="…" actions={…}/>` | A fresh `<div><h1 className="…">` per page |
| `<Pagination …/>` | A copy of the Previous/Next block |
| `<Tooltip>` for hints | `title="…"` as the only explanation |
| `rounded-md` controls, `rounded-lg` cards, `rounded-xl` panels | `rounded`, `rounded-sm`, arbitrary radii, `text-[10px]` (guard test fails) |
| `buttonVariants({ variant: 'outline', size: 'sm' })` on a link that looks like a button | Re-typing `rounded-md border px-3 py-2 …` on an `<a>` |
| `<FormField>` + `<FormError>` | `<p className="text-xs text-[var(--destructive)]">` next to a field |
| `aria-label` / `FormField` on every input | A placeholder as the only label |

## 9. Guardrails and how to extend

- `designSystem.test.ts` checks (1) the two dark-mode token blocks stay identical and that status/chart tokens have dark values; (2) a **ratchet** on hard-coded colours per file — counts may only go down. When you migrate a file to tokens, lower its number in `HARD_CODED_COLOUR_BASELINE`.
- The same test enforces the **radius and type scale**: no bare `rounded` / `rounded-sm` and no `text-[10px]` in signed-in screens (zero allowed; it was normalised in Phase F).
- Adding a colour token: add it to `:root` **and both dark blocks**, add it to the catalogue, document it here.
- Adding a component: check this table first; add it to `/_design-system` and to this file.
- Run `npm run typecheck && npm run lint && npm test` before committing.

## 10. Known gaps (tracked in `docs/UI_UX_AUDIT_REPORT.md`)

Page headers (Phase C), the Dashboard (Phase D), status colours and chart colours (Phase E), and radius, type, control heights, table names, input labels and form errors (Phase F) are migrated. `FormField` is adopted on the Project and Test Case forms; the other forms (Settings, user invite, requirements, defects, auth screens) still hand-build their rows and only use `FormError` — move them across when they are next touched. Row-level controls (`h-8`) and small inline text links are the remaining places where control height is a deliberate exception. Phase G: dirty-form protection also covers dialogs whose state lives in a parent (`ReportDirty`); Defects and the Runs overview page on the client in 50s (server-side paging would need a backend change); control heights are on one scale.


## Phase E additions

- **`useConfirm()`** (`components/ui/useConfirm.tsx`): the way to put a destructive action behind `ConfirmDialog` from a list row. `ask({ title, description, confirmLabel, requireText?, destructive?, run })`; return the mutation promise from `run` so the dialog stays open and disabled until it settles. Say what is lost and whether it can be undone. Use `requireText` only for irreversible, high-blast-radius actions (deleting a project).
- **`Button variant="success"`** with `--success-solid` / `--success-solid-foreground`: the solid positive action (Execution Console Pass). Do not use `bg-emerald-*`.
- **`lib/statusTones.ts`**: one tone mapping for values shared across screens (`levelTone` for priority and severity, `RUN_CASE_STATUS_TONE`, `VERDICT_TONE`). Add a mapping here, not at the call site. Render states with `StatusBadge`.
- **`Label required`**: the one required-field marker.
- **`DetailSkeleton`**, `ErrorState`, `EmptyState`: the loading, failure and not-found states of a detail screen.
- **Overlays stack**: `useOverlayBehavior` lets only the topmost overlay handle Escape and Tab, so a confirmation can open from inside a dialog.

## Phase G additions

- **`lazyRoute()` and `RouteBoundary`:** how every signed-in screen is loaded. New screens are added with `lazyRoute(() => import('...'), 'Name')` in `App.tsx`; do not import a screen statically. `RouteBoundary` gives a skeleton while it loads and a retry state if it fails.
- **`usePrefersReducedMotion()`:** for JS-driven animation (Recharts `isAnimationActive`). CSS animation is already flattened by the reduced-motion rule in `index.css`.
- **`useCanListUsers()`:** gate for any screen that only needs `GET /users` to resolve names.
- **`ReportDirty`:** use when the form state lives outside the Dialog/Drawer that contains the form.
- **`Tabs`:** arrow keys, Home and End work; keep using it rather than a hand-built tab strip.
- **Font:** `--font-sans` (Inter Variable with a metric-matched fallback); see Typography.
- **Skeletons that precede layout must reserve the loaded height** (see the Dashboard headline row); a skeleton shorter than its content is a layout-shift bug.

## Phase F additions

- **`FormField` / `FormError`** (`ui/form-field.tsx`): one form row — label, control, helper, error — with the accessibility wiring done for you.
- **`useReportDirty`** (`ui/dirtyForm.ts`) + the discard prompt in `Dialog` / `Drawer`: an unsaved-changes guard for any form rendered inside an overlay.
- **Control heights:** `Button` default 36px, `sm` 32px (toolbar and row actions), inputs 36px; link-buttons use `buttonVariants()`. The two 28px row selects were raised to 32px.
- **Tables:** `ResponsiveTable` names its `<table>`; long tables keep a sticky header by scrolling inside a region; phone cards (`.qth-card`) make inner links and buttons 44px and lift them above the stretched title link.
- **Tooltips:** the remaining native `title=` hints were replaced (`Tooltip`, an accessible name, or removed where the text was already visible).


## Access states and Reports panels (follow-up)

- **Restricted routes:** `lib/routeAccess.ts` is the one list of screens that need more than a signed-in session (`admin` or `manager-or-above`). Add a route there and the sidebar, the mobile More sheet, the command palette and the route gate all follow. The API still enforces access; this only decides what the UI shows.
- **No access:** `components/NoAccess.tsx` (`variant="page"` for the gate, `"inline"` inside a screen). Give a query's `error` to `ErrorState` for a screen's main data and a 403 shows the same message instead of "Couldn't load this". 403s are never retried.
- **Chart-first screens:** on Reports every content panel is tactile (`ChartPanel`, or `Card` for stat blocks); the Filters card is a plain control bar. `ChartPanel` takes optional `controls` (a control row under the title) and `footer` (content under the chart).

## BRD Phase 1 additions

- **`FilterTabs` vs `Tabs`:** `Tabs` swaps its own content (Settings). `FilterTabs` is controlled and filters a list the page renders; give the list wrapper `role="tabpanel"`, the `panelId`, and `aria-labelledby={filterTabId(panelId, value)}`. Use it only for a short, fixed, mutually exclusive set (defect status); keep other filters in `FilterBar`.
- **`SegmentedToggle`:** for a one-click scope switch such as "All cases / Assigned to me". It is a group of `aria-pressed` buttons, not tabs. Put it inside `FilterBar` so it moves into the Filters sheet on phones, and count it in `activeCount`.
- **Durations:** show elapsed and recorded time with `formatClock` / `formatDurationMs` from `lib/duration.ts` (`MM:SS`, `H:MM:SS`, or `N ms` under a second). A live clock is `role="timer"` with a spoken `aria-label` from `describeClock`; never put a ticking value in a live region.

## BRD Phase 4 additions

- **Documentation viewer (platform console `/platform-admin/docs`, ADR-072/ADR-114) and User Guide (`/user-guide`):** the viewer lives in `frontend/src/routes/docs/` and its own `docs.css` (prose, the document and outline panels, diagram figures, print rules), all built from the tokens above, so it follows light and dark. It is a reading surface, not a shared component set: reuse `PageHeader`, `NoAccess`, `ErrorState`/`EmptyState` and `Skeleton` around it, and do not copy its `.brd-*` classes into other screens.
- **Print / PDF:** an element marked `qth-shell-chrome` is hidden when printing (the sidebar, header, mobile tab bar and More sheet carry it); a screen-specific "do not print" block uses its own class (`brd-noprint`). Put new app chrome behind `qth-shell-chrome`.
- **Tables and code in prose:** wide tables and code blocks scroll inside their own focusable region (`tabindex="0"`, labelled) instead of widening the page; keep that pattern for any new long-form content.
- **Organisation domain default:** the New Project form pre-selects the tenant's primary insurance domain (`projectDomainFor`, from the branding query) -- a default only, never a restriction.

## Execution Console cockpit mode (issue 45, ADR-094)

An opt-in dark mode for the Execution Console only. A button with `aria-pressed` (label "Cockpit mode") in the console header adds the `.cockpit` class to the console wrapper; the choice is stored in `localStorage` (`qtesthub:cockpit`, `src/lib/cockpitMode.ts`, try/catch wrapped) and defaults to off. It is independent of the app light/dark theme: the `.cockpit` block in `src/index.css` redefines the same semantic tokens (`--background`, `--foreground`, `--muted`, `--border`, `--primary`, `--status-*`, `--surface*`, `--shadow-*`) so every existing component adapts, and a dark-theme user gets the identical set. 

**When to use it:** long execution sessions, dim rooms, wall displays. Do not extend `.cockpit` to other screens; print output inside it reverts to the light tokens (`@media print`).

**Layout when on:** denser panels (`--surface-raised` panels with the same radii, no shadows), verdict buttons at least 56px high on desktop (48px on phones, never below 44px) that wrap instead of clipping, a header with progress, the live step timer, blocked/paused state (icon + label) and "Step N of M" that is sticky below the xl breakpoint, and a `prefers-reduced-motion` rule that disables transitions.

**Contrast (WCAG AA, computed):** surfaces `#0b1018` (base), `#1a2333` (raised), `#141c29` (muted). Text: foreground `#e8edf5` 16.22:1 / 13.41:1 / 14.55:1; muted text `#a9b4c6` 9.11:1 / 7.53:1 / 8.17:1; link `#8ab8f5` 9.31:1 / 7.70:1. UI: border `#6a7a93` 4.37:1 on base, 3.62:1 on raised (needs 3:1); primary/ring `#7cb3f4` 8.73:1. Fills: Pass `#04140d` on `#3dd68c` 10.08:1, Fail/destructive `#0b1018` on `#f87171` 6.89:1. Status text on its tint: good 8.16, warning 7.48, serious 5.88, critical 7.10, neutral 6.80, info 7.69. `e2e/cockpit-mode.spec.ts` runs axe (all impacts) with cockpit on at 390 and 1280 and checks computed heading/status contrast.

## Colour themes (ADR-100)

| Theme | `data-theme` | Scheme | Primary | Accent |
|---|---|---|---|---|
| System | light or dark from the OS | - | - | - |
| Light / Dark | `light` / `dark` | light / dark | defaults | defaults |
| Cobalt & Sunshine | `cobalt` | light, cool cloud-white surfaces | cobalt #0047ab | sunshine #ffc93c |
| Sage & Tangerine | `sage` | dark, charcoal surfaces | sage #9caf88 | tangerine #f28500 |
| Indigo & Aqua | `indigo` | light, lavender-mist surfaces | indigo #4b3fb5 | aqua #2ec4b6 |
| Custom | `custom` | user's base mode | user's | user's |

New tokens: `--accent` / `--accent-foreground` (a fill with its text; never used as text), `--border-strong` (3:1 boundary) and `--control-border` (defined only by colour themes; inputs use `var(--control-border, var(--border))`), `--overlay-backdrop` (dim behind dialogs). Everything else is the existing token set, redefined per theme. No component hard-codes a colour (the `designSystem.test.ts` ratchet still holds); preview swatches live in `src/lib/themes.ts`.

**Adding a theme.** Add its inputs to `PRESET_INPUTS` in `src/lib/themeDerive.ts`, generate its `:root[data-theme="..."]` block from `deriveTheme()` into `index.css`, add the id to `THEME_CHOICES`, `THEME_LABELS` and `isPreset` users in `src/lib/themes.ts`, and to the preset list in `public/theme-init.js`. `src/test/themes.test.ts` then checks contrast and drift.

Dialogs: header title + 44px close button, body padding 24px (16px phone), sticky footer with 44px actions right-aligned (stacked on phones, primary last), max height 90vh with internal scroll, bottom sheet with handle below `md`.

## Buttons (ADR-103)

One default-variant primary per screen or dialog; the rest outline or ghost; destructive stays distinct. Label = the outcome ("Create test run"). Phone sizes: primary 48px, others 44px. `<Button loading>` for pending mutations (spinner, aria-busy, disabled, label kept). Passwords use `PasswordInput`; new-password flows add `PasswordStrengthMeter`.
## Cards and navigation (ADR-104)

Interactive summary cards (`Card interactive`): 20px padding (16px on phones), 8px inner gaps, 1px border that darkens on hover, pressed tint, focus-visible ring, no lift; one primary link per card. Phone tab bar: sliding indicator, count badges (Defects open, More unread), hides after 48px of downward scroll but never on the Execution Console, with focus inside, or under reduced motion. Collapsed desktop sidebar is a 64px icon rail with thin dividers and tooltips on hover and focus.

## Data tables (ADR-105)

Every data table uses `ResponsiveTable` with `useTablePrefs` and the single `ColumnVisibilityMenu` (columns plus a Comfortable/Compact density toggle). Density is a `data-density` attribute on the table; compact tightens cell padding at `md` and up only, using the Tailwind spacing scale, so there are no new tokens or colours. Key columns (title/name, status) stay `alwaysVisible`. Selection uses the `selection` prop with an accessible "Select all on this page" header; a bulk action bar sits sticky on desktop and fixed above the tab bar on phones.

## Forms and workflows (ADR-106)

`MultiCombobox` (`components/ui/multi-combobox.tsx`) is the shared searchable multi-select: ARIA combobox/listbox, removable chips (44px on phones), tokens only. Quick-create dialogs validate on blur and on submit with `role=alert`, and a primary action plus one "and add another" secondary.

## Page states (ADR-107)

- Header: `PageHeader` (one h1, description, ONE primary action rightmost).
- Empty: `EmptyState`, one action shown only with the permission; `variant="filtered"` plus "Clear filters" when filters hide every row.
- Error: `ErrorState` with "Try again", keeping the server's reason.
- Loading: skeletons that match the final layout; `ResponsiveTable` sets `aria-busy` while loading.

## 13. Shared primitives added with the flat redesign (ADR-202 to ADR-209)

- **Showing dates:** `formatDay` / `formatWhen` (`lib/formatWhen.ts`), never `toLocaleDateString` in a screen (guard test, ADR-239).
- **Dates:** `DatePicker` and `DateTimePicker` (`ui/date-picker.tsx`) replace native date inputs. They take the same props as `Input`, accept typed input, and open a keyboard-driven calendar (arrows, PageUp/PageDown, Esc).
- **Loading:** `LoadingBlock` (`ui/skeleton.tsx`) replaces "Loading…" text. Its label is read by screen readers only.
- **Sorting:** a column with `sort` on `ResponsiveTable` renders `SortHeader` and sets `aria-sort`.
- **Icons:** × and arrows are lucide `X`, `ArrowLeft`, `ArrowRight`, never glyphs.
- **Layers:** use the `--z-*` ladder (`sticky` 10, `dropdown` 30, `backdrop` 40, `overlay` 50, `popover` 60, `tooltip` 70, `toast` 100). No numeric `z-[…]`.
- **Charts:** every chart carries `title` and `desc`; Recharts' keyboard layer stays on; status is never colour alone.
- **Query panels:** every panel that fetches shows a loading block, an empty state and an `ErrorState` with retry.
- **Tablet:** the sidebar defaults to collapsed between 768 and 1023px unless the user chose otherwise.

## 14. Choosing the right control (Stage 2, 3.11)

These rules settle the overlaps found in the product audit (`docs/product-audit/02-ui-ux-audit.md`, D1 to D8). They apply to new screens at once; an old screen is brought in line when it is next changed, not in one sweep.

**Dialog, page or drawer (D1).**
- **Dialog** for a short task that finishes in place: up to about five fields, no sections. Examples: rename, a quick create, a confirmation (`useConfirm`).
- **Page** (or the route-backed `FormModal` used by New Test Case and New Defect) for a form with sections, steps or its own unsaved-changes guard.
- **Drawer** (`Drawer`, `RowDetailDrawer`) to look at one row without leaving the list. A drawer shows facts and a link to the full page; it is not where long forms live.
- Never stack a dialog on a dialog. If a step needs another question, make it a step of the same dialog or move to a page.

**Tabs, toggle or view switch (D2).**
- `Tabs` / `UrlTabs` / `LinkTabs`: different areas of a page, each with its own content. Keep the chosen tab in the address (`UrlTabs`) when people will link to it.
- `SegmentedToggle`: two to four ways of looking at the same content (Table / Chart, Tasks / Backlog / Sprints). `ViewSwitcher` is a `SegmentedToggle` for List / Board / Calendar.
- Status tabs with counts (All / Open / Closed) are filters, not areas: use `statusTabs`, and keep them outside the filter count.
- Two rows of tab-like controls are allowed only when the first is a group of the second (the Test Library's Library / Plan / Govern).

**Which picker (D3).**
- A short fixed list: `Select`. Searchable single choice: `Combobox`. Several choices as chips: `MultiCombobox`.
- Entities found by a server search (link a test case to a defect): `SearchPicker`.
- A project's tasks as a tree: `TaskPicker`. A value that may also be typed (Fix Version, Environment): `PickOrType`.
- Do not add a new picker; extend one of these.

**Buttons (D4).**
- One primary button per view. Everything that deletes or cannot be undone is confirmed through `useConfirm`, whose button is the destructive (red) style by default; pass `destructive: false` only for actions that are hard to reverse but not destructive (finishing a run).
- `size="sm"` is the working size in toolbars and tables; the default size is for the single primary action of a form or page. Every size keeps the 44 px touch target on phones.

**Paging (D5).** Lists use the shared `Pagination` (numbered). "Load more" is only for feeds that have no total (activity, audit). Do not hand-roll paging.

**Loading (D6).** A block that fetches shows `LoadingBlock` (skeleton rows with a screen-reader label), then its empty state or an `ErrorState` with retry. No bare "Loading..." text; a spinner is only for a button that has been pressed.

**Tables (D7).** Use `ResponsiveTable`. A raw `<table>` is only for the permission matrix and print views. Add the column picker and Views to a list when it has more than five columns or saved filters; otherwise leave them out rather than half-wiring them.

**Words (D8).** When a label is a product word a new person may not know, wrap it in `GlossaryTerm`; the explanation comes from `lib/glossary.ts` and the same entries are in the user guide's glossary. A label that is not in the glossary renders unchanged, so wrapping is always safe.
