import { useSyncExternalStore } from 'react'

import { API_BASE_URL, apiFetch } from '@/api/client'
import type { TenantDomain } from '@/api/projects'

export interface TenantSettings {
  default_currency_code: string
  default_timezone: string
  ai_enabled: boolean
  /** ADR-228: always 'local' (the organization's own model server). */
  ai_provider: string
  /** ADR-236: test case and defect text may go to external AI providers. */
  ai_external_allowed?: boolean
  ip_allowlist: string[]
  primary_domain: TenantDomain | null
  /** ADR-139: the domains projects may use, and whether this is the organization's own list. */
  project_domains?: string[]
  project_domains_customised?: boolean
  testers_see_assigned_cases_only: boolean
  reports_hidden_from_testers: boolean
  /** ADR-152 */
  require_run_environment_build?: boolean
  /** ADR-156 */
  require_verify_before_close?: boolean
  /** ADR-158: hours a person can be allocated per week. */
  weekly_capacity_hours?: string
}

export interface TenantSettingsUpdateRequest {
  default_currency_code?: string
  default_timezone?: string
  ai_enabled?: boolean
  ai_external_allowed?: boolean
  ip_allowlist?: string[]
  // Omit to leave unchanged; null clears it.
  primary_domain?: TenantDomain | null
  /** Omit to leave unchanged; null returns to the built-in list. */
  project_domains?: string[] | null
  testers_see_assigned_cases_only?: boolean
  reports_hidden_from_testers?: boolean
  require_run_environment_build?: boolean
  require_verify_before_close?: boolean
  weekly_capacity_hours?: number
}

export function getSettings(): Promise<TenantSettings> {
  return apiFetch<TenantSettings>('/settings')
}

export function updateSettings(req: TenantSettingsUpdateRequest): Promise<TenantSettings> {
  return apiFetch<TenantSettings>('/settings', { method: 'PATCH', body: JSON.stringify(req) })
}

// Tier 4 / ADR-054: tenant branding (PV-11.4).
export interface TenantBranding {
  display_name: string | null
  primary_color: string | null
  has_logo: boolean
  /** ADR-219: true only when a platform admin has let this organization set its own display name. */
  can_rename?: boolean
  // Readable by every member: pre-selects the Domain of a new project.
  primary_domain: TenantDomain | null
  /** ADR-139: the choices for a project's Domain. */
  project_domains?: string[]
}

export interface TenantBrandingUpdateRequest {
  display_name?: string | null
  primary_color?: string | null
}

export function getBranding(): Promise<TenantBranding> {
  return apiFetch<TenantBranding>('/settings/branding')
}

export function updateBranding(req: TenantBrandingUpdateRequest): Promise<TenantBranding> {
  return apiFetch<TenantBranding>('/settings/branding', { method: 'PUT', body: JSON.stringify(req) })
}

// The logo lives at one fixed URL, so after an upload the <img> would keep showing the old
// picture. A version query param, bumped on every successful upload, forces a re-fetch.
let logoVersion = Date.now()
const logoListeners = new Set<() => void>()

export async function uploadLogo(file: File): Promise<TenantBranding> {
  const form = new FormData()
  form.append('file', file)
  const result = await apiFetch<TenantBranding>('/settings/branding/logo', { method: 'POST', body: form })
  logoVersion = Date.now()
  // Saving the same branding data again leaves the query cache untouched, so components must be
  // told about the new version directly or they would keep the old URL.
  logoListeners.forEach((notify) => notify())
  return result
}

export function getLogoUrl(): string {
  return `${API_BASE_URL}/settings/branding/logo?v=${logoVersion}`
}

/** The logo URL, re-rendering the caller whenever a new logo is uploaded. */
export function useLogoUrl(): string {
  useSyncExternalStore(
    (notify) => {
      logoListeners.add(notify)
      return () => logoListeners.delete(notify)
    },
    () => logoVersion,
  )
  return getLogoUrl()
}

// Tier 1 / ADR-053: schema/admin-assignment only -- read-only here, the
// tenant side has no write endpoint (assignment is platform-admin-only).
export interface Plan {
  id: string
  code: string
  name: string
  seat_limit: number | null
  storage_limit_mb: number | null
  ai_monthly_request_limit: number | null
  is_active: boolean
}

export interface Subscription {
  id: string
  plan: Plan
  status: 'trialing' | 'active' | 'past_due' | 'canceled'
  seat_count: number
  current_period_start: string
  current_period_end: string | null
}

export function getSubscription(): Promise<Subscription> {
  return apiFetch<Subscription>('/settings/subscription')
}

// Pass 2 (ADR-064): self-serve plan browsing/switching -- schema + UI only,
// no payment gateway. Switching takes effect immediately; no checkout.
export function listAvailablePlans(): Promise<Plan[]> {
  return apiFetch<Plan[]>('/settings/subscription/plans')
}

export interface SubscriptionUsage {
  seat_count: number
  seat_limit: number | null
  storage_used_mb: number
  storage_limit_mb: number | null
  ai_requests_this_period: number
  ai_monthly_request_limit: number | null
}

export function getSubscriptionUsage(): Promise<SubscriptionUsage> {
  return apiFetch<SubscriptionUsage>('/settings/subscription/usage')
}

export function switchPlan(planCode: string): Promise<Subscription> {
  return apiFetch<Subscription>('/settings/subscription/switch-plan', {
    method: 'POST',
    body: JSON.stringify({ plan_code: planCode }),
  })
}

export interface SubscriptionHistoryEntry {
  id: string
  action: string
  created_at: string
  metadata: Record<string, unknown> | null
}

export function getSubscriptionHistory(): Promise<SubscriptionHistoryEntry[]> {
  return apiFetch<SubscriptionHistoryEntry[]>('/settings/subscription/history')
}
