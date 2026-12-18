import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { ApiError } from '@/api/client'
import { getSettings, updateSettings, type TenantSettings } from '@/api/settings'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { TENANT_DOMAINS, tenantDomainLabel, type TenantDomain } from '@/api/projects'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { useToast } from '@/lib/toast'
import { FormError } from '@/components/ui/form-field'

export function SettingsForm({ initial }: { initial: TenantSettings }) {
  const queryClient = useQueryClient()
  const [currencyCode, setCurrencyCode] = useState(initial.default_currency_code)
  const [timezone, setTimezone] = useState(initial.default_timezone)
  const [allowlistText, setAllowlistText] = useState(initial.ip_allowlist.join('\n'))
  const [primaryDomain, setPrimaryDomain] = useState<TenantDomain | ''>(initial.primary_domain ?? '')
  // ADR-139: sent only when edited, so an organization on the built-in list stays on it.
  const savedDomains = (initial.project_domains ?? []).join('\n')
  const [domainsText, setDomainsText] = useState(savedDomains)
  const [useBuiltInDomains, setUseBuiltInDomains] = useState(false)
  const { show: showToast } = useToast()

  const saveMutation = useMutation({
    mutationFn: () =>
      updateSettings({
        default_currency_code: currencyCode,
        default_timezone: timezone,
        primary_domain: primaryDomain || null,
        ...(useBuiltInDomains
          ? { project_domains: null }
          : domainsText !== savedDomains
            ? { project_domains: domainsText.split('\n').map((line) => line.trim()).filter(Boolean) }
            : {}),
        ip_allowlist: allowlistText
          .split('\n')
          .map((line) => line.trim())
          .filter(Boolean),
      }),
    onSuccess: (data) => {
      queryClient.setQueryData(['settings'], data)
      // The branding query carries the domain the New Project form reads.
      queryClient.invalidateQueries({ queryKey: ['branding'] })
      setDomainsText((data.project_domains ?? []).join('\n'))
      setUseBuiltInDomains(false)
      showToast('success', 'Organization settings saved')
    },
    // No onError toast -- `serverError` below already renders this inline.
  })

  const serverError = saveMutation.error instanceof ApiError ? saveMutation.error.message : null

  return (
    <form
      className="flex max-w-sm flex-col gap-3 text-sm"
      onSubmit={(e) => {
        e.preventDefault()
        saveMutation.mutate()
      }}
    >
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="default-currency">Default Currency Code</Label>
        <Input
          id="default-currency"
          value={currencyCode}
          maxLength={3}
          onChange={(e) => setCurrencyCode(e.target.value.toUpperCase())}
        />
        <p className="text-xs text-[var(--muted-foreground)]">
          3-letter ISO 4217 code (e.g. USD, GBP, EUR). Used as the default when a new project
          doesn't specify its own currency.
        </p>
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="default-timezone">Default Timezone</Label>
        <Input id="default-timezone" value={timezone} onChange={(e) => setTimezone(e.target.value)} />
        <p className="text-xs text-[var(--muted-foreground)]">
          IANA timezone name (e.g. UTC, Europe/London, Asia/Kolkata).
        </p>
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="primary-domain">Primary Insurance Domain</Label>
        <Select
          id="primary-domain"
          value={primaryDomain}
          onChange={(e) => setPrimaryDomain(e.target.value as TenantDomain | '')}
        >
          <option value="">Not specified</option>
          {TENANT_DOMAINS.map((d) => (
            <option key={d} value={d}>
              {tenantDomainLabel(d)}
            </option>
          ))}
        </Select>
        <p className="text-xs text-[var(--muted-foreground)]">
          Pre-selects the Domain when someone creates a new project, if it is in the list below.
        </p>
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="project-domains">Project Domains</Label>
        <Textarea
          id="project-domains"
          rows={5}
          aria-describedby="project-domains-help"
          value={domainsText}
          disabled={useBuiltInDomains}
          onChange={(e) => setDomainsText(e.target.value)}
        />
        <p id="project-domains-help" className="text-xs text-[var(--muted-foreground)]">
          One per line: the choices for a project&apos;s Domain. Leave empty if you do not use
          domains. Projects keep a domain you remove here until someone changes it.
        </p>
        {initial.project_domains_customised && (
          <label className="flex items-start gap-2">
            <input
              type="checkbox"
              className="mt-1"
              checked={useBuiltInDomains}
              onChange={(e) => setUseBuiltInDomains(e.target.checked)}
            />
            Go back to the built-in insurance list when saved
          </label>
        )}
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="ip-allowlist">IP Allowlist</Label>
        <Textarea
          id="ip-allowlist"
          rows={3}
          placeholder={'One IP or CIDR block per line, e.g.\n203.0.113.0/24'}
          value={allowlistText}
          onChange={(e) => setAllowlistText(e.target.value)}
        />
        <p className="text-xs text-[var(--muted-foreground)]">
          Leave empty for no restriction. <strong>Caution:</strong> if you set this, make sure your
          own current network is included. If you do lock yourself out, your platform
          administrator can restore access by clearing this tenant's allowlist from the Platform
          Administration console — this is the one recovery path, so know who your platform admin
          is before saving.
        </p>
      </div>
      <FormError>{serverError}</FormError>
      <div className="flex items-center gap-3">
        <Button type="submit" size="sm" disabled={saveMutation.isPending}>
          {saveMutation.isPending ? 'Saving…' : 'Save Changes'}
        </Button>
      </div>
    </form>
  )
}

// ADR-158: the hours a person can be allocated in a week, used for over-allocation warnings.
export function CapacityCard() {
  const queryClient = useQueryClient()
  const settingsQuery = useQuery({ queryKey: ['settings'], queryFn: getSettings })
  const { show: showToast } = useToast()
  const [value, setValue] = useState<string | null>(null)
  const saveMutation = useMutation({
    mutationFn: (hours: number) => updateSettings({ weekly_capacity_hours: hours }),
    onSuccess: (data) => {
      queryClient.setQueryData(['settings'], data)
      setValue(null)
      showToast('success', 'Weekly capacity saved')
    },
  })
  const serverError = saveMutation.error instanceof ApiError ? saveMutation.error.message : null
  const initial = settingsQuery.data
  if (!initial) return null
  const shown = value ?? String(Number(initial.weekly_capacity_hours ?? 40))
  const hours = Number(shown)
  return (
    <Card>
      <CardHeader>
        <CardTitle>Weekly Capacity</CardTitle>
      </CardHeader>
      <CardContent>
        <form
          className="flex max-w-xl flex-wrap items-end gap-3 text-sm"
          onSubmit={(e) => {
            e.preventDefault()
            saveMutation.mutate(hours)
          }}
        >
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="weekly-capacity">Hours a person can be allocated each week</Label>
            <Input id="weekly-capacity" type="number" min={1} max={168} step={0.5} className="w-28" value={shown} onChange={(e) => setValue(e.target.value)} />
          </div>
          <Button type="submit" size="sm" loading={saveMutation.isPending} disabled={!(hours >= 1 && hours <= 168) || value === null}>
            Save
          </Button>
          <p className="basis-full text-xs text-[var(--muted-foreground)]">
            One number for the whole organization. It does not account for holidays or leave; allocating beyond it only warns.
          </p>
          <FormError>{serverError}</FormError>
        </form>
      </CardContent>
    </Card>
  )
}

// ADR-156: whether a fix must be Verified before the defect can be Closed.
export function DefectRulesCard() {
  const queryClient = useQueryClient()
  const settingsQuery = useQuery({ queryKey: ['settings'], queryFn: getSettings })
  const { show: showToast } = useToast()
  const saveMutation = useMutation({
    mutationFn: (required: boolean) => updateSettings({ require_verify_before_close: required }),
    onSuccess: (data) => {
      queryClient.setQueryData(['settings'], data)
      showToast('success', 'Defect rules saved')
    },
  })
  const serverError = saveMutation.error instanceof ApiError ? saveMutation.error.message : null
  const initial = settingsQuery.data
  if (!initial) return null
  return (
    <Card>
      <CardHeader>
        <CardTitle>Defect Fixes</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-xl flex-col gap-3 text-sm">
          <label className="flex items-start gap-3">
            <input
              type="checkbox"
              className="mt-1"
              checked={!!initial.require_verify_before_close}
              disabled={saveMutation.isPending}
              onChange={(e) => saveMutation.mutate(e.target.checked)}
            />
            <span>
              <span className="font-medium">A fix must be Verified before the defect is Closed</span>
              <span className="block text-xs text-[var(--muted-foreground)]">
                A passed retest then marks the defect Verified, and someone closes it afterwards. Whoever marked a
                defect Fixed cannot verify or close that fix themselves unless they are an Admin.
              </span>
            </span>
          </label>
          <FormError>{serverError}</FormError>
        </div>
      </CardContent>
    </Card>
  )
}

// ADR-152: whether a new test run must say which environment and build it runs against.
export function TestRunRulesCard() {
  const queryClient = useQueryClient()
  const settingsQuery = useQuery({ queryKey: ['settings'], queryFn: getSettings })
  const { show: showToast } = useToast()
  const saveMutation = useMutation({
    mutationFn: (required: boolean) => updateSettings({ require_run_environment_build: required }),
    onSuccess: (data) => {
      queryClient.setQueryData(['settings'], data)
      queryClient.invalidateQueries({ queryKey: ['settings'] })
      showToast('success', 'Test run rules saved')
    },
  })
  const serverError = saveMutation.error instanceof ApiError ? saveMutation.error.message : null
  const initial = settingsQuery.data
  if (!initial) return null
  return (
    <Card>
      <CardHeader>
        <CardTitle>Test Runs</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-xl flex-col gap-3 text-sm">
          <label className="flex items-start gap-3">
            <input
              type="checkbox"
              className="mt-1"
              checked={!!initial.require_run_environment_build}
              disabled={saveMutation.isPending}
              onChange={(e) => saveMutation.mutate(e.target.checked)}
            />
            <span>
              <span className="font-medium">Require an environment and a build on every new test run</span>
              <span className="block text-xs text-[var(--muted-foreground)]">
                Runs already created are not changed; they show “Not recorded” until someone fills them in.
              </span>
            </span>
          </label>
          <FormError>{serverError}</FormError>
        </div>
      </CardContent>
    </Card>
  )
}

// ADR-093: two per-tenant switches (both off by default) that narrow what Testers see.
export function TesterVisibilityCard() {
  const queryClient = useQueryClient()
  const settingsQuery = useQuery({ queryKey: ['settings'], queryFn: getSettings })
  const { show: showToast } = useToast()
  const saveMutation = useMutation({
    mutationFn: (req: { testers_see_assigned_cases_only?: boolean; reports_hidden_from_testers?: boolean }) =>
      updateSettings(req),
    onSuccess: (data) => {
      queryClient.setQueryData(['settings'], data)
      queryClient.invalidateQueries({ queryKey: ['me'] })
      showToast('success', 'Tester visibility saved')
    },
  })
  const serverError = saveMutation.error instanceof ApiError ? saveMutation.error.message : null
  const initial = settingsQuery.data
  if (!initial) return null

  return (
    <Card>
      <CardHeader>
        <CardTitle>Tester Visibility</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-xl flex-col gap-4 text-sm">
          <p className="rounded-[var(--radius-control)] border border-[var(--border)] p-2 text-xs" role="note">
            Warning: changing these switches takes effect immediately for every Tester in your
            organization. Managers and Admins are not affected.
          </p>
          <label className="flex items-start gap-3">
            <input
              type="checkbox"
              className="mt-1"
              checked={initial.testers_see_assigned_cases_only}
              disabled={saveMutation.isPending}
              onChange={(e) => saveMutation.mutate({ testers_see_assigned_cases_only: e.target.checked })}
            />
            <span>
              <span className="font-medium">Testers see only test cases assigned to them</span>
              <span className="block text-xs text-[var(--muted-foreground)]">
                A Tester then sees only cases assigned to them, or placed in a test run assigned to
                them or started by them. Other cases disappear from lists, search, counts and
                exports, and open as not found.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-3">
            <input
              type="checkbox"
              className="mt-1"
              checked={initial.reports_hidden_from_testers}
              disabled={saveMutation.isPending}
              onChange={(e) => saveMutation.mutate({ reports_hidden_from_testers: e.target.checked })}
            />
            <span>
              <span className="font-medium">Hide Reports from Testers</span>
              <span className="block text-xs text-[var(--muted-foreground)]">
                Testers lose the Reports menu and the report pages. The Dashboard still works, but
                without the status chart and execution trend.
              </span>
            </span>
          </label>
          <FormError>{serverError}</FormError>
        </div>
      </CardContent>
    </Card>
  )
}
