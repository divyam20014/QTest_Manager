import { useCallback, useSyncExternalStore } from 'react'

import type { MeResponse } from '@/api/auth'
import type { NavConfig } from '@/api/projects'
import { useAuth } from '@/lib/auth'
import type { NavLeaf } from '@/lib/navRegistry'
import { activeTabKey, switchTarget } from '@/lib/projectNav'

// 2.3 (N2, N7): the project a person is working in, remembered per person on this device. The sidebar
// switcher sets it, opening any project page sets it, and the sidebar's cross-project links (Test Cases,
// Test Runs, Defects, Reports) then open that project's view of the same list. "All projects" clears it.
// The address decides: a page that shows one project sets it, a list showing every project clears it
// (projectInLocation), so the switcher never names a project the page is not showing.
// It is only a navigation default: the server still decides what anyone may see.

const KEY_PREFIX = 'qvera.activeProject.'
const CHANGED = 'qvera:active-project'
const ID = /^[0-9a-f-]{8,}$/i

export function readActiveProject(userId: string): string | null {
  try {
    const value = localStorage.getItem(KEY_PREFIX + userId)
    return value && ID.test(value) ? value : null
  } catch {
    return null
  }
}

export function writeActiveProject(userId: string, projectId: string): void {
  if (!ID.test(projectId)) return
  try {
    localStorage.setItem(KEY_PREFIX + userId, projectId)
  } catch {
    return // storage blocked: the switcher still works for this page view
  }
  window.dispatchEvent(new Event(CHANGED))
}

export function clearActiveProject(userId: string): void {
  try {
    localStorage.removeItem(KEY_PREFIX + userId)
  } catch {
    return
  }
  window.dispatchEvent(new Event(CHANGED))
}

/** The sidebar entry -> where it goes once a project is chosen. */
const SCOPED_TO: Record<string, (projectId: string) => string> = {
  'test-cases': (p) => `/projects/${p}/test-cases`,
  'test-runs': (p) => `/projects/${p}/test-runs`,
  defects: (p) => `/defects?projectId=${p}`,
  reports: (p) => `/reporting?project=${p}`,
}

/** The project's own pages that belong to a sidebar entry (the rest of the project belongs to Projects). */
const SCOPED_PAGES: Record<string, string[]> = {
  'test-cases': ['test-cases'],
  'test-runs': ['test-runs'],
  defects: ['defects'],
  reports: ['traceability-matrix'],
}

export function scopeEntries<T extends Pick<NavLeaf, 'id' | 'to' | 'paths' | 'notPaths'>>(
  entries: T[],
  projectId: string | null,
): T[] {
  if (!projectId || !ID.test(projectId)) return entries
  const pagesOf = (id: string) => (SCOPED_PAGES[id] ?? []).map((page) => `/projects/${projectId}/${page}`)
  // The entry stays lit on the pages it always was (its `paths`, or the old `to`) and on the project's own.
  return entries.map((e) => {
    if (SCOPED_TO[e.id]) {
      return { ...e, to: SCOPED_TO[e.id](projectId), paths: [...(e.paths ?? [e.to]), ...pagesOf(e.id)] }
    }
    // Projects gives those pages up, so only one entry is lit; entries that are hidden give nothing up.
    if (e.id === 'projects') return { ...e, notPaths: entries.flatMap((other) => pagesOf(other.id)) }
    return e
  })
}

/** The query parameter a cross-project page reads its project from. */
const LIST_PARAM: Record<string, string> = {
  '/': 'project',
  '/test-repository': 'projectId',
  '/defects': 'projectId',
  '/reporting': 'project',
}

/** Filters that name a record of one project: they mean nothing in another one. */
const PROJECT_FILTERS = ['moduleId', 'taskId', 'testCaseId', 'page']

/** The all-projects list a project page belongs to, where "All projects" leads from inside a project. */
const ALL_PROJECTS_PAGE: Record<string, string> = {
  'test-cases': '/test-repository',
  'test-runs': '/test-runs',
  defects: '/defects',
}

/**
 * The project the page at this address shows: its id, null when it shows every project, and undefined
 * when the page has no project of its own (My Work, Admin, the Dashboard, which follows the choice).
 */
export function projectInLocation(pathname: string, search: string): string | null | undefined {
  const inProject = /^\/projects\/([0-9a-f-]{8,})(?:\/|$)/i.exec(pathname)
  if (inProject) return inProject[1]
  const param = pathname === '/test-runs' ? 'projectId' : LIST_PARAM[pathname]
  if (!param) return undefined
  const value = new URLSearchParams(search).get(param)
  if (value && ID.test(value)) return value
  return pathname === '/' ? undefined : null
}

/**
 * Where to go when the project changes while on `pathname`: the same list for the new project, the
 * new project's Overview from another project page, or null to stay put (pages that have no project).
 * `projectId` null is "All projects".
 */
export function retargetPath(pathname: string, search: string, projectId: string | null): string | null {
  if (projectId !== null && !ID.test(projectId)) return null
  const param = LIST_PARAM[pathname]
  if (param) {
    return withProject(pathname, search, param, projectId)
  }
  if (pathname === '/test-runs') {
    // The queue of active executions is a view of the cross-project page only; it takes the project as a filter.
    if (projectId === null || new URLSearchParams(search).get('tab')) {
      return withProject(pathname, search, 'projectId', projectId)
    }
    return withProject(`/projects/${projectId}/test-runs`, search, 'projectId', null)
  }
  const inProject = /^\/projects\/[0-9a-f-]{8,}(?:\/([^/]+))?/i.exec(pathname)
  if (inProject) {
    if (projectId === null) return ALL_PROJECTS_PAGE[inProject[1] ?? ''] ?? '/projects'
    return inProject[1] === 'test-runs' ? `/projects/${projectId}/test-runs` : `/projects/${projectId}`
  }
  return null
}

function withProject(pathname: string, search: string, param: string, projectId: string | null): string {
  const before = new URLSearchParams(search)
  const params = new URLSearchParams()
  for (const [k, v] of before) {
    // Keep the project where it already was in the query, so the address stays stable.
    if (k === param) {
      if (projectId !== null) params.append(k, projectId)
    } else if (!PROJECT_FILTERS.includes(k)) {
      params.append(k, v)
    }
  }
  if (projectId !== null && !before.has(param)) params.append(param, projectId)
  const qs = params.toString()
  return qs ? `${pathname}?${qs}` : pathname
}

/**
 * Where both project switchers (sidebar and project header) go for another project: the same tab when
 * the project has it, a cross-project list with its other filters kept, or null to stay on a page that
 * has no project.
 */
export function switchProjectPath(
  pathname: string,
  search: string,
  target: { id: string; nav_config?: NavConfig | null },
  user: MeResponse | null,
  tenantDefault?: NavConfig | null,
): string | null {
  if (!pathname.startsWith('/projects/')) return retargetPath(pathname, search, target.id)
  const tab = activeTabKey(pathname, search)
  const to = switchTarget(tab, target, user, tenantDefault)
  // The open section of the page is part of where you are.
  const key = tab === 'tasks' ? 'view' : tab === 'planning' || tab === 'test-cases' || tab === 'test-runs' ? 'section' : null
  const section = key ? new URLSearchParams(search).get(key) : null
  return section && to !== `/projects/${target.id}` ? `${to}?${key}=${encodeURIComponent(section)}` : to
}

function subscribe(callback: () => void): () => void {
  window.addEventListener(CHANGED, callback)
  window.addEventListener('storage', callback)
  return () => {
    window.removeEventListener(CHANGED, callback)
    window.removeEventListener('storage', callback)
  }
}

/** The chosen project (or null) and the two ways to change it; shared by everything that calls it. */
export function useActiveProject(): {
  projectId: string | null
  choose: (projectId: string) => void
  clear: () => void
} {
  const { user } = useAuth()
  const userId = user?.user_id
  const projectId = useSyncExternalStore(
    subscribe,
    () => (userId ? readActiveProject(userId) : null),
    () => null,
  )
  const choose = useCallback((id: string) => userId && writeActiveProject(userId, id), [userId])
  const clear = useCallback(() => userId && clearActiveProject(userId), [userId])
  return { projectId, choose, clear }
}
