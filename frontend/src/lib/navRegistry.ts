import {
  BarChart3,
  BookOpen,
  Bot,
  Bug,
  Building2,
  CalendarRange,
  ClipboardList,
  FileStack,
  LayoutDashboard,
  Library,
  ListChecks,
  ListTodo,
  UserCircle,
  UserCog,
} from 'lucide-react'
import type { ComponentType } from 'react'

import { type MeResponse, hasPermission } from '@/api/auth'
import { ADMIN_SECTIONS, sectionContains, visibleAdminSections } from '@/lib/adminSections'
import { canAccessPath } from '@/lib/routeAccess'
import { REPORT_VIEWS, DEFAULT_REPORT_VIEW, parseReportView } from '@/routes/reporting/reportViews'

/**
 * The sidebar's single definition (ADR-121, flattened by ADR-130): one ordered list of links.
 * The desktop sidebar, the phone "More" sheet and the command palette all read it, so a
 * destination is added or hidden in one place.
 *
 * Rules:
 *  - An entry needs a real page behind it. Calendar, Documents and Test Automation have
 *    none today, so they are not listed; do not add a placeholder.
 *  - Who sees what is not stored here. `lib/routeAccess.ts` decides (the same function
 *    the route gate uses), so the menu and the URL can never disagree.
 *  - A page reached from another page (the Execution Console from Test Runs, the
 *    compliance report from Reports) belongs to that entry's `paths`, so it stays lit.
 */

type Icon = ComponentType<{ className?: string }>

export type BadgeKey = 'defects' | 'myWork'

/**
 * The six areas the sidebar is organised into. Order here is the display order; an entry belongs
 * to exactly one. The tenant's saved order (ADR-125) still applies, but only within an area.
 */
export type NavGroupId =
  | 'overview'
  | 'projects'
  | 'tests'
  | 'defects'
  | 'reports'
  | 'admin'
  // The lifecycle layout (2.6): the same pages grouped as the quality lifecycle.
  | 'lc-plan'
  | 'lc-design'
  | 'lc-run'
  | 'lc-fix'
  | 'lc-report'
  // The single-sidebar layout (lib/singleSidebar.ts).
  | 's-main'
  | 's-project'
  | 's-org'

export const NAV_GROUPS: { id: NavGroupId; label: string }[] = [
  { id: 'overview', label: 'Overview' },
  { id: 'projects', label: 'Project Management' },
  { id: 'tests', label: 'Test Management' },
  { id: 'defects', label: 'Defect Management' },
  { id: 'reports', label: 'Reports & Analytics' },
  { id: 'admin', label: 'Administration' },
]

/**
 * Lifecycle layout groups. `overview` and `admin` are shared with the areas layout, so the
 * combined list below keeps both layouts in display order (each layout uses only its own).
 */
const LIFECYCLE_GROUPS: { id: NavGroupId; label: string }[] = [
  { id: 'lc-plan', label: 'Plan' },
  { id: 'lc-design', label: 'Design' },
  { id: 'lc-run', label: 'Run' },
  { id: 'lc-fix', label: 'Fix' },
  { id: 'lc-report', label: 'Report' },
]

const ALL_GROUPS: { id: NavGroupId; label: string }[] = [
  ...NAV_GROUPS.filter((g) => g.id !== 'admin'),
  ...LIFECYCLE_GROUPS,
  { id: 's-main', label: 'Workspace' },
  { id: 's-project', label: 'Project' },
  { id: 's-org', label: 'Organisation' },
  ...NAV_GROUPS.filter((g) => g.id === 'admin'),
]

export interface NavLeaf {
  /** Stable id (data-testid, storage keys, tests, the workspace defaults). */
  id: string
  to: string
  label: string
  icon: Icon
  /** The sidebar area this entry sits under. */
  group: NavGroupId
  /** Active only on exactly `to` (the dashboard); with `paths`, also on those. */
  end?: boolean
  /**
   * One item covering several routes (`to` is the default target). It shows if any is
   * reachable, links to the first that is, and is active on all of them.
   */
  paths?: string[]
  /** Pages under this entry that belong to another one (a project's own Test Cases, Defects...). */
  notPaths?: string[]
  /** Count shown as a badge; the shell computes it from real data. */
  badge?: BadgeKey
}

export const NAV_REGISTRY: NavLeaf[] = [
  { id: 'home', group: 'overview', to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { id: 'my-work', group: 'overview', to: '/my-work', label: 'My Work', icon: ListChecks, badge: 'myWork' },
  // ADR-229: one entry for the AI agents and their tasks. In Overview, which both sidebar
  // layouts show.
  { id: 'ai', group: 'overview', to: '/ai', label: 'AI', icon: Bot },
  { id: 'projects', group: 'projects', to: '/projects', label: 'Projects', icon: Building2 },
  { id: 'test-cases', group: 'tests', to: '/test-repository', label: 'Test Cases', icon: FileStack, paths: ['/test-repository', '/test-cases'] },
  { id: 'repository', group: 'tests', to: '/repository', label: 'Test Library', icon: Library },
  {
    id: 'test-runs',
    group: 'tests',
    to: '/test-runs',
    label: 'Test Runs',
    icon: ClipboardList,
    paths: ['/test-runs', '/test-run-cases'],
  },
  { id: 'defects', group: 'defects', to: '/defects', label: 'Defects', icon: Bug, badge: 'defects' },
  // Someone who may only export the compliance report still gets a link to it.
  { id: 'reports', group: 'reports', to: '/reporting', label: 'Reports', icon: BarChart3, paths: ['/reporting', '/reporting/print'] },
  {
    // One entry for the whole area: it links to the first admin page this user may open and
    // is active on all of them. AdminLayout's sub-nav lists the sections.
    id: 'admin',
    group: 'admin',
    to: '/admin/users',
    label: 'Admin',
    icon: UserCog,
    paths: ADMIN_SECTIONS.flatMap((s) => s.paths),
  },
]

/** The User Guide is a pinned footer link above Profile (ADR-114); open to every signed-in user. */
export const USER_GUIDE_ITEM: NavLeaf = { id: 'user-guide', group: 'overview', to: '/user-guide', label: 'User Guide', icon: BookOpen }
export const PROFILE_ITEM: NavLeaf = { id: 'profile', group: 'overview', to: '/account', label: 'Profile', icon: UserCircle }

/** Destinations kept out of the sidebar but still offered by the command palette. */
export const PALETTE_EXTRA_ENTRIES: { label: string; sublabel: string; path: string }[] = [
  { label: 'Dashboards', sublabel: 'Reports & Analytics', path: '/dashboards' },
  { label: 'Metrics', sublabel: 'Reports & Analytics', path: '/metrics' },
  { label: 'Active executions', sublabel: 'Test Runs', path: '/test-runs?tab=executions' },
  { label: 'Compliance report', sublabel: 'Reports', path: '/reporting/print' },
  { label: 'Report builder', sublabel: 'Analytics', path: '/reporting/builder' },
  { label: 'User Guide', sublabel: 'Help', path: '/user-guide' },
  { label: 'Users & Roles', sublabel: 'Administration', path: '/admin/users' },
  { label: 'Teams', sublabel: 'Administration', path: '/admin/teams' },
  { label: 'Roles & Permissions', sublabel: 'Administration', path: '/admin/roles' },
  { label: 'Access Rules', sublabel: 'Administration', path: '/admin/access-rules' },
  { label: 'Audit Logs', sublabel: 'Administration', path: '/admin/audit-logs' },
  { label: 'Environments', sublabel: 'Administration', path: '/admin/environments' },
  { label: 'Task Statuses', sublabel: 'Administration', path: '/admin/task-statuses' },
  { label: 'Settings', sublabel: 'Administration', path: '/settings' },
  { label: 'Navigation & layout', sublabel: 'Administration', path: '/admin/workspace' },
]

/** Pages of the project that is open, offered by the palette only while one is (2.2, N11). */
export function projectPaletteEntries(projectId: string | undefined, single = false): { label: string; sublabel: string; path: string }[] {
  if (!projectId) return []
  const base = `/projects/${projectId}`
  return [
    { label: single ? 'Releases' : 'Plan', path: `${base}/test-plans` },
    { label: 'Backlog', path: `${base}/tasks?view=backlog` },
    { label: 'Sprints', path: `${base}/tasks?view=sprints` },
    { label: 'Traceability matrix', path: `${base}/traceability-matrix` },
    { label: 'Team', path: `${base}/team` },
  ].map((e) => ({ ...e, sublabel: 'This project' }))
}

// ---- lifecycle layout (2.6) ------------------------------------------------------------

const LIFECYCLE_GROUP_OF: Partial<Record<string, NavGroupId>> = {
  projects: 'lc-plan',
  'test-cases': 'lc-design',
  repository: 'lc-design',
  'test-runs': 'lc-run',
  defects: 'lc-fix',
  reports: 'lc-report',
}

const PROJECT_ID = /^[0-9a-f-]{8,}$/i

/**
 * The same pages grouped as Plan, Design, Run, Fix and Report. Nothing is added or removed
 * except that, while a project is chosen, its Plan and Tasks pages join the Plan group. The
 * tenant's saved order and hidden entries have already been applied by the caller.
 */
export function lifecycleEntries(entries: NavLeaf[], projectId: string | null | undefined): NavLeaf[] {
  const regrouped = entries.map((e) => {
    const group = LIFECYCLE_GROUP_OF[e.id]
    return group ? { ...e, group } : e
  })
  if (!projectId || !PROJECT_ID.test(projectId) || !regrouped.some((e) => e.id === 'projects')) return regrouped
  const base = `/projects/${projectId}`
  const projectPages: NavLeaf[] = [
    { id: 'lc-project-plan', group: 'lc-plan', to: `${base}/test-plans`, label: 'Plan', icon: CalendarRange },
    { id: 'lc-project-tasks', group: 'lc-plan', to: `${base}/tasks`, label: 'Work items', icon: ListTodo },
  ]
  const at = regrouped.findIndex((e) => e.id === 'projects')
  // Plan and Tasks now cover the project pages, so Projects stays lit on the list alone.
  const withList = regrouped.map((e, i) => (i === at ? { ...e, end: true } : e))
  return [...withList.slice(0, at + 1), ...projectPages, ...withList.slice(at + 1)]
}

// ---- tenant defaults (ADR-125) --------------------------------------------------------

/** Entries every role needs to get around: reorderable, never hidden (the API enforces it too). */
export const CORE_NAV_ENTRY_IDS: readonly string[] = ['home', 'projects', 'my-work', 'admin']

export interface NavEntryMeta {
  id: string
  label: string
  core: boolean
}

/** What the Workspace settings page lists, in the built-in order. */
export const NAV_ENTRY_META: NavEntryMeta[] = NAV_REGISTRY.map(({ id, label }) => ({
  id,
  label,
  core: CORE_NAV_ENTRY_IDS.includes(id),
}))

/** The saved order first (unknown ids dropped), then every entry it does not mention in built-in order. */
export function fullNavOrder(saved: readonly string[] | undefined): string[] {
  const known = new Set(NAV_ENTRY_META.map((m) => m.id))
  const seen = new Set<string>()
  const out: string[] = []
  for (const id of saved ?? []) {
    if (known.has(id) && !seen.has(id)) {
      seen.add(id)
      out.push(id)
    }
  }
  for (const m of NAV_ENTRY_META) if (!seen.has(m.id)) out.push(m.id)
  return out
}

/** Hidden ids restricted to entries that may actually be hidden. */
export function hiddenNavIds(saved: readonly string[] | undefined): Set<string> {
  const hideable = new Set(NAV_ENTRY_META.filter((m) => !m.core).map((m) => m.id))
  return new Set((saved ?? []).filter((id) => hideable.has(id)))
}

/** Apply the tenant's saved order and hidden entries to the registry (before access filtering). */
export function applyNavConfig(
  registry: NavLeaf[],
  config: { order: readonly string[]; hidden: readonly string[] } | undefined,
): NavLeaf[] {
  if (!config || (config.order.length === 0 && config.hidden.length === 0)) return registry
  const rank = new Map(fullNavOrder(config.order).map((id, i) => [id, i]))
  const hidden = hiddenNavIds(config.hidden)
  return registry
    .filter((e) => !hidden.has(e.id))
    .sort((a, b) => (rank.get(a.id) ?? 999) - (rank.get(b.id) ?? 999))
}

// ---- resolution (what this user sees) ----------------------------------------

/** The leaf as this user sees it (link target = first reachable route), or null. */
export function resolveLeaf(user: MeResponse | null, item: NavLeaf): NavLeaf | null {
  const target = (item.paths ?? [item.to]).find((p) => canAccessPath(user, p))
  return target ? { ...item, to: target } : null
}

/** Filter the registry by access. */
export function resolveRegistry(user: MeResponse | null, registry: NavLeaf[] = NAV_REGISTRY): NavLeaf[] {
  return registry.flatMap((item) => {
    const resolved = resolveLeaf(user, item)
    return resolved ? [resolved] : []
  })
}

function matches(pathname: string, path: string): boolean {
  return pathname === path || pathname.startsWith(path + '/')
}

/** Whether `pathname` belongs to the leaf. */
export function isLeafActive(item: Pick<NavLeaf, 'to' | 'end' | 'paths' | 'notPaths'>, pathname: string): boolean {
  if (item.notPaths?.some((p) => matches(pathname, p))) return false
  if (item.end && pathname === item.to) return true
  if (item.paths) return item.paths.some((p) => matches(pathname, p))
  return item.end ? pathname === item.to : matches(pathname, item.to)
}

// ---- submenus -------------------------------------------------------------------

export interface NavChild {
  label: string
  to: string
  isActive: (loc: { pathname: string; search: string }) => boolean
}

/** A Reports view, for the project in use when there is one. */
function reportViewPath(view: string, projectId: string | null): string {
  const query = new URLSearchParams()
  if (view !== DEFAULT_REPORT_VIEW) query.set('view', view)
  if (projectId) query.set('project', projectId)
  const qs = query.toString()
  return qs ? `/reporting?${qs}` : '/reporting'
}

/** The pages listed under an entry's expandable submenu, for this user. Empty when there is no choice to offer. */
export function leafChildren(user: MeResponse | null, id: string, projectId: string | null = null, single = false): NavChild[] {
  let children: NavChild[] = []
  if (id === 'admin') {
    children = visibleAdminSections(user).map((s) => ({
      label: s.label,
      to: s.target,
      isActive: (loc) => sectionContains(s, loc.pathname),
    }))
  } else if (id === 'reports' && canAccessPath(user, '/reporting')) {
    children = [
      ...REPORT_VIEWS.map((v) => ({
        label: v.label,
        to: reportViewPath(v.key, projectId),
        isActive: (loc: { pathname: string; search: string }) =>
          loc.pathname === '/reporting' && parseReportView(new URLSearchParams(loc.search).get('view')) === v.key,
      })),
      // The single sidebar has no Work items tab to reach it from, and it is a report.
      ...(single && projectId
        ? [{ label: 'Traceability', to: `/projects/${projectId}/traceability-matrix`, isActive: (loc: { pathname: string }) => loc.pathname === `/projects/${projectId}/traceability-matrix` }]
        : []),
      ...(hasPermission(user, 'report.compliance_export')
        ? [{ label: 'Compliance', to: '/reporting/print', isActive: (loc: { pathname: string }) => loc.pathname === '/reporting/print' }]
        : []),
      { label: 'Report builder', to: '/reporting/builder', isActive: (loc) => matches(loc.pathname, '/reporting/builder') },
    ]
  }
  return children.length > 1 ? children : []
}

// ---- badges ---------------------------------------------------------------------

export interface BadgeCounts {
  defects: number
  myWork: number
}

const BADGE_NOUN: Record<BadgeKey, string> = { defects: 'open', myWork: 'pending' }

export function leafBadge(item: NavLeaf, counts: BadgeCounts): { count: number; noun: string } | null {
  if (!item.badge) return null
  return { count: counts[item.badge], noun: BADGE_NOUN[item.badge] }
}

// ---- consumers -----------------------------------------------------------------

/** Flat list for the command palette's "Navigate" group. */
export function paletteEntries(entries: NavLeaf[]): { label: string; sublabel: string; path: string }[] {
  return entries.map((i) => ({ label: i.label, sublabel: groupLabel(i.group), path: i.to }))
}

export function groupLabel(id: NavGroupId): string {
  return ALL_GROUPS.find((g) => g.id === id)?.label ?? 'Workspace'
}

/** Entries bucketed into the sidebar areas, areas in display order, empty areas dropped. */
export function groupEntries<T extends { group: NavGroupId }>(entries: T[]): { id: NavGroupId; label: string; items: T[] }[] {
  return ALL_GROUPS.map((g) => ({ ...g, items: entries.filter((e) => e.group === g.id) })).filter((g) => g.items.length > 0)
}

export interface SheetItem {
  /** The sidebar entry it is, so the sheet can leave out what the bottom bar already has. */
  id?: string
  to: string
  label: string
  icon: Icon
  paths?: string[]
  count?: number
  countNoun?: string
}

export interface SheetSection {
  label: string
  items: SheetItem[]
}

/** The phone "More" sheet's section of workspace links. */
export function sheetSections(entries: NavLeaf[], counts: BadgeCounts): SheetSection[] {
  const toItem = (leaf: NavLeaf): SheetItem => {
    const badge = leafBadge(leaf, counts)
    return {
      id: leaf.id,
      to: leaf.to,
      label: leaf.label,
      icon: leaf.icon,
      paths: leaf.paths,
      count: badge?.count,
      countNoun: badge?.noun,
    }
  }
  return groupEntries(entries).map((g) => ({ label: g.label, items: g.items.map(toItem) }))
}
