import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'

import { listTestRuns } from '@/api/execution'
import { createTestPlan, deleteTestPlan, getTestPlanRollup, listTestPlans, type TestPlan } from '@/api/testPlans'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { PageHeader } from '@/components/ui/PageHeader'
import { useConfirm } from '@/components/ui/useConfirm'
import { PLAN_STATUS_LABEL, PLAN_STATUS_TONE } from '@/lib/testPlans'
import { useToast } from '@/lib/toast'
import { formatDay } from '@/lib/formatWhen'

import { CreateFromListDialog } from './CreateFromListDialog'
import { PlanEditDialog } from './PlanEditDialog'

const ABOUT = 'Groups of test runs with their combined progress.'

// Pass 5 item 3: groups one or more Test Runs under a planning umbrella
// (e.g. "Release 2.0 Test Plan"), with a rollup view across its child
// runs. Distinct from Release (a version marker) and TestRun (a single
// execution cycle) -- a Plan's job is grouping runs for a combined view.
export function TestPlansCard({
  projectId,
  canManage,
  page = false,
}: {
  projectId: string
  canManage: boolean
  /** The card is the whole page (single-sidebar layout): the title and the create button go in the page header. */
  page?: boolean
}) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const { ask, dialog: confirmDialog } = useConfirm()
  const [creating, setCreating] = useState(false)
  const [editingPlan, setEditingPlan] = useState<TestPlan | null>(null)

  const plansQuery = useQuery({
    queryKey: ['test-plans', projectId],
    queryFn: () => listTestPlans(projectId),
  })
  const runsQuery = useQuery({
    queryKey: ['test-runs', projectId],
    queryFn: () => listTestRuns(projectId),
    // Only the dialog needs them.
    enabled: creating,
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteTestPlan(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['test-plans', projectId] })
      showToast('success', 'Test plan deleted')
    },
    onError: () => showToast('error', 'Could not delete that test plan'),
  })

  const createButton = canManage && (
    <Button size={page ? 'default' : 'sm'} variant={page ? 'default' : 'outline'} className="shrink-0" onClick={() => setCreating(true)}>
      New Plan
    </Button>
  )
  const body = (
    <>
      {confirmDialog}
      <CreateFromListDialog
        open={creating}
        title="New test plan"
        description="A plan groups test runs, for example those of one release, and adds up their results. Set its owner, dates and exit criteria with Edit."
        nameLabel="Plan name"
        namePlaceholder="e.g. Release 2.0 test plan"
        noun="test runs"
        choices={runsQuery.data?.map((r) => ({ id: r.id, label: r.name, detail: r.run_type }))}
        loadError={runsQuery.error}
        onRetry={() => void runsQuery.refetch()}
        submitLabel="Create plan"
        onCreate={async (name, ids) => {
          await createTestPlan(projectId, { name, test_run_ids: ids })
          void queryClient.invalidateQueries({ queryKey: ['test-plans', projectId] })
          showToast('success', 'Test plan created')
        }}
        onClose={() => setCreating(false)}
      />
      <PlanEditDialog plan={editingPlan} projectId={projectId} onClose={() => setEditingPlan(null)} />
      <ul className="flex flex-col gap-2">
        {(plansQuery.data ?? []).length === 0 && (
          <li className="text-[var(--muted-foreground)]">No test plans yet.</li>
        )}
        {plansQuery.data?.map((plan) => (
          <PlanRow
            key={plan.id}
            plan={plan}
            canManage={canManage}
            onEdit={() => setEditingPlan(plan)}
            onDelete={() =>
              ask({
                title: `Delete plan “${plan.name}”?`,
                description:
                  'Only the plan (the grouping and its rollup) is deleted. The test runs inside it are not affected.',
                confirmLabel: 'Delete plan',
                run: () => deleteMutation.mutateAsync(plan.id),
              })
            }
          />
        ))}
      </ul>
    </>
  )

  if (page) {
    return (
      <>
        <PageHeader title="Test Plans" description={ABOUT} actions={createButton} />
        <Card className="max-w-3xl">
          <CardContent className="flex flex-col gap-3 pt-4 text-sm">{body}</CardContent>
        </Card>
      </>
    )
  }
  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between gap-3">
        <div>
          <CardTitle>Test Plans</CardTitle>
          <p className="text-xs text-[var(--muted-foreground)]">{ABOUT}</p>
        </div>
        {createButton}
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">{body}</CardContent>
    </Card>
  )
}

function PlanRow({
  plan,
  canManage,
  onEdit,
  onDelete,
}: {
  plan: TestPlan
  canManage: boolean
  onEdit: () => void
  onDelete: () => void
}) {
  const rollupQuery = useQuery({
    queryKey: ['test-plan-rollup', plan.id],
    queryFn: () => getTestPlanRollup(plan.id),
  })

  return (
    <li className="rounded-[var(--radius-card)] border border-[var(--border)] p-2">
      <div className="flex items-center justify-between">
        <span className="font-medium">
          {plan.name}{' '}
          <span className="text-xs text-[var(--muted-foreground)]">
            ({plan.test_run_ids.length} runs)
          </span>
        </span>
        {canManage && (
          <span className="flex gap-1">
            <Button variant="ghost" size="sm" aria-label={`Edit plan ${plan.name}`} onClick={onEdit}>
              Edit
            </Button>
            <Button variant="ghost" size="sm" onClick={onDelete}>
              Delete
            </Button>
          </span>
        )}
      </div>
      <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-[var(--muted-foreground)]">
        <Badge tone={PLAN_STATUS_TONE[plan.status]}>{PLAN_STATUS_LABEL[plan.status]}</Badge>
        <span>Owner: {plan.owner_name ?? 'none'}</span>
        <span>{plan.start_date || plan.end_date ? `${plan.start_date ? formatDay(plan.start_date) : '…'} to ${plan.end_date ? formatDay(plan.end_date) : '…'}` : 'No dates'}</span>
      </p>
      {plan.exit_criteria && <p className="mt-1 whitespace-pre-wrap text-xs">Exit criteria: {plan.exit_criteria}</p>}
      {rollupQuery.data && (
        <p className="mt-1 text-xs text-[var(--muted-foreground)]">
          {rollupQuery.data.execution_completion_percentage}% complete &middot;{' '}
          {rollupQuery.data.pass_percentage}% run case pass rate &middot;{' '}
          {Object.values(rollupQuery.data.open_defects_by_severity).reduce((a, b) => a + b, 0)}{' '}
          open defects
        </p>
      )}
    </li>
  )
}
