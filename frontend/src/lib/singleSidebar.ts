import { Blocks, CalendarRange, Gauge, ListTodo, Users } from 'lucide-react'

import type { NavLeaf } from '@/lib/navRegistry'
import type { ProjectTabKey, ResolvedTab } from '@/lib/projectNav'

/**
 * The single-sidebar layout (ADR-237): one menu that follows the chosen project, instead of a sidebar
 * and a row of project tabs that list the same pages. With a project chosen its pages are listed (the
 * same pages, order and hidden entries as its tabs); with "All projects" the lists that work across
 * projects are. The organisation's own pages are always at the bottom.
 */

const MAIN = ['home', 'my-work']
/** Organisation entries, in the order used until the workspace saves its own. */
const ORGANISATION = ['projects', 'repository', 'ai', 'admin']

const TAB_ICON: Partial<Record<ProjectTabKey, NavLeaf['icon']>> = {
  overview: Gauge,
  tasks: ListTodo,
  planning: CalendarRange,
  team: Users,
}

/** Tabs that are the project's view of a registry entry: they keep its id, icon, badge and submenu. */
const TAB_ENTRY: Partial<Record<ProjectTabKey, string>> = {
  'test-cases': 'test-cases',
  'test-runs': 'test-runs',
  defects: 'defects',
  reports: 'reports',
}

/** The project's pages each entry is lit on. */
const TAB_PAGES: Record<ProjectTabKey, string[]> = {
  overview: ['activity', 'settings'],
  tasks: ['tasks', 'requirements'],
  'test-cases': ['test-cases'],
  'test-runs': ['test-runs'],
  defects: ['defects'],
  reports: ['traceability-matrix'],
  planning: ['test-plans', 'releases'],
  team: ['team'],
}

export function singleEntries({
  entries,
  registry,
  savedOrder,
  projectId,
  tabs,
}: {
  /** What this user may open, in the workspace's order and without the entries it hides. */
  entries: NavLeaf[]
  /** What this user may open, before the workspace's hidden entries are applied. */
  registry: NavLeaf[]
  /** Whether the workspace saved an order of its own. */
  savedOrder: boolean
  projectId: string | null
  /** The chosen project's tabs, already resolved. */
  tabs: ResolvedTab[]
}): NavLeaf[] {
  const main = entries.filter((e) => MAIN.includes(e.id)).map((e): NavLeaf => ({ ...e, group: 's-main' }))
  const organisation = entries
    .filter((e) => ORGANISATION.includes(e.id))
    // A project's own pages are listed above, so Projects is lit on the list alone.
    .map((e): NavLeaf => ({ ...e, group: 's-org', end: e.id === 'projects' ? true : e.end }))
  if (!savedOrder) organisation.sort((a, b) => ORGANISATION.indexOf(a.id) - ORGANISATION.indexOf(b.id))

  if (!projectId) {
    const across = entries
      .filter((e) => !MAIN.includes(e.id) && !ORGANISATION.includes(e.id))
      .map((e): NavLeaf => ({ ...e, group: 's-project' }))
    return [...main, ...across, ...organisation]
  }

  const project = tabs.map((tab): NavLeaf => {
    // The project's core pages cannot be hidden, so a sidebar entry the workspace hides is still found here.
    const leaf = registry.find((e) => e.id === TAB_ENTRY[tab.key])
    const pages = TAB_PAGES[tab.key].map((page) => `/projects/${projectId}/${page}`)
    return {
      id: leaf?.id ?? `project-${tab.key}`,
      group: 's-project',
      to: tab.to,
      label: tab.label,
      icon: leaf?.icon ?? TAB_ICON[tab.key] ?? Blocks,
      badge: leaf?.badge,
      end: tab.key === 'overview',
      paths: [...(leaf ? (leaf.paths ?? [leaf.to]) : []), ...pages],
    }
  })
  // Someone who may only export the compliance report has no Reports tab, but keeps the link to it.
  const reports = entries.find((e) => e.id === 'reports')
  if (reports && !project.some((e) => e.id === 'reports')) project.push({ ...reports, group: 's-project' })
  return [...main, ...project, ...organisation]
}
