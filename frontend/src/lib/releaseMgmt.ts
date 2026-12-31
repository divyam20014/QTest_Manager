// Phase 6 (ADR-157): small rules shared by the release screens.
import type { ReleaseReadiness, ScopeKind } from '@/api/releaseMgmt'

export const SCOPE_LABEL: Record<ScopeKind, string> = {
  tasks: 'Work items',
  requirements: 'Requirements',
  runs: 'Test runs',
  plans: 'Test plans',
  defects: 'Defects',
  cases: 'Test cases',
}

/** Where the record behind a number opens. */
export function scopePath(kind: ScopeKind, projectId: string, id: string): string {
  const base = `/projects/${projectId}`
  switch (kind) {
    case 'tasks':
      return `${base}/tasks/${id}`
    case 'requirements':
      return `${base}/requirements/${id}`
    case 'defects':
      return `${base}/defects/${id}`
    case 'cases':
      return `${base}/test-cases/${id}`
    case 'runs':
      return `${base}/test-runs/${id}`
    case 'plans':
      return `${base}/test-plans?section=plans`
  }
}

/** What would need an explanation to sign off: the same two things the server checks. */
export function signOffProblems(readiness: Pick<ReleaseReadiness, 'checklist_open' | 'figures'>): string[] {
  const problems: string[] = []
  if (readiness.checklist_open > 0) problems.push(`${readiness.checklist_open} checklist item${readiness.checklist_open === 1 ? ' is' : 's are'} not done`)
  const critical = readiness.figures.defects.open_critical
  if (critical > 0) problems.push(`${critical} critical defect${critical === 1 ? ' is' : 's are'} open`)
  return problems
}
