import { apiFetch } from '@/api/client'
import type { TenantDomain } from '@/api/projects'

export type RoleCode = 'admin' | 'manager' | 'tester'

export interface MeResponse {
  user_id: string
  tenant_id: string
  email: string
  name: string
  // A system role's real code, OR a custom role's display name (ADR-059) --
  // no longer reliably one of RoleCode's three literals once custom roles
  // exist. Prefer `permissions` for access checks; use `role` for display.
  role: string
  permissions: string[]
  // ADR-093: effective for this user (always false for Manager/Admin).
  reports_hidden?: boolean
  tester_case_scope?: boolean
  // ADR-216: set after an admin reset; the app shows the change-password screen first.
  must_change_password?: boolean
}

export function hasPermission(user: MeResponse | null, permission: string): boolean {
  return !!user?.permissions.includes(permission)
}

// Pass 1 (ADR-059): a custom role is "admin/manager-equivalent" for UI
// purposes if it holds the same tenant-wide-access permission the backend
// already uses to compute its effective access tier (SessionContext.role_code)
// -- never a hardcoded role-name comparison, so this stays correct for any
// future custom role too.
export function isManagerOrAbove(user: MeResponse | null): boolean {
  if (!user) return false
  return user.role === 'admin' || user.role === 'manager' || hasPermission(user, 'project.view.all')
}

export function isAdmin(user: MeResponse | null): boolean {
  if (!user) return false
  return user.role === 'admin' || hasPermission(user, 'tenant.settings.manage')
}

// ADR-216: sign-in without naming an organization. The server finds the organizations that
// accept this email AND password; it names them (`choose_tenant`) only when more than one does.
export interface TenantMatch {
  tenant_id: string
  tenant_name: string
}

export interface LoginRequest {
  tenant_id?: string
  email: string
  password: string
}

export interface LoginResponse {
  mfa_required?: boolean
  debug_code?: string
  choose_tenant?: TenantMatch[]
}

export function login(req: LoginRequest): Promise<LoginResponse> {
  return apiFetch<LoginResponse>('/auth/login', { method: 'POST', body: JSON.stringify(req) })
}

export function verifyMfa(code: string): Promise<{ verified: boolean }> {
  return apiFetch<{ verified: boolean }>('/auth/mfa/verify', {
    method: 'POST',
    body: JSON.stringify({ code }),
  })
}

export function logout(): Promise<{ logged_out: boolean }> {
  return apiFetch<{ logged_out: boolean }>('/auth/logout', { method: 'POST' })
}

export function fetchMe(): Promise<MeResponse> {
  return apiFetch<MeResponse>('/auth/me')
}

// Pass 2 (ADR-064): self-service signup. The new admin still goes through
// the ordinary login+MFA flow afterward -- this endpoint only creates the
// tenant/admin/sample project, it never issues a session itself.
export interface SignupRequest {
  tenant_name: string
  admin_name: string
  admin_email: string
  admin_password: string
  primary_domain?: TenantDomain | null
}

export interface SignupResponse {
  tenant: { id: string; name: string }
  admin_user_id: string
  // ADR-216: the first admin must open the emailed link before signing in.
  verification_required?: boolean
  // Only with simulated email delivery (dev/test).
  verification_token?: string | null
}

export function signup(req: SignupRequest): Promise<SignupResponse> {
  return apiFetch<SignupResponse>('/auth/signup', { method: 'POST', body: JSON.stringify(req) })
}

// Phase 4: self-service session management -- the caller's own active
// sessions only.
export interface SessionInfo {
  id: string
  created_at: string
  expires_at: string
  last_seen_at: string
  is_current: boolean
}

export function fetchSessions(): Promise<{ sessions: SessionInfo[] }> {
  return apiFetch<{ sessions: SessionInfo[] }>('/auth/sessions')
}

export function revokeOtherSessions(): Promise<{ revoked: number }> {
  return apiFetch<{ revoked: number }>('/auth/sessions', { method: 'DELETE' })
}

export function revokeSession(sessionId: string): Promise<{ revoked: boolean }> {
  return apiFetch<{ revoked: boolean }>(`/auth/sessions/${sessionId}`, { method: 'DELETE' })
}

// ADR-216: emailed single-use links. The two "request" calls answer the same for any address.
export function forgotPassword(email: string): Promise<{ sent: boolean }> {
  return apiFetch<{ sent: boolean }>('/auth/forgot-password', {
    method: 'POST',
    body: JSON.stringify({ email }),
  })
}

export function resetPassword(token: string, newPassword: string): Promise<{ reset: boolean }> {
  return apiFetch<{ reset: boolean }>('/auth/reset-password', {
    method: 'POST',
    body: JSON.stringify({ token, new_password: newPassword }),
  })
}

export function verifyEmail(token: string): Promise<{ verified: boolean }> {
  return apiFetch<{ verified: boolean }>('/auth/verify-email', {
    method: 'POST',
    body: JSON.stringify({ token }),
  })
}

export function resendVerification(email: string): Promise<{ sent: boolean }> {
  return apiFetch<{ sent: boolean }>('/auth/resend-verification', {
    method: 'POST',
    body: JSON.stringify({ email }),
  })
}

export function changePassword(
  currentPassword: string,
  newPassword: string,
): Promise<{ changed: boolean }> {
  return apiFetch<{ changed: boolean }>('/auth/change-password', {
    method: 'POST',
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
  })
}
