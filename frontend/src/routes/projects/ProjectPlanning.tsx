import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useParams, useSearchParams } from 'react-router-dom'

import { hasPermission } from '@/api/auth'

import { listTestRuns } from '@/api/execution'
import { getProject } from '@/api/projects'
import { listTestCases } from '@/api/testCases'
import {
  createTestPlan,
  deleteTestPlan,
  getTestPlanRollup,
  listTestPlans,
  type TestPlan,
} from '@/api/testPlans'
import {
  createTestSuite,
  deleteTestSuite,
  listTestSuites,
} from '@/api/testSuites'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { PageHeader } from '@/components/ui/PageHeader'
import { Tabs } from '@/components/ui/tabs'
import { useConfirm } from '@/components/ui/useConfirm'
import { useAuth } from '@/lib/auth'
import { useProjectAccess } from '@/lib/useProjectAccess'
import { PLAN_STATUS_LABEL, PLAN_STATUS_TONE } from '@/lib/testPlans'
import { useQuickAction } from '@/lib/useQuickAction'
import { useToast } from '@/lib/toast'
import { NewTestRunDialog } from '@/routes/execution/NewTestRunDialog'
import { Backlog } from '@/routes/tasks/Backlog'
import { RequirementsView } from '@/routes/tasks/RequirementsView'
import { Sprints } from '@/routes/tasks/Sprints'

import { MilestonesCard } from './ProjectMilestones'
import { PlanEditDialog } from './PlanEditDialog'
import { ProjectResourcing } from './ProjectResourcing'
import { BuildsReleasesCard } from './ProjectReleases'

// ADR-122 / ADR-131 / 2.4: the Plan tab (URL `test-plans`, kept so old links work). Everything that plans the
// work is a visible sub-tab here: test suites and plans, sprints, backlog, requirements, milestones,
// workload, releases and builds. Sprints, Backlog and Requirements are the same views the Tasks tab offers
// (`?view=`), given the same rights; `?section=` opens one, and Suites & plans stays the default.
const SECTIONS = ['suites', 'sprints', 'backlog', 'requirements', 'milestones', 'resourcing', 'releases'] as const
type Section = (typeof SECTIONS)[number]

export function ProjectPlanning() {
  const { projectId = '' } = useParams<{ projectId: string }>()
  const [params, setParams] = useSearchParams()
  const { user } = useAuth()
  const canManage = useProjectAccess(projectId).isManager
  const projectQuery = useQuery({
    queryKey: ['projects', projectId],
    queryFn: () => getProject(projectId),
    enabled: !!projectId,
  })
  // The same rules as the Tasks tab: nothing can be planned or reordered on an archived project.
  const open = !projectQuery.data?.archived_at
  const canPlan = hasPermission(user, 'planning.manage') && open
  const canReorder = hasPermission(user, 'task.manage') && open
  const canImport = hasPermission(user, 'requirement.manage') && open
  const asked = params.get('section')
  const section: Section = SECTIONS.find((s) => s === asked) ?? 'suites'
  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Plan"
        description="Sprints, backlog and requirements, milestones, releases and workload, and the test suites and plans of this project."
      />
      {/* Keyed so that a link to the other section switches to it while the page is open. */}
      <Tabs
        key={section}
        defaultKey={section}
        items={[
          {
            key: 'suites',
            label: 'Suites & plans',
            content: (
              <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
                <TestSuitesCard projectId={projectId} canManage={canManage} />
                <TestPlansCard projectId={projectId} canManage={canManage} />
              </div>
            ),
          },
          {
            key: 'sprints',
            label: 'Sprints',
            content: (
              <Sprints
                projectId={projectId}
                canPlan={canPlan}
                selectedId={params.get('sprint') ?? ''}
                onSelect={(id) =>
                  setParams(
                    (prev) => {
                      const next = new URLSearchParams(prev)
                      next.set('section', 'sprints')
                      if (id) next.set('sprint', id)
                      else next.delete('sprint')
                      return next
                    },
                    { replace: true },
                  )
                }
              />
            ),
          },
          { key: 'backlog', label: 'Backlog', content: <Backlog projectId={projectId} canReorder={canReorder} canPlan={canPlan} /> },
          {
            key: 'requirements',
            label: 'Requirements',
            content: <RequirementsView projectId={projectId} canImport={canImport} />,
          },
          {
            key: 'milestones',
            label: 'Milestones',
            content: (
              <div className="max-w-3xl">
                <MilestonesCard projectId={projectId} />
              </div>
            ),
          },
          {
            key: 'resourcing',
            label: 'Workload',
            content: <ProjectResourcing projectId={projectId} />,
          },
          {
            key: 'releases',
            label: 'Releases & builds',
            content: (
              <div className="max-w-3xl">
                <BuildsReleasesCard projectId={projectId} canManage={canManage} />
              </div>
            ),
          },
        ]}
      />
    </div>
  )
}

// Pass 5 item 3: a reusable, flat, cross-module selection of test cases --
// distinct from TestModule (where a case structurally lives). Meant to be
// repeatedly imported wholesale into new Test Runs.
export function TestSuitesCard({ projectId, canManage }: { projectId: string; canManage: boolean }) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const { ask, dialog: confirmDialog } = useConfirm()
  const [suiteName, setSuiteName] = useState('')
  const suiteNameRef = useRef<HTMLInputElement>(null)
  useQuickAction('new-suite', canManage, () => suiteNameRef.current?.focus())
  const [selectedCaseIds, setSelectedCaseIds] = useState<string[]>([])

  const suitesQuery = useQuery({
    queryKey: ['test-suites', projectId],
    queryFn: () => listTestSuites(projectId),
  })
  const casesQuery = useQuery({
    queryKey: ['test-cases-for-suite', projectId],
    // The API caps page_size at 100, so walk the pages until every case is
    // loaded (the suite picker needs the full list).
    queryFn: async () => {
      const first = await listTestCases(projectId, { page: 1, page_size: 100 })
      const items = [...first.items]
      for (let page = 2; items.length < first.total && page <= 50; page += 1) {
        const next = await listTestCases(projectId, { page, page_size: 100 })
        if (next.items.length === 0) break
        items.push(...next.items)
      }
      return { ...first, items }
    },
  })

  const createMutation = useMutation({
    mutationFn: () =>
      createTestSuite(projectId, {
        name: suiteName,
        test_case_ids: selectedCaseIds,
      }),
    onSuccess: () => {
      setSuiteName('')
      setSelectedCaseIds([])
      queryClient.invalidateQueries({ queryKey: ['test-suites', projectId] })
      showToast('success', 'Test suite created')
    },
    onError: () => showToast('error', 'Could not create that test suite'),
  })
  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteTestSuite(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['test-suites', projectId] })
      showToast('success', 'Test suite deleted')
    },
    onError: () => showToast('error', 'Could not delete that test suite'),
  })
  // "Create Run" opens the New Test Run form prefilled from the suite (name, cases), so the run can be named
  // and given an environment, build and due date before it exists.
  const [runSuite, setRunSuite] = useState<{ id: string; name: string; caseCount: number } | null>(null)

  return (
    <Card>
      <CardHeader>
        <CardTitle>Test Suites</CardTitle>
        <p className="text-xs text-[var(--muted-foreground)]">
          A reusable, cross-module selection of test cases you can repeatedly import into new
          Test Runs.
        </p>
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">
        {confirmDialog}
        {runSuite && (
          <NewTestRunDialog key={runSuite.id} projectId={projectId} open suite={runSuite} onClose={() => setRunSuite(null)} />
        )}
        <ul className="flex flex-col gap-1.5">
          {(suitesQuery.data ?? []).length === 0 && (
            <li className="text-[var(--muted-foreground)]">No test suites yet.</li>
          )}
          {suitesQuery.data?.map((suite) => (
            <li key={suite.id} className="flex items-center justify-between gap-2">
              <span>
                {suite.name}{' '}
                <span className="text-xs text-[var(--muted-foreground)]">
                  ({suite.test_case_ids.length} cases)
                </span>
              </span>
              <div className="flex gap-1">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setRunSuite({ id: suite.id, name: suite.name, caseCount: suite.test_case_ids.length })}
                  disabled={suite.test_case_ids.length === 0}
                >
                  Create Run
                </Button>
                {canManage && (
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={deleteMutation.isPending}
                    onClick={() =>
                      ask({
                        title: `Delete suite “${suite.name}”?`,
                        description:
                          'Only the suite (the saved selection) is deleted. The test cases in it, and runs already created from it, are not affected.',
                        confirmLabel: 'Delete suite',
                        run: () => deleteMutation.mutateAsync(suite.id),
                      })
                    }
                  >
                    Delete
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>
        {canManage && (
          <div className="flex flex-col gap-2 border-t border-[var(--border)] pt-3">
            <Input
              ref={suiteNameRef}
              placeholder="New suite name (e.g. Regression Suite - Critical Path)" aria-label="New suite name"
              value={suiteName}
              onChange={(e) => setSuiteName(e.target.value)}
            />
            <div className="max-h-32 overflow-y-auto rounded-[var(--radius-card)] border border-[var(--border)] p-2">
              {casesQuery.data?.items.map((c) => (
                <label key={c.id} className="flex items-center gap-2 py-0.5 text-xs">
                  <input
                    type="checkbox"
                    checked={selectedCaseIds.includes(c.id)}
                    onChange={(e) =>
                      setSelectedCaseIds((prev) =>
                        e.target.checked ? [...prev, c.id] : prev.filter((id) => id !== c.id),
                      )
                    }
                  />
                  {c.title}
                </label>
              ))}
            </div>
            <Button
              size="sm"
              disabled={!suiteName || selectedCaseIds.length === 0 || createMutation.isPending}
              onClick={() => createMutation.mutate()}
            >
              Create Suite
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  )
}

// Pass 5 item 3: groups one or more Test Runs under a planning umbrella
// (e.g. "Release 2.0 Test Plan"), with a rollup view across its child
// runs. Distinct from Release (a version marker) and TestRun (a single
// execution cycle) -- a Plan's job is grouping runs for a combined view.
export function TestPlansCard({ projectId, canManage }: { projectId: string; canManage: boolean }) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const { ask, dialog: confirmDialog } = useConfirm()
  const [planName, setPlanName] = useState('')
  const [selectedRunIds, setSelectedRunIds] = useState<string[]>([])
  const [editingPlan, setEditingPlan] = useState<TestPlan | null>(null)

  const plansQuery = useQuery({
    queryKey: ['test-plans', projectId],
    queryFn: () => listTestPlans(projectId),
  })
  const runsQuery = useQuery({
    queryKey: ['test-runs', projectId],
    queryFn: () => listTestRuns(projectId),
  })

  const createMutation = useMutation({
    mutationFn: () => createTestPlan(projectId, { name: planName, test_run_ids: selectedRunIds }),
    onSuccess: () => {
      setPlanName('')
      setSelectedRunIds([])
      queryClient.invalidateQueries({ queryKey: ['test-plans', projectId] })
      showToast('success', 'Test plan created')
    },
    onError: () => showToast('error', 'Could not create that test plan'),
  })
  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteTestPlan(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['test-plans', projectId] })
      showToast('success', 'Test plan deleted')
    },
    onError: () => showToast('error', 'Could not delete that test plan'),
  })

  return (
    <Card>
      <CardHeader>
        <CardTitle>Test Plans</CardTitle>
        <p className="text-xs text-[var(--muted-foreground)]">
          Group multiple Test Runs under a release umbrella with a combined readiness rollup.
        </p>
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">
        {confirmDialog}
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
        {canManage && (
          <div className="flex flex-col gap-2 border-t border-[var(--border)] pt-3">
            <Input
              placeholder="New plan name (e.g. Release 2.0 Test Plan)" aria-label="New plan name"
              value={planName}
              onChange={(e) => setPlanName(e.target.value)}
            />
            <div className="max-h-32 overflow-y-auto rounded-[var(--radius-card)] border border-[var(--border)] p-2">
              {runsQuery.data?.map((r) => (
                <label key={r.id} className="flex items-center gap-2 py-0.5 text-xs">
                  <input
                    type="checkbox"
                    checked={selectedRunIds.includes(r.id)}
                    onChange={(e) =>
                      setSelectedRunIds((prev) =>
                        e.target.checked ? [...prev, r.id] : prev.filter((id) => id !== r.id),
                      )
                    }
                  />
                  {r.name} ({r.run_type})
                </label>
              ))}
            </div>
            <Button
              size="sm"
              disabled={!planName || selectedRunIds.length === 0 || createMutation.isPending}
              onClick={() => createMutation.mutate()}
            >
              Create Plan
            </Button>
          </div>
        )}
      </CardContent>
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
        <span>{plan.start_date || plan.end_date ? `${plan.start_date ?? '…'} to ${plan.end_date ?? '…'}` : 'No dates'}</span>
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
