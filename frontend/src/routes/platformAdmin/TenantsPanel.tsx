import { LoadingBlock } from '@/components/ui/skeleton'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError } from '@/api/client'
import { TENANT_DOMAINS, tenantDomainLabel, type TenantDomain } from '@/api/projects'
import { assignTenantSubscription, createTenant, listPlans, listTenants, updateTenantBrandRename, updateTenantDataRegion, updateTenantStatus, type Tenant, type TenantStatus } from '@/api/platformAdmin'
import { FilterBar } from '@/components/table/FilterBar'
import { ResponsiveTable, type ResponsiveColumn } from '@/components/table/ResponsiveTable'
import { ErrorState } from '@/components/ui/empty-state'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/confirm-dialog'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { PasswordInput } from '@/components/ui/password-input'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { useToast } from '@/lib/toast'
import { FormError } from '@/components/ui/form-field'
import { PAGE_SIZE, PASSWORD_HINT, REGION_OPTIONS, StatusBadge } from '@/routes/platformAdmin/adminShared'
import { formatDay } from '@/lib/formatWhen'

export function TenantsPanel() {
  const queryClient = useQueryClient()
  const [createOpen, setCreateOpen] = useState(false)
  const [planTarget, setPlanTarget] = useState<Tenant | null>(null)
  const [confirmTarget, setConfirmTarget] = useState<{
    tenant: Tenant
    status: TenantStatus
  } | null>(null)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState<TenantStatus | ''>('')
  const [page, setPage] = useState(1)
  const { show: showToast } = useToast()

  const tenantsQuery = useQuery({
    queryKey: ['platform-tenants', search, statusFilter, page],
    queryFn: () => listTenants({ search, status: statusFilter, page, page_size: PAGE_SIZE }),
  })

  const total = tenantsQuery.data?.total ?? 0
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))

  const statusMutation = useMutation({
    mutationFn: ({ id, status }: { id: string; status: TenantStatus }) =>
      updateTenantStatus(id, status),
    onSuccess: (_data, vars) => {
      queryClient.invalidateQueries({ queryKey: ['platform-tenants'] })
      showToast('success', `Tenant ${vars.status}`)
      setConfirmTarget(null)
    },
    onError: () => showToast('error', 'Could not update that tenant’s status'),
  })

  // Tier 4 / ADR-054: data residency readiness (PV-11.6) -- metadata
  // only, platform-admin-only to change.
  const brandRenameMutation = useMutation({
    mutationFn: ({ id, allowed }: { id: string; allowed: boolean }) => updateTenantBrandRename(id, allowed),
    onSuccess: (_data, vars) => {
      queryClient.invalidateQueries({ queryKey: ['platform-tenants'] })
      showToast('success', vars.allowed ? 'Renaming allowed for this organization' : 'Renaming locked for this organization')
    },
    onError: () => showToast('error', 'Could not update the rename permission'),
  })

  const dataRegionMutation = useMutation({
    mutationFn: ({ id, dataRegion }: { id: string; dataRegion: string }) =>
      updateTenantDataRegion(id, dataRegion),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['platform-tenants'] })
      showToast('success', 'Data region updated')
    },
    onError: () => showToast('error', 'Could not update the data region'),
  })

  function requestStatusChange(tenant: Tenant, status: TenantStatus) {
    // Approve is a reversible, low-risk transition; suspend/inactive are
    // the ones that immediately log every signed-in user at that tenant
    // out, so those are the ones that get a confirmation step.
    if (status === 'suspended' || status === 'inactive') {
      setConfirmTarget({ tenant, status })
    } else {
      statusMutation.mutate({ id: tenant.id, status })
    }
  }

  const tenantColumns: ResponsiveColumn<Tenant>[] = [
    {
      key: 'tenant',
      header: 'Tenant',
      card: 'title',
      cell: (t) => (
        <>
          <div className="font-medium">{t.name}</div>
          <div className="font-mono text-xs text-[var(--muted-foreground)]">{t.id}</div>
        </>
      ),
      cardCell: (t) => (
        <>
          <p className="break-words py-1 text-base font-medium leading-snug">{t.name}</p>
          <p className="break-all font-mono text-xs text-[var(--muted-foreground)]">{t.id}</p>
        </>
      ),
    },
    {
      key: 'status',
      header: 'Status',
      card: 'badge',
      cell: (t) => <StatusBadge status={t.status} />,
    },
    {
      key: 'domain',
      header: 'Domain',
      cardLabel: 'Insurance domain',
      tdClassName: 'text-[var(--muted-foreground)]',
      cell: (t) => t.primary_domain ?? '—',
    },
    {
      key: 'region',
      header: 'Region',
      cardLabel: 'Data region',
      cell: (t) => (
        <Select
          aria-label={`Data region for ${t.name}`}
          className="h-8 w-24 px-2 py-0.5 text-xs max-md:h-11 max-md:w-full max-md:text-base"
          value={t.data_region}
          disabled={dataRegionMutation.isPending}
          onChange={(e) => dataRegionMutation.mutate({ id: t.id, dataRegion: e.target.value })}
        >
          {REGION_OPTIONS.includes(t.data_region) ? null : (
            <option value={t.data_region}>{t.data_region}</option>
          )}
          {REGION_OPTIONS.map((r) => (
            <option key={r} value={r}>
              {r}
            </option>
          ))}
        </Select>
      ),
    },
    {
      key: 'rename',
      header: 'App rename',
      cardLabel: 'Organization may rename the app',
      cell: (t) => (
        <label className="inline-flex cursor-pointer items-center gap-2 text-xs">
          <input
            type="checkbox"
            className="size-4"
            aria-label={`Allow ${t.name} to rename the application`}
            checked={t.brand_rename_allowed}
            disabled={brandRenameMutation.isPending}
            onChange={(e) => brandRenameMutation.mutate({ id: t.id, allowed: e.target.checked })}
          />
          {t.brand_rename_allowed ? 'Allowed' : 'Locked'}
        </label>
      ),
    },
    {
      key: 'created',
      header: 'Created',
      tdClassName: 'text-[var(--muted-foreground)]',
      cell: (t) => formatDay(t.created_at),
    },
  ]

  return (
    <div className="flex flex-col gap-4">
      <div className="flex justify-end">
        <Button size="sm" onClick={() => setCreateOpen(true)}>
          New Tenant
        </Button>
      </div>

      <FilterBar
        activeCount={statusFilter ? 1 : 0}
        onClear={() => {
          setStatusFilter('')
          setPage(1)
        }}
        desktopClear={false}
        primary={
          <div className="flex min-w-0 flex-col gap-1.5">
            <Label htmlFor="tenant-search">Search</Label>
            <Input
              id="tenant-search"
              type="search"
              inputMode="search"
              enterKeyHint="search"
              className="w-56 max-md:w-full"
              placeholder="Name or tenant ID…"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value)
                setPage(1)
              }}
            />
          </div>
        }
      >
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="tenant-status-filter">Status</Label>
          <Select
            id="tenant-status-filter"
            className="w-36"
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value as TenantStatus | '')
              setPage(1)
            }}
          >
            <option value="">All statuses</option>
            <option value="pending">Pending</option>
            <option value="approved">Approved</option>
            <option value="suspended">Suspended</option>
            <option value="inactive">Inactive</option>
          </Select>
        </div>
      </FilterBar>

      <ResponsiveTable
        label="Tenants"
        rows={tenantsQuery.data?.items ?? []}
        rowKey={(t) => t.id}
        columns={tenantColumns}
        stateCellClassName="px-4"
        state={
          tenantsQuery.isError ? (
            <ErrorState error={tenantsQuery.error} onRetry={() => tenantsQuery.refetch()} />
          ) : tenantsQuery.isLoading ? (
            <LoadingBlock label="Loading tenants…" />
          ) : total === 0 ? (
            <p className="py-6 text-center text-sm text-[var(--muted-foreground)]">
              No tenants match your search.
            </p>
          ) : undefined
        }
        rowActions={(t) => (
          <div className="flex flex-wrap justify-end gap-2 md:flex-nowrap">
            <Button variant="outline" size="sm" onClick={() => setPlanTarget(t)}>
              Plan
            </Button>
            {t.status !== 'approved' && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => requestStatusChange(t, 'approved')}
              >
                Approve
              </Button>
            )}
            {t.status !== 'inactive' && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => requestStatusChange(t, 'inactive')}
              >
                Deactivate
              </Button>
            )}
            {t.status !== 'suspended' && (
              <Button
                variant="destructive"
                size="sm"
                onClick={() => requestStatusChange(t, 'suspended')}
              >
                Suspend
              </Button>
            )}
          </div>
        )}
      />

      {total > 0 && (
        <div className="flex items-center justify-between text-xs text-[var(--muted-foreground)]">
          <span>
            Page {page} of {totalPages} ({total} tenant{total === 1 ? '' : 's'})
          </span>
          <div className="flex gap-2">
            <Button
              variant="outline"
              size="sm"
              disabled={page <= 1}
              onClick={() => setPage(page - 1)}
            >
              Previous
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={page >= totalPages}
              onClick={() => setPage(Math.min(totalPages, page + 1))}
            >
              Next
            </Button>
          </div>
        </div>
      )}

      <NewTenantDialog open={createOpen} onClose={() => setCreateOpen(false)} />
      <PlanDialog tenant={planTarget} onClose={() => setPlanTarget(null)} />
      {confirmTarget && (
        <ConfirmDialog
          open={!!confirmTarget}
          title={`${confirmTarget.status === 'suspended' ? 'Suspend' : 'Deactivate'} ${confirmTarget.tenant.name}?`}
          description={
            confirmTarget.status === 'suspended'
              ? `Every user at ${confirmTarget.tenant.name} will be immediately logged out and blocked from signing in again until this tenant is re-approved. Use this for a compliance or abuse hold.`
              : `Every user at ${confirmTarget.tenant.name} will be immediately logged out and blocked from signing in again until this tenant is re-approved. Use this for routine offboarding (e.g. non-payment), not a compliance hold.`
          }
          confirmLabel={
            confirmTarget.status === 'suspended' ? 'Suspend tenant' : 'Deactivate tenant'
          }
          destructive
          pending={statusMutation.isPending}
          onConfirm={() =>
            statusMutation.mutate({
              id: confirmTarget.tenant.id,
              status: confirmTarget.status,
            })
          }
          onClose={() => setConfirmTarget(null)}
        />
      )}
    </div>
  )
}

// Tier 1 / ADR-053: schema/record-keeping only -- no payment gateway, no
// billing engine.
export function PlanDialog({ tenant, onClose }: { tenant: Tenant | null; onClose: () => void }) {
  const queryClient = useQueryClient()
  const [planCode, setPlanCode] = useState('')
  const [status, setStatus] = useState<'trialing' | 'active' | 'past_due' | 'canceled'>('active')
  const [seatCount, setSeatCount] = useState(1)
  const { show: showToast } = useToast()

  const plansQuery = useQuery({
    queryKey: ['platform-plans'],
    queryFn: () => listPlans(),
    enabled: !!tenant,
  })

  const assignMutation = useMutation({
    mutationFn: () =>
      assignTenantSubscription(tenant!.id, {
        plan_code: planCode,
        status,
        seat_count: seatCount,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['platform-tenants'] })
      onClose()
      showToast('success', 'Subscription updated')
    },
    // No onError toast -- `serverError` below already renders this inline.
  })

  const serverError = assignMutation.error instanceof ApiError ? assignMutation.error.message : null

  if (!tenant) return null

  return (
    <Dialog open={!!tenant} onClose={onClose} title={`Subscription — ${tenant.name}`}>
      <div className="flex flex-col gap-3 text-sm">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="plan-code">Plan</Label>
          <Select id="plan-code" value={planCode} onChange={(e) => setPlanCode(e.target.value)}>
            <option value="">Select a plan…</option>
            {plansQuery.data?.map((p) => (
              <option key={p.code} value={p.code}>
                {p.name}
              </option>
            ))}
          </Select>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="plan-status">Status</Label>
          <Select
            id="plan-status"
            value={status}
            onChange={(e) => setStatus(e.target.value as typeof status)}
          >
            <option value="trialing">Trialing</option>
            <option value="active">Active</option>
            <option value="past_due">Past Due</option>
            <option value="canceled">Canceled</option>
          </Select>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="plan-seats">Seat Count</Label>
          <Input
            id="plan-seats"
            type="number"
            min={1}
            value={seatCount}
            onChange={(e) => setSeatCount(Number(e.target.value))}
          />
        </div>
        <FormError>{serverError}</FormError>
        <DialogFooter>
          <Button variant="outline" size="sm" onClick={onClose}>
            Cancel
          </Button>
          <Button
            size="sm"
            loading={assignMutation.isPending} disabled={!planCode}
            onClick={() => assignMutation.mutate()}
          >
            {assignMutation.isPending ? 'Saving…' : 'Save plan'}
          </Button>
        </DialogFooter>
      </div>
    </Dialog>
  )
}

export function NewTenantDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const queryClient = useQueryClient()
  const [tenantName, setTenantName] = useState('')
  const [adminName, setAdminName] = useState('')
  const [adminEmail, setAdminEmail] = useState('')
  const [adminPassword, setAdminPassword] = useState('')
  const [dataRegion, setDataRegion] = useState('us')
  const [primaryDomain, setPrimaryDomain] = useState<TenantDomain | ''>('')
  const { show: showToast } = useToast()

  const createMutation = useMutation({
    mutationFn: () =>
      createTenant({
        tenant_name: tenantName,
        admin_name: adminName,
        admin_email: adminEmail,
        admin_password: adminPassword,
        data_region: dataRegion,
        ...(primaryDomain ? { primary_domain: primaryDomain } : {}),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['platform-tenants'] })
      setTenantName('')
      setAdminName('')
      setAdminEmail('')
      setAdminPassword('')
      setDataRegion('us')
      setPrimaryDomain('')
      onClose()
      showToast('success', 'Tenant created')
    },
    // No onError toast -- `serverError` below already renders this inline.
  })

  const serverError = createMutation.error instanceof ApiError ? createMutation.error.message : null

  return (
    <Dialog open={open} onClose={onClose} title="New Tenant">
      <form
        className="flex flex-col gap-5 text-sm"
        onSubmit={(e) => {
          e.preventDefault()
          createMutation.mutate()
        }}
      >
        <fieldset className="flex flex-col gap-3">
          <legend className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
            Organization
          </legend>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="tenant-name">Tenant Name</Label>
            <Input
              id="tenant-name"
              required
              minLength={3}
              value={tenantName}
              onChange={(e) => setTenantName(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="tenant-domain">Insurance Domain (optional)</Label>
            <Select
              id="tenant-domain"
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
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="data-region">Data Region</Label>
            <Select
              id="data-region"
              value={dataRegion}
              onChange={(e) => setDataRegion(e.target.value)}
            >
              {REGION_OPTIONS.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </Select>
            <p className="text-xs text-[var(--muted-foreground)]">
              Readiness metadata only — no per-region deployment exists yet.
            </p>
          </div>
        </fieldset>

        <fieldset className="flex flex-col gap-3 border-t border-[var(--border)] pt-4">
          <legend className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
            First Admin Account
          </legend>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="admin-name">Name</Label>
            <Input
              id="admin-name"
              required
              value={adminName}
              onChange={(e) => setAdminName(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="admin-email">Email</Label>
            <Input
              id="admin-email"
              type="email"
              required
              value={adminEmail}
              onChange={(e) => setAdminEmail(e.target.value)}
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="admin-password">Temporary Password</Label>
            <PasswordInput
              id="admin-password"
              required
              aria-describedby="admin-password-hint"
              value={adminPassword}
              onChange={(e) => setAdminPassword(e.target.value)}
            />
            <p id="admin-password-hint" className="text-xs text-[var(--muted-foreground)]">
              {PASSWORD_HINT}
            </p>
          </div>
        </fieldset>

        {serverError && (
          <p role="alert" className="text-xs text-[var(--destructive)]">
            {serverError}
          </p>
        )}
        <DialogFooter>
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" size="sm" disabled={createMutation.isPending}>
            {createMutation.isPending ? 'Creating…' : 'Create Tenant'}
          </Button>
        </DialogFooter>
      </form>
    </Dialog>
  )
}
