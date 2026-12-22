// Phase 6 (ADR-157): release readiness, checklist and sign-off. Mirrors app/schemas/release_mgmt.py.
import { apiFetch } from '@/api/client'

export type ScopeKind = 'tasks' | 'requirements' | 'runs' | 'plans' | 'defects' | 'cases'

export interface ChecklistItem {
  id: string
  position: number
  text: string
  done: boolean
  done_at: string | null
  done_by: string | null
  done_by_name: string | null
}

export interface ReadinessFigures {
  scope: Record<ScopeKind, number>
  tasks_done: number
  requirements_covered: number
  cases: { passed: number; failed: number; blocked: number; not_run: number; not_applicable: number }
  defects: {
    open_by_severity: Record<string, number>
    open_total: number
    open_critical: number
    /** Fixed and waiting for a retest; not counted as open. */
    awaiting_verification?: number
    /** Parked; not counted as open. */
    deferred?: number
  }
}

export interface SignOff {
  id: string
  signed_by: string
  signed_by_name: string | null
  signed_at: string
  note: string | null
  override_reason: string | null
  snapshot: { figures: ReadinessFigures; overridden: string[]; checklist: { text: string; done: boolean }[] }
  /** Only on the newest sign-off. */
  scope_changed_since: boolean | null
}

export interface ReleaseReadiness {
  release_id: string
  release_name: string
  project_id: string
  status: string | null
  figures: ReadinessFigures
  checklist: ChecklistItem[]
  checklist_open: number
  last_sign_off: SignOff | null
  can_sign_off: boolean
}

export interface ScopeList {
  kind: ScopeKind
  total: number
  items: { id: string; display_id: string | null; title: string; status: string | null }[]
}

export const getReleaseReadiness = (releaseId: string): Promise<ReleaseReadiness> =>
  apiFetch<ReleaseReadiness>(`/releases/${releaseId}/readiness`)

export const getReleaseScope = (releaseId: string, kind: ScopeKind): Promise<ScopeList> =>
  apiFetch<ScopeList>(`/releases/${releaseId}/scope/${kind}?limit=200`)

export const listSignOffs = (releaseId: string): Promise<SignOff[]> => apiFetch<SignOff[]>(`/releases/${releaseId}/sign-offs`)

export const signOffRelease = (releaseId: string, req: { note?: string | null; override_reason?: string | null }): Promise<SignOff> =>
  apiFetch<SignOff>(`/releases/${releaseId}/sign-off`, { method: 'POST', body: JSON.stringify(req) })

export const addChecklistItem = (releaseId: string, text: string): Promise<ChecklistItem> =>
  apiFetch<ChecklistItem>(`/releases/${releaseId}/checklist`, { method: 'POST', body: JSON.stringify({ text }) })

export const updateChecklistItem = (id: string, req: { text?: string; done?: boolean }): Promise<ChecklistItem> =>
  apiFetch<ChecklistItem>(`/release-checklist/${id}`, { method: 'PATCH', body: JSON.stringify(req) })

export const deleteChecklistItem = (id: string): Promise<{ deleted: boolean }> =>
  apiFetch<{ deleted: boolean }>(`/release-checklist/${id}`, { method: 'DELETE' })
