import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Settings as SettingsIcon } from 'lucide-react'

import { downloadExport, getExportJob, requestExport } from '@/api/export'
import {
  createCustomFieldDefinition,
  createFieldOption,
  deleteCustomFieldDefinition,
  deleteFieldOption,
  listCustomFieldDefinitions,
  listFieldOptions,
  listStatusLabels,
  setStatusLabel,
  type CustomFieldEntityType,
  type CustomFieldType,
  type FieldKey,
} from '@/api/fieldCustomization'
import {
  createReportSchedule,
  deleteReportSchedule,
  listReportSchedules,
  updateReportSchedule,
  type ReportCadence,
} from '@/api/reportSchedules'
import { createScimToken, listScimTokens, revokeScimToken } from '@/api/scim'
import { createServiceToken, listServiceTokens, revokeServiceToken } from '@/api/serviceTokens'
import { ApiError } from '@/api/client'
import {
  getBranding,
  getLogoUrl,
  getSettings,
  getSubscription,
  getSubscriptionHistory,
  getSubscriptionUsage,
  listAvailablePlans,
  switchPlan,
  updateBranding,
  updateSettings,
  uploadLogo,
  type TenantBranding,
  type TenantSettings,
} from '@/api/settings'
import { getSsoConfig, updateSsoConfig } from '@/api/sso'
import { Badge } from '@/components/ui/badge'
import { PageHeader } from '@/components/ui/PageHeader'
import { Skeleton } from '@/components/ui/skeleton'
import { Button } from '@/components/ui/button'
import { useConfirm } from '@/components/ui/useConfirm'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { TENANT_DOMAINS, tenantDomainLabel, type TenantDomain } from '@/api/projects'
import { Label } from '@/components/ui/label'
import { Tabs } from '@/components/ui/tabs'
import { Textarea } from '@/components/ui/textarea'
import { humanizeActionCode } from '@/lib/labels'
import { useToast } from '@/lib/toast'
import { FormError } from '@/components/ui/form-field'

// Phase 1 (AI/SaaS vision roadmap): the tenant self-service settings
// mechanism (GAP-80 / SAAS-GAP-7), extended in Phase 3 (ADR-045) with the
// AI Test Case Generator's enable/disable toggle and API key. Future
// phases (notification preferences, branding) add their own fields here
// once each is separately approved.
// Split into tabs (was ~15 stacked sections on one long-scrolling page --
// each section kept its own existing Save button, unchanged; the tabs
// are purely a navigation/grouping layer on top, not a behavior change).
export function Settings() {
  const settingsQuery = useQuery({ queryKey: ['settings'], queryFn: getSettings })
  const forbidden = settingsQuery.error instanceof ApiError && settingsQuery.error.code === 'forbidden'

  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="Settings" description="Organization-wide configuration." />
      <Tabs
        items={[
          {
            key: 'general',
            label: 'General',
            content: (
              <Card>
                <CardHeader>
                  <CardTitle>Organization Settings</CardTitle>
                </CardHeader>
                <CardContent>
                  {forbidden ? (
                    <div className="flex flex-col items-center gap-3 py-10 text-center">
                      <SettingsIcon className="size-8 text-[var(--muted-foreground)]" />
                      <p className="max-w-sm text-sm text-[var(--muted-foreground)]">
                        Only an Administrator can view or change organization settings.
                      </p>
                    </div>
                  ) : settingsQuery.isLoading || !settingsQuery.data ? (
                    <div role="status" className="flex flex-col gap-2"><span className="sr-only">Loading</span><Skeleton className="h-4 w-48" /><Skeleton className="h-4 w-32" /></div>
                  ) : (
                    <SettingsForm initial={settingsQuery.data} />
                  )}
                </CardContent>
              </Card>
            ),
          },
          {
            key: 'branding',
            label: 'Branding',
            content: <BrandingCard />,
          },
          {
            key: 'fields',
            label: 'Fields',
            content: (
              <div className="flex flex-col gap-4">
                <FieldOptionsCard fieldKey="defect_severity" title="Defect Severities" />
                <FieldOptionsCard fieldKey="defect_priority" title="Defect Priorities" />
                <FieldOptionsCard fieldKey="test_case_priority" title="Test Case Priorities" />
                <FieldOptionsCard fieldKey="task_type" title="Task Types" />
                <FieldOptionsCard fieldKey="requirement_type" title="Requirement Types" />
                <FieldOptionsCard fieldKey="requirement_priority" title="Requirement Priorities" />
                <StatusLabelsCard entityType="defect" title="Defect Status Labels" />
                <StatusLabelsCard entityType="test_case" title="Test Case Status Labels" />
                <CustomFieldsCard entityType="test_case" title="Test Case Custom Fields" />
                <CustomFieldsCard entityType="defect" title="Defect Custom Fields" />
                <CustomFieldsCard entityType="requirement" title="Requirement Custom Fields" />
              </div>
            ),
          },
          {
            key: 'security',
            label: 'Security & SSO',
            content: <SsoCard />,
          },
          {
            key: 'integrations',
            label: 'Integrations',
            content: (
              <div className="flex flex-col gap-4">
                <ScimTokensCard />
                <ServiceTokensCard />
              </div>
            ),
          },
          {
            key: 'data',
            label: 'Data',
            content: (
              <div className="flex flex-col gap-4">
                <TesterVisibilityCard />
                <TestRunRulesCard />
                <DefectRulesCard />
                <CapacityCard />
                <AISettingsCard />
                <SubscriptionCard />
                <ExportCard />
                <ScheduledReportsCard />
              </div>
            ),
          },
        ]}
      />
    </div>
  )
}

// Tier 5 / ADR-055: severity/priority are tenant-configurable value sets
// (not a fixed enum any more) -- status, by contrast, gets only the
// display-label overlay below, never a value-set conversion.
function FieldOptionsCard({ fieldKey, title }: { fieldKey: FieldKey; title: string }) {
  const queryClient = useQueryClient()
  const optionsQuery = useQuery({
    queryKey: ['field-options', fieldKey],
    queryFn: () => listFieldOptions(fieldKey),
  })
  const forbidden = optionsQuery.error instanceof ApiError && optionsQuery.error.code === 'forbidden'
  const [code, setCode] = useState('')
  const { show: showToast } = useToast()
  const { ask, dialog: confirmDialog } = useConfirm()

  const createMutation = useMutation({
    mutationFn: () => createFieldOption({ field_key: fieldKey, code, label: code }),
    onSuccess: () => {
      setCode('')
      queryClient.invalidateQueries({ queryKey: ['field-options', fieldKey] })
      showToast('success', `"${title}" option added`)
    },
    // No onError toast -- `serverError` below already renders this inline.
  })
  const deleteMutation = useMutation({
    mutationFn: deleteFieldOption,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['field-options', fieldKey] })
      showToast('success', `"${title}" option removed`)
    },
    // No onError toast -- `serverError` below already renders this inline.
  })

  if (forbidden) return null

  const serverError =
    (createMutation.error ?? deleteMutation.error) instanceof ApiError
      ? ((createMutation.error ?? deleteMutation.error) as ApiError).message
      : null

  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-sm flex-col gap-3 text-sm">
          {confirmDialog}
          <ul className="flex flex-col gap-1.5">
            {optionsQuery.data?.map((option) => (
              <li
                key={option.id}
                className="flex items-center justify-between rounded-lg border border-[var(--border)] px-2 py-1"
              >
                <span>{option.label}</span>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={deleteMutation.isPending}
                  onClick={() =>
                    ask({
                      title: `Remove option “${option.label}”?`,
                      description: `It will no longer be offered for ${title.toLowerCase()}. Existing records that already use it are not changed.`,
                      confirmLabel: 'Remove option',
                      run: () => deleteMutation.mutateAsync(option.id),
                    })
                  }
                >
                  Remove
                </Button>
              </li>
            ))}
          </ul>
          <div className="flex items-center gap-2">
            <Input
              placeholder="New option name"
              aria-label="New option name"
              value={code}
              onChange={(e) => setCode(e.target.value)}
            />
            <Button
              type="button"
              size="sm"
              disabled={!code || createMutation.isPending}
              onClick={() => createMutation.mutate()}
            >
              Add
            </Button>
          </div>
          <FormError>{serverError}</FormError>
        </div>
      </CardContent>
    </Card>
  )
}

// Tier 5 / ADR-055: additive display-label overlay only -- the fixed
// status codes and their transition logic are never touched here.
function StatusLabelsCard({
  entityType,
  title,
}: {
  entityType: 'test_case' | 'defect'
  title: string
}) {
  const queryClient = useQueryClient()
  const labelsQuery = useQuery({
    queryKey: ['status-labels', entityType],
    queryFn: () => listStatusLabels(entityType),
  })
  const forbidden = labelsQuery.error instanceof ApiError && labelsQuery.error.code === 'forbidden'
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const { show: showToast } = useToast()

  const saveMutation = useMutation({
    mutationFn: (statusCode: string) => setStatusLabel(entityType, statusCode, drafts[statusCode] ?? null),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['status-labels', entityType] })
      showToast('success', 'Status label saved')
    },
    onError: () => showToast('error', 'Could not save that status label'),
  })

  if (forbidden) return null

  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-sm flex-col gap-2 text-sm">
          {labelsQuery.data?.map((entry) => (
            <div key={entry.status_code} className="flex items-center gap-2">
              <span className="w-32 shrink-0 text-xs text-[var(--muted-foreground)]">
                {entry.status_code}
              </span>
              <Input
                aria-label={`Label for ${entry.status_code}`}
                value={drafts[entry.status_code] ?? entry.label}
                onChange={(e) =>
                  setDrafts((prev) => ({ ...prev, [entry.status_code]: e.target.value }))
                }
              />
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={saveMutation.isPending}
                onClick={() => saveMutation.mutate(entry.status_code)}
              >
                Save
              </Button>
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  )
}

const CUSTOM_FIELD_TYPES: CustomFieldType[] = [
  'text',
  'number',
  'boolean',
  'date',
  'select',
  'multi_select',
]

// Tier 5 / ADR-055: tenant-defined custom fields. Values are read inline
// on the owning entity's own GET response and written through a dedicated
// endpoint -- there is no value-editing UI here, only field definitions.
function CustomFieldsCard({
  entityType,
  title,
}: {
  entityType: CustomFieldEntityType
  title: string
}) {
  const queryClient = useQueryClient()
  const definitionsQuery = useQuery({
    queryKey: ['custom-field-definitions', entityType],
    queryFn: () => listCustomFieldDefinitions(entityType),
  })
  const forbidden =
    definitionsQuery.error instanceof ApiError && definitionsQuery.error.code === 'forbidden'

  const [fieldKey, setFieldKey] = useState('')
  const [label, setLabel] = useState('')
  const [fieldType, setFieldType] = useState<CustomFieldType>('text')
  const [optionsText, setOptionsText] = useState('')
  const { show: showToast } = useToast()
  const { ask, dialog: confirmDialog } = useConfirm()

  const createMutation = useMutation({
    mutationFn: () =>
      createCustomFieldDefinition({
        entity_type: entityType,
        field_key: fieldKey,
        label,
        field_type: fieldType,
        options:
          fieldType === 'select' || fieldType === 'multi_select'
            ? optionsText
                .split(',')
                .map((o) => o.trim())
                .filter(Boolean)
            : undefined,
      }),
    onSuccess: () => {
      setFieldKey('')
      setLabel('')
      setOptionsText('')
      queryClient.invalidateQueries({ queryKey: ['custom-field-definitions', entityType] })
      showToast('success', 'Custom field added')
    },
    // No onError toast -- `serverError` below already renders this inline.
  })
  const deleteMutation = useMutation({
    mutationFn: deleteCustomFieldDefinition,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['custom-field-definitions', entityType] })
      showToast('success', 'Custom field removed')
    },
    // No onError toast -- `serverError` below already renders this inline.
  })

  if (forbidden) return null

  const serverError =
    (createMutation.error ?? deleteMutation.error) instanceof ApiError
      ? ((createMutation.error ?? deleteMutation.error) as ApiError).message
      : null

  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-md flex-col gap-3 text-sm">
          {confirmDialog}
          <ul className="flex flex-col gap-1.5">
            {definitionsQuery.data?.map((def) => (
              <li
                key={def.id}
                className="flex items-center justify-between rounded-lg border border-[var(--border)] px-2 py-1"
              >
                <span>
                  {def.label} <span className="text-xs text-[var(--muted-foreground)]">({def.field_type}{def.required ? ', required' : ''})</span>
                </span>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={deleteMutation.isPending}
                  onClick={() =>
                    ask({
                      title: `Remove custom field “${def.label}”?`,
                      description:
                        'The field definition is removed, and the values people entered for it on existing records are no longer shown. This cannot be undone.',
                      confirmLabel: 'Remove field',
                      run: () => deleteMutation.mutateAsync(def.id),
                    })
                  }
                >
                  Remove
                </Button>
              </li>
            ))}
          </ul>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${entityType}-field-key`}>Field Key (lowercase, no spaces)</Label>
            <Input
              id={`${entityType}-field-key`}
              value={fieldKey}
              onChange={(e) => setFieldKey(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${entityType}-field-label`}>Label</Label>
            <Input
              id={`${entityType}-field-label`}
              value={label}
              onChange={(e) => setLabel(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${entityType}-field-type`}>Type</Label>
            <Select
              id={`${entityType}-field-type`}
              value={fieldType}
              onChange={(e) => setFieldType(e.target.value as CustomFieldType)}
            >
              {CUSTOM_FIELD_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </Select>
          </div>
          {(fieldType === 'select' || fieldType === 'multi_select') && (
            <div className="flex flex-col gap-1.5">
              <Label htmlFor={`${entityType}-field-options`}>Options (comma-separated)</Label>
              <Input
                id={`${entityType}-field-options`}
                value={optionsText}
                onChange={(e) => setOptionsText(e.target.value)}
              />
            </div>
          )}
          <FormError>{serverError}</FormError>
          <Button
            type="button"
            size="sm"
            disabled={!fieldKey || !label || createMutation.isPending}
            onClick={() => createMutation.mutate()}
          >
            Add Field
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}

// Tier 1 / ADR-053: read-only -- assignment is platform-admin-only
// (schema/admin-assignment only, no payment gateway).
const SUBSCRIPTION_STATUS_TONE = {
  trialing: 'neutral',
  active: 'positive',
  past_due: 'critical',
  canceled: 'critical',
} as const

function UsageBar({ label, used, limit }: { label: string; used: number; limit: number | null }) {
  const pct = limit ? Math.min(100, Math.round((used / limit) * 100)) : 0
  return (
    <div className="flex flex-col gap-1">
      <div className="flex justify-between text-xs text-[var(--muted-foreground)]">
        <span>{label}</span>
        <span>
          {used}
          {limit !== null ? ` / ${limit}` : ' (unlimited)'}
        </span>
      </div>
      {limit !== null && (
        <div className="h-1.5 w-full rounded-full bg-[var(--muted)]">
          <div
            className="h-1.5 rounded-full bg-[var(--primary)]"
            style={{ width: `${pct}%` }}
          />
        </div>
      )}
    </div>
  )
}

// Pass 2 (ADR-064): self-serve plan browsing/switching, schema + UI only --
// no payment gateway. Switching changes Subscription.plan_id immediately;
// there is no checkout, so the UI must say that plainly rather than imply
// a real billing transaction occurred.
function SubscriptionCard() {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const subscriptionQuery = useQuery({ queryKey: ['subscription'], queryFn: getSubscription })
  const plansQuery = useQuery({ queryKey: ['subscription-plans'], queryFn: listAvailablePlans })
  const usageQuery = useQuery({ queryKey: ['subscription-usage'], queryFn: getSubscriptionUsage })
  const historyQuery = useQuery({
    queryKey: ['subscription-history'],
    queryFn: getSubscriptionHistory,
  })
  const forbidden =
    subscriptionQuery.error instanceof ApiError && subscriptionQuery.error.code === 'forbidden'

  const switchMutation = useMutation({
    mutationFn: (planCode: string) => switchPlan(planCode),
    onSuccess: (data) => {
      queryClient.setQueryData(['subscription'], data)
      queryClient.invalidateQueries({ queryKey: ['subscription-usage'] })
      queryClient.invalidateQueries({ queryKey: ['subscription-history'] })
      showToast('success', `Switched to the ${data.plan.name} plan`)
    },
    onError: (err) => {
      if (err instanceof ApiError) showToast('error', err.message)
    },
  })

  if (forbidden) return null

  return (
    <Card>
      <CardHeader>
        <CardTitle>Subscription</CardTitle>
      </CardHeader>
      <CardContent>
        {subscriptionQuery.isLoading || !subscriptionQuery.data ? (
          <div role="status" className="flex flex-col gap-2"><span className="sr-only">Loading</span><Skeleton className="h-4 w-48" /><Skeleton className="h-4 w-32" /></div>
        ) : (
          <div className="flex flex-col gap-5 text-sm">
            <div className="flex items-center gap-2">
              <span className="font-medium">{subscriptionQuery.data.plan.name}</span>
              <Badge tone={SUBSCRIPTION_STATUS_TONE[subscriptionQuery.data.status]}>
                {subscriptionQuery.data.status}
              </Badge>
            </div>

            {usageQuery.data && (
              <div className="flex max-w-sm flex-col gap-3">
                <UsageBar
                  label="Seats"
                  used={usageQuery.data.seat_count}
                  limit={usageQuery.data.seat_limit}
                />
                <UsageBar
                  label="Storage (MB)"
                  used={usageQuery.data.storage_used_mb}
                  limit={usageQuery.data.storage_limit_mb}
                />
                <UsageBar
                  label="AI requests this month"
                  used={usageQuery.data.ai_requests_this_period}
                  limit={usageQuery.data.ai_monthly_request_limit}
                />
              </div>
            )}

            <div>
              <p className="mb-2 text-xs font-medium text-[var(--muted-foreground)]">
                Available plans
              </p>
              <p className="mb-2 text-xs text-[var(--muted-foreground)]">
                No payment required — plan changes take effect immediately.
              </p>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {plansQuery.data?.map((plan) => {
                  const isCurrent = plan.code === subscriptionQuery.data?.plan.code
                  return (
                    <div
                      key={plan.id}
                      className={`flex flex-col gap-2 rounded-lg border p-3 ${
                        isCurrent
                          ? 'border-[var(--primary)] bg-[var(--muted)]'
                          : 'border-[var(--border)]'
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-medium">{plan.name}</span>
                        {isCurrent && <Badge tone="positive">Current</Badge>}
                      </div>
                      <ul className="flex flex-col gap-0.5 text-xs text-[var(--muted-foreground)]">
                        <li>Seats: {plan.seat_limit ?? 'Unlimited'}</li>
                        <li>Storage: {plan.storage_limit_mb ?? 'Unlimited'} MB</li>
                        <li>AI requests/mo: {plan.ai_monthly_request_limit ?? 'Unlimited'}</li>
                      </ul>
                      {!isCurrent && (
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={switchMutation.isPending}
                          onClick={() => switchMutation.mutate(plan.code)}
                        >
                          Switch to this plan
                        </Button>
                      )}
                    </div>
                  )
                })}
              </div>
            </div>

            {historyQuery.data && historyQuery.data.length > 0 && (
              <div>
                <p className="mb-2 text-xs font-medium text-[var(--muted-foreground)]">
                  Plan change history
                </p>
                <ul className="flex flex-col gap-1 text-xs text-[var(--muted-foreground)]">
                  {historyQuery.data.map((entry) => (
                    <li key={entry.id}>
                      {new Date(entry.created_at).toLocaleString()} —{' '}
                      {humanizeActionCode(entry.action)}
                      {entry.metadata?.to_plan_code
                        ? ` → ${String(entry.metadata.to_plan_code)}`
                        : ''}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  )
}

function SettingsForm({ initial }: { initial: TenantSettings }) {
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

// Phase 3 (AI/SaaS vision roadmap): tenant-level AI enable/disable + the
// Gemini API key, reusing this same settings mechanism rather than a
// second one. The key is write-only -- the server never returns it, only
// whether one is configured.
export function AISettingsCard() {
  const settingsQuery = useQuery({ queryKey: ['settings'], queryFn: getSettings })
  const forbidden = settingsQuery.error instanceof ApiError && settingsQuery.error.code === 'forbidden'

  if (forbidden || settingsQuery.isLoading || !settingsQuery.data) {
    return null
  }

  return <AISettingsForm initial={settingsQuery.data} />
}

// ADR-158: the hours a person can be allocated in a week, used for over-allocation warnings.
function CapacityCard() {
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
function DefectRulesCard() {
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
function TestRunRulesCard() {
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
function TesterVisibilityCard() {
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
          <p className="rounded-md border border-[var(--border)] p-2 text-xs" role="note">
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

function AISettingsForm({ initial }: { initial: TenantSettings }) {
  const queryClient = useQueryClient()
  const [apiKeyInput, setApiKeyInput] = useState('')
  const { show: showToast } = useToast()

  const saveMutation = useMutation({
    mutationFn: (req: { ai_enabled?: boolean; ai_api_key?: string }) => updateSettings(req),
    onSuccess: (data) => {
      queryClient.setQueryData(['settings'], data)
      setApiKeyInput('')
      showToast('success', 'AI settings saved')
    },
    // No onError toast -- `serverError` below already renders this inline.
  })

  const serverError = saveMutation.error instanceof ApiError ? saveMutation.error.message : null

  return (
    <Card>
      <CardHeader>
        <CardTitle>AI Test Case Generator</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-sm flex-col gap-3 text-sm">
          <p className="text-xs text-[var(--muted-foreground)]">
            Provider: <span className="font-medium">{initial.ai_provider}</span>. Lets a project
            member generate draft test cases from a requirement — every generated case is created
            as a normal draft that still needs human review and approval before it counts for
            anything.
          </p>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="ai-api-key">Gemini API Key</Label>
            <Input
              id="ai-api-key"
              type="password"
              placeholder={initial.ai_api_key_configured ? 'Configured — enter a new key to replace' : 'Not configured'}
              value={apiKeyInput}
              onChange={(e) => setApiKeyInput(e.target.value)}
            />
            <div className="flex items-center gap-2">
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={!apiKeyInput || saveMutation.isPending}
                onClick={() => saveMutation.mutate({ ai_api_key: apiKeyInput })}
              >
                Save Key
              </Button>
              {initial.ai_api_key_configured && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={saveMutation.isPending}
                  onClick={() => saveMutation.mutate({ ai_api_key: '' })}
                >
                  Clear Key
                </Button>
              )}
            </div>
          </div>
          <div className="flex items-center gap-3">
            <Button
              type="button"
              size="sm"
              disabled={saveMutation.isPending}
              onClick={() => saveMutation.mutate({ ai_enabled: !initial.ai_enabled })}
            >
              {initial.ai_enabled ? 'Disable AI Generation' : 'Enable AI Generation'}
            </Button>
            <span className="text-xs text-[var(--muted-foreground)]">
              Currently {initial.ai_enabled ? 'enabled' : 'disabled'}.
            </span>
          </div>
          <FormError>{serverError}</FormError>
        </div>
      </CardContent>
    </Card>
  )
}

// Tier 4 / ADR-054: tenant branding (PV-11.4) -- reuses this same
// settings mechanism and Tier 1's storage abstraction for the logo.
function BrandingCard() {
  const brandingQuery = useQuery({ queryKey: ['branding'], queryFn: getBranding })
  const forbidden = brandingQuery.error instanceof ApiError && brandingQuery.error.code === 'forbidden'
  if (forbidden || brandingQuery.isLoading || !brandingQuery.data) return null
  return <BrandingForm initial={brandingQuery.data} />
}

function BrandingForm({ initial }: { initial: TenantBranding }) {
  const queryClient = useQueryClient()
  const [displayName, setDisplayName] = useState(initial.display_name ?? '')
  const [primaryColor, setPrimaryColor] = useState(initial.primary_color ?? '')
  const { show: showToast } = useToast()

  const saveMutation = useMutation({
    mutationFn: () => updateBranding({ display_name: displayName, primary_color: primaryColor }),
    onSuccess: (data) => {
      queryClient.setQueryData(['branding'], data)
      showToast('success', 'Branding saved')
    },
    // No onError toast -- `serverError` below already renders this inline.
  })

  const logoMutation = useMutation({
    mutationFn: (file: File) => uploadLogo(file),
    onSuccess: (data) => {
      queryClient.setQueryData(['branding'], data)
      showToast('success', 'Logo uploaded')
    },
    // No onError toast -- `serverError` below already renders this inline.
  })

  const serverError =
    (saveMutation.error ?? logoMutation.error) instanceof ApiError
      ? ((saveMutation.error ?? logoMutation.error) as ApiError).message
      : null

  return (
    <Card>
      <CardHeader>
        <CardTitle>Branding</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-sm flex-col gap-3 text-sm">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="brand-name">Display Name</Label>
            <Input id="brand-name" value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="brand-color">Primary Color</Label>
            <Input
              id="brand-color"
              type="color"
              className="h-9 w-16 p-1"
              value={primaryColor || '#1a2b3c'}
              onChange={(e) => setPrimaryColor(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="brand-logo">Logo</Label>
            {initial.has_logo && (
              <img src={getLogoUrl()} alt="Organization logo" height={40} decoding="async" className="h-10 w-auto" />
            )}
            <input
              id="brand-logo"
              type="file"
              accept="image/png,image/jpeg,image/svg+xml,image/webp"
              onChange={(e) => {
                const file = e.target.files?.[0]
                if (file) logoMutation.mutate(file)
              }}
            />
          </div>
          <FormError>{serverError}</FormError>
          <div className="flex items-center gap-3">
            <Button type="button" size="sm" disabled={saveMutation.isPending} onClick={() => saveMutation.mutate()}>
              {saveMutation.isPending ? 'Saving…' : 'Save Branding'}
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>
  )
}

// Tier 4 / ADR-054: tenant SSO (OIDC) configuration (PV-11.1). SAML is
// deliberately out of scope -- see ADR-054.
function SsoCard() {
  const ssoQuery = useQuery({ queryKey: ['sso-config'], queryFn: getSsoConfig })
  const forbidden = ssoQuery.error instanceof ApiError && ssoQuery.error.code === 'forbidden'
  if (forbidden) return null

  return (
    <Card>
      <CardHeader>
        <CardTitle>Single Sign-On (OIDC)</CardTitle>
      </CardHeader>
      <CardContent>
        {ssoQuery.isLoading || !ssoQuery.data ? (
          <div role="status" className="flex flex-col gap-2"><span className="sr-only">Loading</span><Skeleton className="h-4 w-48" /><Skeleton className="h-4 w-32" /></div>
        ) : (
          <SsoForm initial={ssoQuery.data} />
        )}
      </CardContent>
    </Card>
  )
}

function SsoForm({
  initial,
}: {
  initial: { enabled: boolean; issuer: string | null; client_id: string | null; default_role_code: string }
}) {
  const queryClient = useQueryClient()
  const [enabled, setEnabled] = useState(initial.enabled)
  const [issuer, setIssuer] = useState(initial.issuer ?? '')
  const [clientId, setClientId] = useState(initial.client_id ?? '')
  const [clientSecret, setClientSecret] = useState('')
  const [defaultRole, setDefaultRole] = useState(initial.default_role_code)
  const { show: showToast } = useToast()

  const saveMutation = useMutation({
    mutationFn: () =>
      updateSsoConfig({
        enabled,
        issuer,
        client_id: clientId,
        client_secret: clientSecret || undefined,
        default_role_code: defaultRole,
      }),
    onSuccess: (data) => {
      queryClient.setQueryData(['sso-config'], data)
      setClientSecret('')
      showToast('success', 'SSO settings saved')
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
      <p className="text-xs text-[var(--muted-foreground)]">
        OIDC only (SAML is not yet supported). A successful SSO login does not require this app's
        own MFA code — the identity provider is treated as the trust anchor.
      </p>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="sso-issuer">Issuer URL</Label>
        <Input
          id="sso-issuer"
          value={issuer}
          placeholder="https://idp.example.com"
          onChange={(e) => setIssuer(e.target.value)}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="sso-client-id">Client ID</Label>
        <Input id="sso-client-id" value={clientId} onChange={(e) => setClientId(e.target.value)} />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="sso-client-secret">Client Secret</Label>
        <Input
          id="sso-client-secret"
          type="password"
          placeholder={initial.client_id ? 'Configured — enter a new value to replace' : 'Not configured'}
          value={clientSecret}
          onChange={(e) => setClientSecret(e.target.value)}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="sso-default-role">Default Role for New SSO Users</Label>
        <Input id="sso-default-role" value={defaultRole} onChange={(e) => setDefaultRole(e.target.value)} />
      </div>
      <FormError>{serverError}</FormError>
      <div className="flex items-center gap-3">
        <Button
          type="button"
          size="sm"
          variant={enabled ? 'outline' : 'default'}
          onClick={() => setEnabled((v) => !v)}
        >
          {enabled ? 'Enabled — click to disable' : 'Disabled — click to enable'}
        </Button>
      </div>
      <div className="flex items-center gap-3">
        <Button type="submit" size="sm" disabled={saveMutation.isPending}>
          {saveMutation.isPending ? 'Saving…' : 'Save SSO Settings'}
        </Button>
      </div>
    </form>
  )
}

// Tier 4 / ADR-054: SCIM 2.0 provisioning (PV-11.2) -- Users only, token
// management. **Validated against the SCIM spec's own shapes in tests,
// not a real IdP's SCIM client** -- see ADR-054.
function ScimTokensCard() {
  const queryClient = useQueryClient()
  const tokensQuery = useQuery({ queryKey: ['scim-tokens'], queryFn: listScimTokens })
  const forbidden = tokensQuery.error instanceof ApiError && tokensQuery.error.code === 'forbidden'
  const [justCreated, setJustCreated] = useState<string | null>(null)
  const { show: showToast } = useToast()
  const { ask, dialog: confirmDialog } = useConfirm()

  const createMutation = useMutation({
    mutationFn: createScimToken,
    onSuccess: (data) => {
      setJustCreated(data.token)
      queryClient.invalidateQueries({ queryKey: ['scim-tokens'] })
      showToast('success', 'SCIM token created')
    },
    onError: () => showToast('error', 'Could not create a SCIM token'),
  })

  const revokeMutation = useMutation({
    mutationFn: revokeScimToken,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['scim-tokens'] })
      showToast('success', 'SCIM token revoked')
    },
    onError: () => showToast('error', 'Could not revoke that SCIM token'),
  })

  if (forbidden) return null

  return (
    <Card>
      <CardHeader>
        <CardTitle>SCIM Provisioning</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-md flex-col gap-3 text-sm">
          {confirmDialog}
          <p className="text-xs text-[var(--muted-foreground)]">
            Lets an identity provider create, update, and deactivate users automatically. Point
            your IdP's SCIM client at this tenant's SCIM base URL with one of the bearer tokens
            below.
          </p>
          {justCreated && (
            <div className="rounded-lg border border-[var(--border)] bg-[var(--muted)] p-2">
              <p className="text-xs text-[var(--muted-foreground)]">
                Copy this token now — it will not be shown again:
              </p>
              <p className="break-all font-mono text-xs">{justCreated}</p>
            </div>
          )}
          <Button type="button" size="sm" disabled={createMutation.isPending} onClick={() => createMutation.mutate()}>
            {createMutation.isPending ? 'Creating…' : 'Create New Token'}
          </Button>
          <ul className="flex flex-col gap-2">
            {tokensQuery.data?.map((token) => (
              <li
                key={token.id}
                className="flex items-center justify-between rounded-lg border border-[var(--border)] px-2 py-1"
              >
                <span className="text-xs text-[var(--muted-foreground)]">
                  Created {new Date(token.created_at).toLocaleDateString()}
                  {token.revoked_at && ' — revoked'}
                </span>
                {!token.revoked_at && (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={revokeMutation.isPending}
                    onClick={() =>
                      ask({
                        title: 'Revoke this SCIM token?',
                        description: `The token created ${new Date(token.created_at).toLocaleDateString()} stops working immediately. Your identity provider will be unable to provision users until you give it a new token. This cannot be undone.`,
                        confirmLabel: 'Revoke token',
                        run: () => revokeMutation.mutateAsync(token.id),
                      })
                    }
                  >
                    Revoke
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </div>
      </CardContent>
    </Card>
  )
}

// Post-gap-closure pass / ADR-059: machine-to-machine auth plane for
// CI/CD result ingestion (PV-5, GAP-73) -- a third, deliberately narrow
// auth plane alongside the session cookie and platform-admin Basic auth.
// Mirrors ScimTokensCard above exactly, plus a name field and visible
// scope (only "ci_results" exists today).
function ServiceTokensCard() {
  const queryClient = useQueryClient()
  const tokensQuery = useQuery({ queryKey: ['service-tokens'], queryFn: listServiceTokens })
  const forbidden = tokensQuery.error instanceof ApiError && tokensQuery.error.code === 'forbidden'
  const [name, setName] = useState('')
  const [justCreated, setJustCreated] = useState<string | null>(null)
  const { show: showToast } = useToast()
  const { ask, dialog: confirmDialog } = useConfirm()

  const createMutation = useMutation({
    mutationFn: () => createServiceToken(name),
    onSuccess: (data) => {
      setJustCreated(data.raw_value)
      setName('')
      queryClient.invalidateQueries({ queryKey: ['service-tokens'] })
      showToast('success', 'Service token created')
    },
    onError: () => showToast('error', 'Could not create a service token'),
  })

  const revokeMutation = useMutation({
    mutationFn: revokeServiceToken,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['service-tokens'] })
      showToast('success', 'Service token revoked')
    },
    onError: () => showToast('error', 'Could not revoke that service token'),
  })

  if (forbidden) return null

  return (
    <Card>
      <CardHeader>
        <CardTitle>CI/CD Integration Tokens</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-md flex-col gap-3 text-sm">
          {confirmDialog}
          <p className="text-xs text-[var(--muted-foreground)]">
            Lets a CI job report test results directly into this tenant's test runs, authenticated
            by a bearer token scoped to result ingestion only.
          </p>
          {justCreated && (
            <div className="rounded-lg border border-[var(--border)] bg-[var(--muted)] p-2">
              <p className="text-xs text-[var(--muted-foreground)]">
                Copy this token now — it will not be shown again:
              </p>
              <p className="break-all font-mono text-xs">{justCreated}</p>
            </div>
          )}
          <div className="flex gap-2">
            <Input
              placeholder="Token name (e.g. GitHub Actions)"
              aria-label="Token name"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <Button
              type="button"
              size="sm"
              disabled={createMutation.isPending || !name.trim()}
              onClick={() => createMutation.mutate()}
            >
              {createMutation.isPending ? 'Creating…' : 'Create Token'}
            </Button>
          </div>
          <ul className="flex flex-col gap-2">
            {tokensQuery.data?.map((token) => (
              <li
                key={token.id}
                className="flex items-center justify-between rounded-lg border border-[var(--border)] px-2 py-1"
              >
                <span className="text-xs text-[var(--muted-foreground)]">
                  {token.name} — created {new Date(token.created_at).toLocaleDateString()}
                  {token.revoked_at && ' — revoked'}
                </span>
                {!token.revoked_at && (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={revokeMutation.isPending}
                    onClick={() =>
                      ask({
                        title: `Revoke token “${token.name}”?`,
                        description:
                          'Any CI job using this token will immediately stop being able to report results. This cannot be undone.',
                        confirmLabel: 'Revoke token',
                        run: () => revokeMutation.mutateAsync(token.id),
                      })
                    }
                  >
                    Revoke
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </div>
      </CardContent>
    </Card>
  )
}

// Tier 4 / ADR-054: tenant-wide data export (PV-11.5), distinct from the
// existing per-user GDPR-erase action. Runs through Tier 1's background
// job queue rather than blocking the request.
function ExportCard() {
  const [jobId, setJobId] = useState<string | null>(null)
  const { show: showToast } = useToast()

  const requestMutation = useMutation({
    mutationFn: requestExport,
    onSuccess: (data) => {
      setJobId(data.job_id)
      showToast('success', 'Export requested -- this may take a moment to generate')
    },
    onError: () => showToast('error', 'Could not request an export'),
  })

  const jobQuery = useQuery({
    queryKey: ['export-job', jobId],
    queryFn: () => getExportJob(jobId as string),
    enabled: jobId !== null,
    refetchInterval: (query) =>
      query.state.data?.status === 'queued' || query.state.data?.status === 'running' ? 1500 : false,
  })

  const forbidden = requestMutation.error instanceof ApiError && requestMutation.error.code === 'forbidden'
  if (forbidden) return null

  return (
    <Card>
      <CardHeader>
        <CardTitle>Export Organization Data</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-sm flex-col gap-3 text-sm">
          <p className="text-xs text-[var(--muted-foreground)]">
            Generates a downloadable archive of everything this organization owns — test cases,
            defects, requirements, and more. Attachment files are listed by reference, not
            included as bytes.
          </p>
          <Button type="button" size="sm" disabled={requestMutation.isPending} onClick={() => requestMutation.mutate()}>
            {requestMutation.isPending ? 'Requesting…' : 'Request Export'}
          </Button>
          {jobQuery.data && (
            <div className="flex items-center gap-2">
              <Badge
                tone={
                  jobQuery.data.status === 'succeeded'
                    ? 'positive'
                    : jobQuery.data.status === 'failed'
                      ? 'critical'
                      : 'neutral'
                }
              >
                {jobQuery.data.status}
              </Badge>
              {jobQuery.data.status === 'succeeded' && (
                <Button type="button" size="sm" variant="outline" onClick={() => downloadExport(jobQuery.data!.id)}>
                  Download
                </Button>
              )}
            </div>
          )}
        </div>
      </CardContent>
    </Card>
  )
}

// Pass 4 (ADR-065): recurring compliance-report email delivery, built on
// the existing DB-backed worker's periodic-sweep pattern -- no new
// scheduler infra.
function ScheduledReportsCard() {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const { ask, dialog: confirmDialog } = useConfirm()
  const [cadence, setCadence] = useState<ReportCadence>('weekly')
  const [emails, setEmails] = useState('')

  const schedulesQuery = useQuery({ queryKey: ['report-schedules'], queryFn: listReportSchedules })
  const forbidden = schedulesQuery.error instanceof ApiError && schedulesQuery.error.code === 'forbidden'

  const createMutation = useMutation({
    mutationFn: () =>
      createReportSchedule({
        cadence,
        recipient_emails: emails.split(',').map((e) => e.trim()).filter(Boolean),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['report-schedules'] })
      setEmails('')
      showToast('success', 'Scheduled report created')
    },
    onError: () => showToast('error', 'Could not create the scheduled report — check the email addresses'),
  })

  const toggleMutation = useMutation({
    mutationFn: ({ id, enabled }: { id: string; enabled: boolean }) =>
      updateReportSchedule(id, { enabled }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['report-schedules'] })
      showToast('success', 'Schedule updated')
    },
    onError: () => showToast('error', 'Could not update the schedule'),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteReportSchedule(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['report-schedules'] })
      showToast('success', 'Schedule deleted')
    },
    onError: () => showToast('error', 'Could not delete the schedule'),
  })

  if (forbidden) return null

  return (
    <Card>
      <CardHeader>
        <CardTitle>Scheduled Reports</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex flex-col gap-4 text-sm">
          {confirmDialog}
          <p className="text-xs text-[var(--muted-foreground)]">
            Automatically emails the compliance report (as a PDF) to the recipients below, on the
            cadence you choose.
          </p>

          <div className="flex flex-col gap-2">
            {schedulesQuery.data?.map((s) => (
              <div
                key={s.id}
                className="flex items-center justify-between rounded-md border border-[var(--border)] p-2"
              >
                <div className="flex flex-col">
                  <span className="font-medium capitalize">{s.cadence}</span>
                  <span className="text-xs text-[var(--muted-foreground)]">
                    {s.recipient_emails.join(', ')}
                  </span>
                  {s.last_run_at && (
                    <span className="text-xs text-[var(--muted-foreground)]">
                      Last sent {new Date(s.last_run_at).toLocaleString()}
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <Badge tone={s.enabled ? 'positive' : 'neutral'}>
                    {s.enabled ? 'Enabled' : 'Paused'}
                  </Badge>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => toggleMutation.mutate({ id: s.id, enabled: !s.enabled })}
                  >
                    {s.enabled ? 'Pause' : 'Resume'}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={deleteMutation.isPending}
                    onClick={() =>
                      ask({
                        title: `Delete the ${s.cadence} scheduled report?`,
                        description: `Reports will stop being emailed to ${s.recipient_emails.join(', ')}. This cannot be undone; use Pause if you may want it back.`,
                        confirmLabel: 'Delete schedule',
                        run: () => deleteMutation.mutateAsync(s.id),
                      })
                    }
                  >
                    Delete
                  </Button>
                </div>
              </div>
            ))}
            {schedulesQuery.data?.length === 0 && (
              <p className="text-xs text-[var(--muted-foreground)]">No scheduled reports yet.</p>
            )}
          </div>

          <div className="flex flex-col gap-2 border-t border-[var(--border)] pt-3">
            <Label htmlFor="schedule-cadence">Cadence</Label>
            <Select
              id="schedule-cadence"
              value={cadence}
              onChange={(e) => setCadence(e.target.value as ReportCadence)}
            >
              <option value="daily">Daily</option>
              <option value="weekly">Weekly</option>
              <option value="monthly">Monthly</option>
            </Select>
            <Label htmlFor="schedule-emails">Recipients (comma-separated)</Label>
            <Input
              id="schedule-emails"
              value={emails}
              onChange={(e) => setEmails(e.target.value)}
              placeholder="qa-lead@example.com, manager@example.com"
            />
            <Button
              type="button"
              size="sm"
              disabled={createMutation.isPending || emails.trim() === ''}
              onClick={() => createMutation.mutate()}
            >
              {createMutation.isPending ? 'Creating…' : 'Add Schedule'}
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>
  )
}
