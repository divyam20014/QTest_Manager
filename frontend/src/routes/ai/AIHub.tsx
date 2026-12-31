import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Bot, ChevronRight, Search } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'

import {
  ACTIVE_EXECUTION_STATUSES,
  type AIAgent,
  type AIExecution,
  type AIExecutionStatus,
  cancelExecution,
  getAgent,
  getExecution,
  listAgents,
  listExecutions,
  updateAgent,
} from '@/api/ai'
import { hasPermission } from '@/api/auth'
import { ApiError } from '@/api/client'
import { AIFeedback } from '@/components/ai/AIFeedback'
import { AIWarnings } from '@/components/ai/AIProgressNote'
import { PageHeader } from '@/components/ui/PageHeader'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { EmptyState, ErrorState } from '@/components/ui/empty-state'
import { FilterTabs } from '@/components/ui/filter-tabs'
import { filterTabId } from '@/components/ui/filterTabId'
import { FormError } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Pagination } from '@/components/ui/pagination'
import { SegmentedToggle } from '@/components/ui/segmented'
import { Select } from '@/components/ui/select'
import { useAuth } from '@/lib/auth'
import { defectPath, requirementPath, testCasePath } from '@/lib/entityRoutes'
import { useToast } from '@/lib/toast'
import { formatDay, formatWhen } from '@/lib/formatWhen'

import { AnalyticsTab } from './AnalyticsTab'
import { KnowledgeTab } from './KnowledgeTab'
import { ReviewsTab } from './ReviewsTab'
import { ReportsTab } from './ReportsTab'
import { DashboardStrip } from './DashboardStrip'
import { ChecksTab } from './ChecksTab'
import { PremiumPlansPanel } from './PremiumPlansPanel'
import { RulesTab } from './RulesTab'

// ADR-229: the AI page. "Agents" is the catalogue (what each agent can do, its version, and,
// for admins, switching it off or pinning a version). "Tasks" lists AI runs with their steps.
// ADR-230: "Knowledge" (documents agents may cite) and "Insurance rules" (the rule engine).

// ADR-240: eight tabs became four. Each view keeps its own `?tab=` value, so every older link (and the
// ones in notifications) still opens the same thing; the group it belongs to follows from it.
type HubView = 'agents' | 'analytics' | 'reviews' | 'reports' | 'tasks' | 'knowledge' | 'checks' | 'rules' | 'plans'

interface HubGroup {
  key: string
  label: string
  views: { value: HubView; label: string }[]
}

function hubGroups(can: (code: string) => boolean): HubGroup[] {
  const groups: HubGroup[] = [
    {
      key: 'agents',
      label: 'Agents',
      views: [
        { value: 'agents', label: 'All agents' },
        ...(can('ai.agent.manage') ? [{ value: 'analytics' as const, label: 'Analytics' }] : []),
      ],
    },
    {
      key: 'activity',
      label: 'Activity',
      views: [
        { value: 'reviews', label: 'Reviews' },
        { value: 'reports', label: 'Reports' },
        { value: 'tasks', label: 'Tasks' },
      ],
    },
    { key: 'knowledge', label: 'Knowledge', views: can('ai.knowledge.view') ? [{ value: 'knowledge', label: 'Knowledge' }] : [] },
    {
      key: 'insurance',
      label: 'Insurance',
      views: [
        ...(can('ai.rules.view') || can('ai.knowledge.view') ? [{ value: 'checks' as const, label: 'Checks' }] : []),
        ...(can('ai.rules.view')
          ? [
              { value: 'rules' as const, label: 'Rules' },
              { value: 'plans' as const, label: 'Premium plans' },
            ]
          : []),
      ],
    },
  ]
  return groups.filter((g) => g.views.length > 0)
}

const CATEGORY_LABEL: Record<string, string> = {
  test_design: 'Test design',
  defects: 'Defects',
  management: 'QA management',
  insurance: 'Insurance',
  documents: 'Documents',
}

const STATUS_LABEL: Record<AIExecutionStatus, string> = {
  created: 'Created',
  queued: 'Queued',
  running: 'Running',
  waiting_for_input: 'Waiting for input',
  waiting_for_approval: 'Waiting for approval',
  completed: 'Completed',
  completed_with_warnings: 'Completed with warnings',
  partially_completed: 'Partly completed',
  failed: 'Failed',
  cancelled: 'Cancelled',
  expired: 'Expired',
}

const STATUS_TONE: Record<AIExecutionStatus, 'neutral' | 'positive' | 'warning' | 'critical' | 'info'> = {
  created: 'neutral',
  queued: 'info',
  running: 'info',
  waiting_for_input: 'warning',
  waiting_for_approval: 'warning',
  completed: 'positive',
  completed_with_warnings: 'warning',
  partially_completed: 'warning',
  failed: 'critical',
  cancelled: 'neutral',
  expired: 'neutral',
}

const WHERE_TO_RUN: Record<string, string> = {
  requirement: 'Open a requirement and use its AI actions.',
  test_case: 'Open a test case and choose Review with AI.',
  defect: 'Open a defect and use its AI analysis card.',
  project: 'Open a BRD in the Knowledge tab and choose Create drafts, or write a status report under Activity > Reports.',
  none: 'Use Ask AI in the top bar, or Ask the domain expert in the Knowledge tab.',
}

function errorText(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback
}

function formatDuration(execution: AIExecution): string {
  if (!execution.started_at) return '—'
  const end = execution.finished_at ? new Date(execution.finished_at) : new Date()
  const seconds = Math.max(0, Math.round((end.getTime() - new Date(execution.started_at).getTime()) / 1000))
  return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`
}

function targetLink(execution: AIExecution): string | null {
  if (!execution.project_id || !execution.target_id) return null
  if (execution.target_type === 'requirement') return requirementPath(execution.project_id, execution.target_id)
  if (execution.target_type === 'test_case') return testCasePath(execution.project_id, execution.target_id)
  if (execution.target_type === 'defect') return defectPath(execution.project_id, execution.target_id)
  return null
}

export function StatusBadge({ execution }: { execution: Pick<AIExecution, 'status'> }) {
  return <Badge tone={STATUS_TONE[execution.status]}>{STATUS_LABEL[execution.status] ?? execution.status}</Badge>
}

export function AIHub() {
  const { user } = useAuth()
  const [params, setParams] = useSearchParams()
  const groups = hubGroups((code) => hasPermission(user, code))
  const requested = params.get('tab')
  const view: HubView = groups.flatMap((g) => g.views).find((v) => v.value === requested)?.value ?? 'agents'
  const group = groups.find((g) => g.views.some((v) => v.value === view)) ?? groups[0]
  const open = (next: HubView) => setParams(next === 'agents' ? {} : { tab: next }, { replace: true })
  const panelId = 'ai-hub-panel'

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="AI"
        description="Agents that help with test design, defects and QA questions. They run on your organization's own AI model, and everything they produce is a suggestion or a draft for a person to review."
      />
      <FilterTabs
        label="AI sections"
        panelId={panelId}
        value={group.key}
        onChange={(key) => open(groups.find((g) => g.key === key)!.views[0].value)}
        items={groups.map(({ key, label }) => ({ key, label }))}
      />
      <div id={panelId} role="tabpanel" aria-labelledby={filterTabId(panelId, group.key)} className="flex flex-col gap-4">
        {group.views.length > 1 && (
          <SegmentedToggle
            label={`${group.label} sections`}
            value={view}
            onChange={open}
            options={group.views}
            className="self-start"
          />
        )}
        {view === 'tasks' ? (
          <TasksTab />
        ) : view === 'reviews' ? (
          <ReviewsTab />
        ) : view === 'reports' ? (
          <ReportsTab />
        ) : view === 'knowledge' ? (
          <KnowledgeTab />
        ) : view === 'rules' ? (
          <RulesTab />
        ) : view === 'plans' ? (
          <PremiumPlansPanel />
        ) : view === 'checks' ? (
          <ChecksTab />
        ) : view === 'analytics' ? (
          <AnalyticsTab />
        ) : (
          <AgentsTab />
        )}
      </div>
    </div>
  )
}

// --- Agents -------------------------------------------------------------------------------------

function AgentsTab() {
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState('')
  const [openKey, setOpenKey] = useState<string | null>(null)
  const agentsQuery = useQuery({ queryKey: ['ai-agents'], queryFn: listAgents })

  const agents = useMemo(() => {
    const term = search.trim().toLowerCase()
    return (agentsQuery.data ?? []).filter(
      (a) =>
        (!category || a.category === category) &&
        (!term ||
          a.name.toLowerCase().includes(term) ||
          a.description.toLowerCase().includes(term) ||
          a.capabilities.some((c) => c.name.toLowerCase().includes(term))),
    )
  }, [agentsQuery.data, search, category])
  const categories = useMemo(
    () => Array.from(new Set((agentsQuery.data ?? []).map((a) => a.category))),
    [agentsQuery.data],
  )

  if (agentsQuery.isError) return <ErrorState error={agentsQuery.error} onRetry={() => agentsQuery.refetch()} />

  return (
    <div className="flex flex-col gap-3">
      <DashboardStrip />
      <div className="flex flex-wrap items-end gap-2">
        <div className="relative w-full max-w-xs">
          <Search aria-hidden="true" className="pointer-events-none absolute left-2 top-2.5 size-4 text-[var(--muted-foreground)]" />
          <Input
            aria-label="Search agents"
            placeholder="Search agents"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="pl-8"
          />
        </div>
        <div className="w-48">
          <Select aria-label="Category" value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">All categories</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {CATEGORY_LABEL[c] ?? c}
              </option>
            ))}
          </Select>
        </div>
      </div>
      {agentsQuery.isLoading ? (
        <p className="text-sm text-[var(--muted-foreground)]">Loading agents…</p>
      ) : agents.length === 0 ? (
        <EmptyState
          title="No agents match"
          description="Try another search or category."
          variant="filtered"
        />
      ) : (
        <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3" data-testid="ai-agent-list">
          {agents.map((agent) => (
            <li key={agent.key}>
              <AgentCard agent={agent} onOpen={() => setOpenKey(agent.key)} />
            </li>
          ))}
        </ul>
      )}
      <AgentDialog agentKey={openKey} onClose={() => setOpenKey(null)} />
    </div>
  )
}

function AgentCard({ agent, onOpen }: { agent: AIAgent; onOpen: () => void }) {
  return (
    <Card className="h-full">
      <CardContent className="flex h-full flex-col gap-2 pt-4">
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2">
            <Bot aria-hidden="true" className="size-4 text-[var(--muted-foreground)]" />
            <h3 className="text-sm font-semibold">{agent.name}</h3>
          </div>
          <Badge tone={agent.enabled ? 'positive' : 'neutral'}>{agent.enabled ? 'On' : 'Off'}</Badge>
        </div>
        <p className="text-xs text-[var(--muted-foreground)]">{agent.description}</p>
        <ul className="flex flex-col gap-1 text-xs">
          {agent.capabilities.map((c) => (
            <li key={c.key} className="flex items-center justify-between gap-2">
              <span>{c.name}</span>
              {!c.allowed && <span className="text-[var(--muted-foreground)]">Not available to you</span>}
            </li>
          ))}
        </ul>
        <div className="mt-auto flex items-center justify-between pt-2 text-xs text-[var(--muted-foreground)]">
          <span>
            {CATEGORY_LABEL[agent.category] ?? agent.category} · v{agent.version}
            {agent.pinned ? ' (pinned)' : ''}
          </span>
          <Button variant="ghost" size="sm" onClick={onOpen} aria-label={`Details for ${agent.name}`}>
            Details <ChevronRight aria-hidden="true" className="size-3.5" />
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}

function AgentDialog({ agentKey, onClose }: { agentKey: string | null; onClose: () => void }) {
  const { user } = useAuth()
  const canManage = hasPermission(user, 'ai.agent.manage')
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const detailQuery = useQuery({
    queryKey: ['ai-agent', agentKey],
    queryFn: () => getAgent(agentKey!),
    enabled: !!agentKey,
  })
  const update = useMutation({
    mutationFn: (body: { enabled?: boolean; pinned_version_id?: string | null; unpin?: boolean }) =>
      updateAgent(agentKey!, body),
    onSuccess: (data) => {
      queryClient.setQueryData(['ai-agent', agentKey], data)
      void queryClient.invalidateQueries({ queryKey: ['ai-agents'] })
      showToast('success', 'Agent updated')
    },
  })
  const agent = detailQuery.data

  return (
    <Dialog open={!!agentKey} onClose={onClose} title={agent?.name ?? 'Agent'} className="max-w-2xl">
      {detailQuery.isError ? (
        <ErrorState error={detailQuery.error} onRetry={() => detailQuery.refetch()} />
      ) : !agent ? (
        <p className="text-sm text-[var(--muted-foreground)]">Loading…</p>
      ) : (
        <div className="flex flex-col gap-4 text-sm">
          <p>{agent.purpose}</p>
          <section aria-labelledby="ai-agent-capabilities">
            <h4 id="ai-agent-capabilities" className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
              What it can do
            </h4>
            <ul className="flex flex-col gap-2">
              {agent.capabilities.map((c) => (
                <li key={c.key} className="rounded-[var(--radius-control)] border border-[var(--border)] p-2 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium">{c.name}</span>
                    {!c.allowed && <Badge tone="neutral">Not available to you</Badge>}
                  </div>
                  <p className="mt-1 text-[var(--muted-foreground)]">{c.description}</p>
                  <p className="mt-1">
                    <span className="text-[var(--muted-foreground)]">Result: </span>
                    {c.output}
                  </p>
                  <p className="mt-1 text-[var(--muted-foreground)]">{WHERE_TO_RUN[c.target] ?? ''}</p>
                </li>
              ))}
            </ul>
          </section>
          <section aria-labelledby="ai-agent-limits">
            <h4 id="ai-agent-limits" className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
              Limitations
            </h4>
            <ul className="list-disc pl-5 text-xs">
              {agent.limitations.map((l) => (
                <li key={l}>{l}</li>
              ))}
            </ul>
          </section>
          <section aria-labelledby="ai-agent-version" className="flex flex-col gap-2">
            <h4 id="ai-agent-version" className="text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
              Version
            </h4>
            <p className="text-xs">
              Running {agent.version_label}
              {agent.pinned ? ' (pinned by an admin)' : ''}. {agent.versions.length} version
              {agent.versions.length === 1 ? '' : 's'} recorded.
            </p>
            {canManage && (
              <div className="flex flex-wrap items-end gap-2">
                <div className="w-64">
                  <Label htmlFor="ai-agent-pin">Use version</Label>
                  <Select
                    id="ai-agent-pin"
                    value={agent.pinned_version_id ?? ''}
                    disabled={update.isPending}
                    onChange={(e) =>
                      update.mutate(e.target.value ? { pinned_version_id: e.target.value } : { unpin: true })
                    }
                  >
                    <option value="">Always the current version</option>
                    {agent.versions.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.label} · {formatDay(v.created_at)}
                      </option>
                    ))}
                  </Select>
                </div>
              </div>
            )}
          </section>
          <FormError>{update.isError ? errorText(update.error, 'Could not update the agent') : null}</FormError>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={onClose}>
              Close
            </Button>
            {canManage && (
              <Button
                size="sm"
                variant={agent.enabled ? 'outline' : 'default'}
                disabled={update.isPending}
                onClick={() => update.mutate({ enabled: !agent.enabled })}
              >
                {agent.enabled ? 'Switch off for the organization' : 'Switch on'}
              </Button>
            )}
          </DialogFooter>
        </div>
      )}
    </Dialog>
  )
}

// --- Tasks ---------------------------------------------------------------------------------------

const STATUS_FILTERS: { value: string; label: string }[] = [
  { value: '', label: 'All statuses' },
  { value: 'active', label: 'Queued or running' },
  { value: 'completed', label: 'Completed' },
  { value: 'completed_with_warnings', label: 'Completed with warnings' },
  { value: 'partially_completed', label: 'Partly completed' },
  { value: 'failed', label: 'Failed' },
  { value: 'cancelled', label: 'Cancelled' },
  { value: 'expired', label: 'Expired' },
]
const PAGE_SIZE = 25

function TasksTab() {
  const { user } = useAuth()
  const canSeeAll = hasPermission(user, 'ai.agent.manage')
  const [scope, setScope] = useState<'mine' | 'all'>('mine')
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(1)
  const [openId, setOpenId] = useState<string | null>(null)

  const listQuery = useQuery({
    queryKey: ['ai-executions', scope, status, page],
    queryFn: () => listExecutions({ scope, status: status || undefined, page, page_size: PAGE_SIZE }),
    // Follow live runs; stop polling once nothing on the page is queued or running.
    refetchInterval: (query) =>
      query.state.data?.items.some((e) => ACTIVE_EXECUTION_STATUSES.has(e.status)) ? 4000 : false,
  })

  const items = listQuery.data?.items ?? []
  const total = listQuery.data?.total ?? 0

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-end gap-2">
        {canSeeAll && (
          <div className="w-48">
            <Select
              aria-label="Whose tasks"
              value={scope}
              onChange={(e) => {
                setScope(e.target.value as 'mine' | 'all')
                setPage(1)
              }}
            >
              <option value="mine">My tasks</option>
              <option value="all">Everyone's tasks</option>
            </Select>
          </div>
        )}
        <div className="w-56">
          <Select
            aria-label="Status"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value)
              setPage(1)
            }}
          >
            {STATUS_FILTERS.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </Select>
        </div>
      </div>
      {listQuery.isError ? (
        <ErrorState error={listQuery.error} onRetry={() => listQuery.refetch()} />
      ) : listQuery.isLoading ? (
        <p className="text-sm text-[var(--muted-foreground)]">Loading tasks…</p>
      ) : items.length === 0 ? (
        <EmptyState
          title={status ? 'No tasks match' : 'No AI tasks yet'}
          description={
            status
              ? 'Try another status.'
              : 'Tasks appear here when you generate or review test cases, analyse a requirement change, ask the assistant, or ask for a possible root cause.'
          }
          variant={status ? 'filtered' : 'empty'}
        />
      ) : (
        <div className="overflow-x-auto rounded-[var(--radius-card)] border border-[var(--border)]">
          <table className="w-full text-sm" data-testid="ai-task-table">
            <thead className="bg-[var(--muted)] text-left text-xs text-[var(--muted-foreground)]">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">Task</th>
                <th scope="col" className="px-3 py-2 font-medium">Agent</th>
                <th scope="col" className="px-3 py-2 font-medium">Status</th>
                {scope === 'all' && <th scope="col" className="px-3 py-2 font-medium">Started by</th>}
                <th scope="col" className="px-3 py-2 font-medium">Requested</th>
                <th scope="col" className="px-3 py-2 font-medium">Took</th>
              </tr>
            </thead>
            <tbody>
              {items.map((e) => (
                <tr key={e.id} className="border-t border-[var(--border)]">
                  <td className="px-3 py-2">
                    <button
                      type="button"
                      className="text-left text-[var(--link)] hover:underline"
                      onClick={() => setOpenId(e.id)}
                    >
                      {e.capability_name}
                    </button>
                    {e.progress && ACTIVE_EXECUTION_STATUSES.has(e.status) && (
                      <p className="text-xs text-[var(--muted-foreground)]">{e.progress}</p>
                    )}
                  </td>
                  <td className="px-3 py-2 text-xs">{e.agent_name}</td>
                  <td className="px-3 py-2">
                    <StatusBadge execution={e} />
                  </td>
                  {scope === 'all' && <td className="px-3 py-2 text-xs">{e.initiated_by_name ?? '—'}</td>}
                  <td className="px-3 py-2 text-xs">{formatWhen(e.created_at)}</td>
                  <td className="px-3 py-2 text-xs">{formatDuration(e)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {total > PAGE_SIZE && (
        <Pagination
          page={page}
          totalPages={Math.ceil(total / PAGE_SIZE)}
          total={total}
          noun="task"
          pageSize={PAGE_SIZE}
          onPageChange={setPage}
        />
      )}
      <ExecutionDialog executionId={openId} onClose={() => setOpenId(null)} />
    </div>
  )
}

function ExecutionDialog({ executionId, onClose }: { executionId: string | null; onClose: () => void }) {
  const queryClient = useQueryClient()
  const detailQuery = useQuery({
    queryKey: ['ai-execution', executionId],
    queryFn: () => getExecution(executionId!),
    enabled: !!executionId,
    refetchInterval: (query) =>
      query.state.data && ACTIVE_EXECUTION_STATUSES.has(query.state.data.status) ? 3000 : false,
  })
  const cancel = useMutation({
    mutationFn: () => cancelExecution(executionId!),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['ai-execution', executionId] })
      void queryClient.invalidateQueries({ queryKey: ['ai-executions'] })
    },
  })
  const execution = detailQuery.data
  const link = execution ? targetLink(execution) : null
  const warnings = (execution?.result as { warnings?: string[] } | null)?.warnings
  const active = execution ? ACTIVE_EXECUTION_STATUSES.has(execution.status) : false

  return (
    <Dialog open={!!executionId} onClose={onClose} title={execution?.capability_name ?? 'AI task'} className="max-w-2xl">
      {detailQuery.isError ? (
        <ErrorState error={detailQuery.error} onRetry={() => detailQuery.refetch()} />
      ) : !execution ? (
        <p className="text-sm text-[var(--muted-foreground)]">Loading…</p>
      ) : (
        <div className="flex flex-col gap-3 text-sm">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <StatusBadge execution={execution} />
            <span className="text-[var(--muted-foreground)]">
              {execution.agent_name} {execution.agent_version} · model {execution.model ?? '—'} · took{' '}
              {formatDuration(execution)}
            </span>
          </div>
          {active && execution.progress && <p className="text-xs">{execution.progress}</p>}
          {execution.error && <p className="text-xs text-[var(--destructive)]">{execution.error}</p>}
          <AIWarnings warnings={warnings} />
          <AIFeedback executionId={execution.id} status={execution.status} initial={execution.my_feedback ?? null} />
          {link && (
            <Link to={link} className="text-xs text-[var(--link)] hover:underline" onClick={onClose}>
              Open the {execution.target_type?.replace('_', ' ')}
            </Link>
          )}
          <section aria-labelledby="ai-execution-steps">
            <h4 id="ai-execution-steps" className="mb-1 text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">
              Steps
            </h4>
            {execution.steps.length === 0 ? (
              <p className="text-xs text-[var(--muted-foreground)]">No steps yet.</p>
            ) : (
              <ol className="flex flex-col gap-1 text-xs">
                {execution.steps.map((s) => (
                  <li key={s.seq} className="flex flex-wrap items-baseline gap-x-2 border-b border-[var(--border)] pb-1 last:border-0">
                    <span className="w-5 text-[var(--muted-foreground)]">{s.seq}.</span>
                    <span className="font-medium">{s.kind === 'model_call' ? 'AI model' : 'Tool'}: {s.name}</span>
                    <Badge tone={s.status === 'succeeded' ? 'positive' : s.status === 'failed' ? 'critical' : 'neutral'}>
                      {s.status}
                    </Badge>
                    <span className="text-[var(--muted-foreground)]">
                      {(s.duration_ms / 1000).toFixed(1)}s
                      {s.kind === 'model_call' ? ` · ${s.prompt_tokens + s.completion_tokens} tokens` : ''}
                    </span>
                    {s.error && <span className="w-full pl-7 text-[var(--destructive)]">{s.error}</span>}
                  </li>
                ))}
              </ol>
            )}
          </section>
          <FormError>{cancel.isError ? errorText(cancel.error, 'Could not cancel the task') : null}</FormError>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={onClose}>
              Close
            </Button>
            {active && (
              <Button size="sm" variant="outline" disabled={cancel.isPending || execution.cancel_requested} onClick={() => cancel.mutate()}>
                {execution.cancel_requested ? 'Cancelling…' : 'Cancel task'}
              </Button>
            )}
          </DialogFooter>
        </div>
      )}
    </Dialog>
  )
}
