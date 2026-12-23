import { useCallback, useSyncExternalStore } from 'react'

import { useAuth } from '@/lib/auth'
import type { NavLeaf } from '@/lib/navRegistry'

// 2.3 (N2, N7): the project a person is working in, remembered per person on this device. The sidebar
// switcher sets it, opening any project page sets it, and the sidebar's cross-project links (Test Cases,
// Test Runs, Defects, Reports) then open that project's view of the same list. "All projects" clears it.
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
  'test-cases': (p) => `/test-repository?projectId=${p}`,
  'test-runs': (p) => `/projects/${p}/test-runs`,
  defects: (p) => `/defects?projectId=${p}`,
  reports: (p) => `/reporting?project=${p}`,
}

export function scopeEntries<T extends Pick<NavLeaf, 'id' | 'to' | 'paths'>>(entries: T[], projectId: string | null): T[] {
  if (!projectId || !ID.test(projectId)) return entries
  // The entry stays lit on the pages it always was: its `paths` are kept (or taken from the old `to`).
  return entries.map((e) =>
    SCOPED_TO[e.id] ? { ...e, to: SCOPED_TO[e.id](projectId), paths: e.paths ?? [e.to] } : e,
  )
}

/** The query parameter a cross-project list reads its project from. */
const LIST_PARAM: Record<string, string> = {
  '/test-repository': 'projectId',
  '/defects': 'projectId',
  '/reporting': 'project',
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
    const params = new URLSearchParams(search)
    params.delete(param)
    if (projectId !== null) {
      // Keep the project where it already was in the query, so the address stays stable.
      const keep = new URLSearchParams(search).has(param)
      if (keep) {
        const rebuilt = new URLSearchParams()
        for (const [k, v] of new URLSearchParams(search)) rebuilt.append(k, k === param ? projectId : v)
        return `${pathname}?${rebuilt.toString()}`
      }
      params.append(param, projectId)
    }
    const qs = params.toString()
    return qs ? `${pathname}?${qs}` : pathname
  }
  if (pathname === '/test-runs') return projectId ? `/projects/${projectId}/test-runs` : null
  const inProject = /^\/projects\/([0-9a-f-]{8,})(\/.*)?$/i.exec(pathname)
  if (inProject) {
    if (inProject[2] === '/test-runs') return projectId ? `/projects/${projectId}/test-runs` : '/test-runs'
    return projectId ? `/projects/${projectId}` : null
  }
  return null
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
