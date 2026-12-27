import { apiFetch } from '@/api/client'
import type { RoleCode } from '@/api/auth'

export interface User {
  id: string
  email: string
  name: string
  role: string
  role_id: string
  is_active: boolean
  created_at: string
  last_login_at: string | null
  // ADR-086: set once the user's personal data has been erased.
  erased_at?: string | null
}

export interface UserCreateRequest {
  email: string
  name: string
  // ADR-059: pass exactly one -- `role` for a fixed system role (back-
  // compat), `role_id` to assign any of the tenant's own custom roles.
  role?: RoleCode
  role_id?: string
  password: string
}

export interface UserUpdateRequest {
  name?: string
  role?: RoleCode
  role_id?: string
  is_active?: boolean
}

export function listUsers(): Promise<User[]> {
  return apiFetch<User[]>('/users')
}

export function createUser(req: UserCreateRequest): Promise<User> {
  return apiFetch<User>('/users', { method: 'POST', body: JSON.stringify(req) })
}

export function updateUser(userId: string, req: UserUpdateRequest): Promise<User> {
  return apiFetch<User>(`/users/${userId}`, { method: 'PATCH', body: JSON.stringify(req) })
}

export function deactivateUser(userId: string): Promise<User> {
  return apiFetch<User>(`/users/${userId}`, { method: 'DELETE' })
}

export function resetPassword(userId: string, newPassword: string): Promise<User> {
  return apiFetch<User>(`/users/${userId}/reset-password`, {
    method: 'POST',
    body: JSON.stringify({ new_password: newPassword }),
  })
}

// Tier 1 / ADR-053: replaces admin-sets-the-password-directly provisioning
// (createUser above still exists for back-compat/scripts) with an invite
// the invitee accepts themself.
export interface UserInviteRequest {
  email: string
  name: string
  role: RoleCode
  /** Projects the person is added to when they accept. */
  project_ids?: string[]
}

export interface UserInviteOut {
  id: string
  email: string
  expires_at: string
  // Only non-null in "simulated" email-delivery mode -- dev/test convenience.
  invite_token: string | null
}

export function inviteUser(req: UserInviteRequest): Promise<UserInviteOut> {
  return apiFetch<UserInviteOut>('/users/invite', { method: 'POST', body: JSON.stringify(req) })
}

// Bulk invite (CSV upload). Rows are independent: a bad row is reported on its own and the
// rest still go through. `dry_run` validates everything and creates nothing.
export interface BulkInviteRow {
  email: string
  name: string
  role: string
  /** Project names separated by ";"; the person joins them on accepting. */
  projects?: string
}

export interface BulkInviteRowResult {
  row: number
  email: string
  status: 'invited' | 'ready' | 'error'
  message: string | null
  invite_token: string | null
}

export interface BulkInviteOut {
  dry_run: boolean
  invited: number
  failed: number
  results: BulkInviteRowResult[]
}

export function bulkInviteUsers(rows: BulkInviteRow[], dryRun: boolean): Promise<BulkInviteOut> {
  return apiFetch<BulkInviteOut>('/users/invite/bulk', {
    method: 'POST',
    body: JSON.stringify({ rows, dry_run: dryRun }),
  })
}

export function acceptInvite(token: string, password: string): Promise<User> {
  return apiFetch<User>(`/users/invite/${encodeURIComponent(token)}/accept`, {
    method: 'POST',
    body: JSON.stringify({ password }),
  })
}

// ADR-086 (GAP-03): erase a user's personal data. Dry run by default; a real run
// must repeat the user's email.
export interface UserErasePreview {
  user_id: string
  dry_run: boolean
  erased: boolean
  changes: Record<string, number>
  retained: Record<string, number>
  notes: string[]
}

export function eraseUser(
  userId: string,
  req: { dry_run: boolean; confirm_email?: string },
): Promise<UserErasePreview> {
  return apiFetch<UserErasePreview>(`/users/${userId}/erase`, {
    method: 'POST',
    body: JSON.stringify(req),
  })
}
