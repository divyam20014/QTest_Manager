import { LoadingBlock } from '@/components/ui/skeleton'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError } from '@/api/client'
import { listLeads, updateLeadStatus, type MarketingLead, type LeadKind, type LeadStatus } from '@/api/platformAdmin'
import { FilterBar } from '@/components/table/FilterBar'
import { ResponsiveTable, type ResponsiveColumn } from '@/components/table/ResponsiveTable'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { useToast } from '@/lib/toast'
import { PAGE_SIZE } from '@/routes/platformAdmin/adminShared'
import { formatWhen } from '@/lib/formatWhen'

export const LEAD_KIND_LABEL: Record<LeadKind, string> = {
  demo: 'Demo request',
  contact: 'Contact',
  pricing: 'Pricing',
  enterprise: 'Enterprise',
}

export const LEAD_STATUS_TONE: Record<LeadStatus, 'warning' | 'positive' | 'neutral'> = {
  new: 'warning',
  contacted: 'positive',
  closed: 'neutral',
}

// Enquiries from the public website's Request a Demo / Contact forms.
// Prospects have no tenant yet, so leads live at platform level.
export function LeadsPanel() {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const [kind, setKind] = useState<LeadKind | ''>('')
  const [status, setStatus] = useState<LeadStatus | ''>('')
  const [page, setPage] = useState(1)

  const leadsQuery = useQuery({
    queryKey: ['platform-leads', kind, status, page],
    queryFn: () => listLeads({ kind, status, page, page_size: PAGE_SIZE }),
  })

  const statusMutation = useMutation({
    mutationFn: ({ id, next }: { id: string; next: LeadStatus }) => updateLeadStatus(id, next),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['platform-leads'] })
      showToast('success', 'Lead updated')
    },
    onError: (err) =>
      showToast('error', err instanceof ApiError ? err.message : 'Could not update that lead'),
  })

  const total = leadsQuery.data?.total ?? 0
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))

  const statusSelect = (lead: MarketingLead) => (
    <Select
      aria-label={`Status for ${lead.full_name}`}
      className="w-32 max-md:w-full"
      value={lead.status}
      disabled={statusMutation.isPending}
      onChange={(e) =>
        statusMutation.mutate({
          id: lead.id,
          next: e.target.value as LeadStatus,
        })
      }
    >
      <option value="new">New</option>
      <option value="contacted">Contacted</option>
      <option value="closed">Closed</option>
    </Select>
  )

  const leadColumns: ResponsiveColumn<MarketingLead>[] = [
    {
      key: 'received',
      header: 'Received',
      tdClassName: 'whitespace-nowrap text-[var(--muted-foreground)]',
      cell: (lead) => formatWhen(lead.created_at),
    },
    {
      key: 'contact',
      header: 'Contact',
      card: 'title',
      cell: (lead) => (
        <>
          <div className="font-medium">{lead.full_name}</div>
          <a
            className="text-xs text-[var(--brand)] hover:underline"
            href={`mailto:${lead.business_email}`}
          >
            {lead.business_email}
          </a>
          {lead.message && (
            <p className="mt-1 max-w-md whitespace-pre-line text-xs text-[var(--muted-foreground)]">
              {lead.message}
            </p>
          )}
        </>
      ),
      cardCell: (lead) => (
        <>
          <p className="break-words py-1 text-base font-medium leading-snug">{lead.full_name}</p>
          <a
            className="relative z-10 inline-flex min-h-11 items-center break-all text-sm text-[var(--brand)] hover:underline"
            href={`mailto:${lead.business_email}`}
          >
            {lead.business_email}
          </a>
          {lead.message && (
            <p className="whitespace-pre-line break-words text-sm text-[var(--muted-foreground)]">
              {lead.message}
            </p>
          )}
          <div className="mt-2 flex flex-col gap-1">
            <span className="text-xs text-[var(--muted-foreground)]">Update status</span>
            {statusSelect(lead)}
          </div>
        </>
      ),
    },
    {
      key: 'company',
      header: 'Company',
      cell: (lead) => (
        <>
          <div>{lead.company}</div>
          <div className="text-xs text-[var(--muted-foreground)]">
            {[lead.job_role, lead.team_size && `${lead.team_size} people`, lead.primary_requirement]
              .filter(Boolean)
              .join(' · ')}
          </div>
        </>
      ),
    },
    {
      key: 'kind',
      header: 'Type',
      card: 'badge',
      cell: (lead) => <Badge tone="neutral">{LEAD_KIND_LABEL[lead.kind]}</Badge>,
    },
    {
      key: 'status',
      header: 'Status',
      card: 'badge',
      cell: (lead) => (
        <div className="flex flex-col items-start gap-1.5">
          <Badge tone={LEAD_STATUS_TONE[lead.status]}>{lead.status}</Badge>
          {statusSelect(lead)}
        </div>
      ),
      cardCell: (lead) => <Badge tone={LEAD_STATUS_TONE[lead.status]}>{lead.status}</Badge>,
    },
  ]

  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-[var(--muted-foreground)]">
        Submitted from the public website&rsquo;s demo and contact forms.
      </p>

      <FilterBar
        activeCount={(kind ? 1 : 0) + (status ? 1 : 0)}
        onClear={() => {
          setKind('')
          setStatus('')
          setPage(1)
        }}
        desktopClear={false}
      >
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="lead-kind-filter">Type</Label>
          <Select
            id="lead-kind-filter"
            className="w-40"
            value={kind}
            onChange={(e) => {
              setKind(e.target.value as LeadKind | '')
              setPage(1)
            }}
          >
            <option value="">All types</option>
            <option value="demo">Demo request</option>
            <option value="contact">Contact</option>
            <option value="pricing">Pricing</option>
            <option value="enterprise">Enterprise</option>
          </Select>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="lead-status-filter">Status</Label>
          <Select
            id="lead-status-filter"
            className="w-36"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value as LeadStatus | '')
              setPage(1)
            }}
          >
            <option value="">All statuses</option>
            <option value="new">New</option>
            <option value="contacted">Contacted</option>
            <option value="closed">Closed</option>
          </Select>
        </div>
      </FilterBar>

      <ResponsiveTable
        label="Leads"
        rows={leadsQuery.data?.items ?? []}
        rowKey={(l) => l.id}
        columns={leadColumns}
        stateCellClassName="px-4"
        state={
          leadsQuery.isLoading ? (
            <LoadingBlock label="Loading leads…" />
          ) : leadsQuery.isError ? (
            <p className="py-6 text-center text-sm text-[var(--status-serious)]">
              Could not load leads.
            </p>
          ) : leadsQuery.data && leadsQuery.data.items.length === 0 ? (
            <p className="py-6 text-center text-sm text-[var(--muted-foreground)]">
              No leads match these filters yet.
            </p>
          ) : undefined
        }
      />

      {total > 0 && (
        <div className="flex items-center justify-between text-xs text-[var(--muted-foreground)]">
          <span>
            Page {page} of {totalPages} ({total} lead{total === 1 ? '' : 's'})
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
    </div>
  )
}
