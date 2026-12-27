import { hasPermission, isManagerOrAbove, type MeResponse } from '@/api/auth'
import { defectNewPath } from '@/lib/entityRoutes'

export type QuickCreateKind =
  | 'test-case'
  | 'test-run'
  | 'defect'
  | 'project'
  | 'requirement'
  | 'task'
  | 'sprint'
  | 'test-suite'
  | 'release'

export interface QuickCreateAction {
  kind: QuickCreateKind
  /** Menu label in the top bar's "+ New" menu. */
  label: string
  /** Label used by the command palette's "Quick actions". */
  paletteLabel: string
  path: string
}

/** Project id from a `/projects/:id/...` path, else undefined. */
export function projectIdFromPath(pathname: string): string | undefined {
  const m = /^\/projects\/([0-9a-f-]{8,})(?:\/|$)/i.exec(pathname)
  return m ? m[1] : undefined
}

/**
 * The one list of "create something" shortcuts, shared by the top bar's "+ New"
 * menu and the command palette. Each target is an existing list page that opens
 * its own create dialog on `?action=create`. Permissions mirror what those pages
 * themselves require, so nothing is offered that the page would then hide.
 * Test runs, requirements, sprints, suites and releases are created inside a project, so
 * they are only offered when a project is open (`projectId`). Suites, sprints and releases
 * are made on the Plan tab; the link carries `?action=new-...` and that page focuses or opens
 * its own form (lib/useQuickAction.ts).
 */
export function getQuickCreateActions(user: MeResponse | null, projectId?: string): QuickCreateAction[] {
  if (!user) return []
  const out: QuickCreateAction[] = []
  if (hasPermission(user, 'testcase.create')) {
    out.push({
      kind: 'test-case',
      label: 'New test case',
      paletteLabel: 'Create Test Case',
      path: projectId ? `/test-repository?projectId=${projectId}&action=create` : '/test-repository?action=create',
    })
  }
  if (projectId && hasPermission(user, 'testrun.create')) {
    out.push({
      kind: 'test-run',
      label: 'New test run',
      paletteLabel: 'Create Test Run',
      path: `/projects/${projectId}/test-runs?action=create`,
    })
  }
  out.push({
    kind: 'defect',
    label: 'New defect',
    paletteLabel: 'Create Defect',
    path: projectId ? defectNewPath(projectId) : '/defects/new',
  })
  if (isManagerOrAbove(user)) {
    out.push({ kind: 'project', label: 'New project', paletteLabel: 'Create Project', path: '/projects?action=create' })
    if (projectId) {
      out.push({
        kind: 'requirement',
        label: 'New requirement',
        paletteLabel: 'Create Requirement',
        path: `/projects/${projectId}/tasks?action=new-requirement`,
      })
    }
  }
  if (projectId && hasPermission(user, 'task.manage')) {
    out.push({
      kind: 'task',
      label: 'New task',
      paletteLabel: 'Create Task',
      path: `/projects/${projectId}/tasks?action=new-task`,
    })
  }
  if (projectId && hasPermission(user, 'planning.manage')) {
    out.push({
      kind: 'sprint',
      label: 'New sprint',
      paletteLabel: 'Create Sprint',
      path: `/projects/${projectId}/test-plans?section=sprints&action=new-sprint`,
    })
  }
  if (projectId && isManagerOrAbove(user)) {
    out.push({
      kind: 'test-suite',
      label: 'New test suite',
      paletteLabel: 'Create Test Suite',
      path: `/projects/${projectId}/test-plans?action=new-suite`,
    })
    out.push({
      kind: 'release',
      label: 'New release',
      paletteLabel: 'Create Release',
      path: `/projects/${projectId}/test-plans?section=releases&action=new-release`,
    })
  }
  return out
}
