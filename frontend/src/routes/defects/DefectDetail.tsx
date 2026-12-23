import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, ChevronDown } from 'lucide-react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'

import { suggestDefectRootCause, type RootCauseSuggestion } from '@/api/ai'
import { ApiError } from '@/api/client'
import { deleteDefect, getDefect, updateDefectStatus, getDefectColumns, getDefectHistory, getPossibleDuplicates, linkTestCase, listDefectRetests, listDefectTestCases, recordRetestResult, unlinkTestCase, updateDefectRootCause, type DefectStatus, type Resolution, type RootCause } from '@/api/defects'
import { AttachmentsCard } from '@/components/AttachmentsCard'
import { CommentsCard } from '@/components/CommentsCard'
import { CustomFieldsCard } from '@/components/CustomFieldsCard'
import { HistoryTimeline } from '@/components/HistoryTimeline'
import { MoreActionsMenu } from '@/components/list/MoreActionsMenu'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { DropdownMenu } from '@/components/ui/dropdown-menu'
import { EmptyState, ErrorState } from '@/components/ui/empty-state'
import { FormError } from '@/components/ui/form-field'
import { LevelBadge } from '@/components/ui/LevelBadge'
import { RecordPin } from '@/components/RecordPin'
import { PageHeader } from '@/components/ui/PageHeader'
import { DetailSkeleton } from '@/components/ui/skeleton'
import { Tabs, type TabItem } from '@/components/ui/tabs'
import { useConfirm } from '@/components/ui/useConfirm'
import { isStaleWrite } from '@/lib/staleWrite'
import { planTransition, quickActions, retestsAwaitingResult, statusMoveNeedsInput, transitionMenu } from '@/lib/defectWorkflow'
import { changesOf } from '@/lib/historyChanges'
import { levelTone } from '@/lib/statusTones'
import { useToast } from '@/lib/toast'
import { useCanListUsers } from '@/lib/useCanListUsers'
import { DefectFixCard } from './DefectFixCard'
import { AssignDialog, RetestDialog, StatusChangeDialog,  type ActionDefect } from './DefectActionDialogs'
import { useDefectPermissions } from '@/lib/useDefectPermissions'
import { DefectStatusBadge } from './DefectStatusBadge'
import { severityTone } from './statusDisplay'
import { defectEditPath, defectPath } from '@/lib/entityRoutes'
import { DetailsCard, StepsCard } from '@/routes/defects/detail/DetailsCard'
import { LinkedCasesTab } from '@/routes/defects/detail/LinkedCasesTab'
import { RetestResultBanner, RetestsTab } from '@/routes/defects/detail/RetestsTab'
import { EvidenceCard, RootCauseCard, TraceabilityCard } from '@/routes/defects/detail/Traceability'
import { HISTORY_ACTION_LABEL } from '@/routes/defects/detail/detailShared'

export function DefectDetail() {
  const { defectId } = useParams<{ defectId: string }>()
  const [searchParams] = useSearchParams()
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const navigate = useNavigate()
  const { ask, dialog: confirmDialog } = useConfirm()
  const perms = useDefectPermissions()
  const canListUsers = useCanListUsers()
  const [statusDialog, setStatusDialog] = useState<{ target?: DefectStatus } | null>(null)
  const [assignOpen, setAssignOpen] = useState(false)
  const [retestOpen, setRetestOpen] = useState(false)
  const onMutationError = (err: unknown, fallback: string) => showToast('error', err instanceof ApiError ? err.message : fallback)

  const defectQuery = useQuery({ queryKey: ['defects', 'detail', defectId], queryFn: () => getDefect(defectId!), enabled: !!defectId })
  const catalogQuery = useQuery({ queryKey: ['defects', 'columns'], queryFn: getDefectColumns, staleTime: 5 * 60_000 })
  const historyQuery = useQuery({ queryKey: ['defects', 'history', defectId], queryFn: () => getDefectHistory(defectId!), enabled: !!defectId })
  const duplicatesQuery = useQuery({
    queryKey: ['defects', 'possible-duplicates', defectId],
    queryFn: () => getPossibleDuplicates(defectId!),
    enabled: !!defectId,
  })
  const casesQuery = useQuery({ queryKey: ['defects', 'test-cases', defectId], queryFn: () => listDefectTestCases(defectId!), enabled: !!defectId })
  const retestsQuery = useQuery({ queryKey: ['defects', 'retests', defectId], queryFn: () => listDefectRetests(defectId!), enabled: !!defectId })

  function refresh() {
    void queryClient.invalidateQueries({ queryKey: ['defects'] })
    void queryClient.invalidateQueries({ queryKey: ['dashboard'] })
    void queryClient.invalidateQueries({ queryKey: ['test-cases'] })
  }

  // ADR-070: soft delete -- leaves every list/report; the record is retained.
  const deleteMutation = useMutation({
    mutationFn: () => deleteDefect(defectId!),
    onSuccess: () => {
      refresh()
      showToast('success', 'Defect deleted')
      navigate('/defects', { replace: true })
    },
    onError: (err) => onMutationError(err, 'Could not delete this defect'),
  })

  const rootCauseMutation = useMutation({
    mutationFn: (rootCause: RootCause | null) => updateDefectRootCause(defectId!, rootCause),
    onSuccess: () => {
      refresh()
      showToast('success', 'Root cause updated')
    },
    onError: (err) => onMutationError(err, 'Could not update root cause'),
  })

  const [aiSuggestion, setAiSuggestion] = useState<RootCauseSuggestion | null>(null)
  const aiSuggestMutation = useMutation({
    mutationFn: () => suggestDefectRootCause(defectId!),
    onSuccess: (data) => setAiSuggestion(data),
  })

  const linkMutation = useMutation({
    mutationFn: (testCaseId: string) => linkTestCase(defectId!, testCaseId),
    onSuccess: () => {
      refresh()
      showToast('success', 'Test case linked')
    },
    onError: (err) => onMutationError(err, 'Could not link the test case'),
  })
  const unlinkMutation = useMutation({
    mutationFn: (testCaseId: string) => unlinkTestCase(defectId!, testCaseId),
    onSuccess: () => {
      refresh()
      showToast('success', 'Test case unlinked')
    },
    onError: (err) => onMutationError(err, 'Could not unlink the test case'),
  })

  const resultMutation = useMutation({
    mutationFn: (v: { result: 'pass' | 'fail'; runCaseId: string }) => recordRetestResult(defectId!, { result: v.result, run_case_id: v.runCaseId }),
    onSuccess: (r) => {
      refresh()
      showToast('success', r.result === 'pass' ? (r.closed ? 'Retest passed: defect closed' : 'Retest passed: defect verified') : 'Retest failed: defect reopened')
    },
    onError: (err) => onMutationError(err, 'Could not record the retest result'),
  })

  // A move that asks for nothing (no resolution to choose, nothing to verify) is applied from the menu itself.
  const moveMutation = useMutation({
    mutationFn: (v: { status: DefectStatus; resolution: Resolution | null; version?: number }) =>
      updateDefectStatus(defectId!, { status: v.status, resolution: v.resolution ?? undefined, expected_version: v.version }),
    onSuccess: (updated) => {
      refresh()
      showToast('success', `${updated.display_id ?? 'Defect'} is now ${updated.status_label ?? updated.status}`)
    },
    onError: (err) => {
      if (isStaleWrite(err)) refresh()
      onMutationError(err, 'Could not change the status. Try again.')
    },
  })

  const defect = defectQuery.data
  if (defectQuery.isLoading) return <DetailSkeleton />
  if (defectQuery.isError) return <ErrorState message="Could not load this defect." error={defectQuery.error} onRetry={() => defectQuery.refetch()} />
  if (!defect) return <EmptyState title="Defect not found" description="It may have been deleted, or you may not have access to it." />

  const actionDefect: ActionDefect = {
    row_version: defect.row_version,
    id: defect.id,
    status: defect.status,
    title: defect.title,
    display_id: defect.display_id,
    resolution: defect.resolution,
    assigned_to: defect.assigned_to,
    reported_by: defect.reported_by,
    project_id: defect.project_id,
  }
  const actions = quickActions(defect.status, perms, catalogQuery.data)
  const menu = transitionMenu(defect.status, perms, catalogQuery.data)
  const retests = retestsQuery.data ?? []
  const awaiting = retestsAwaitingResult(defect.status, retests)
  const locked = defect.status === 'Closed'

  const executionConsoleUrl =
    defect.test_run_case_id && defect.test_run_id ? `/test-run-cases/${defect.test_run_case_id}?runId=${defect.test_run_id}` : null

  const tabs: TabItem[] = [
    {
      key: 'details',
      label: 'Details',
      content: (
        <div className="flex flex-col gap-6">
          <DetailsCard defect={defect} />
          <DefectFixCard defect={defect} canEdit={perms.canEdit && !locked} />
          <TraceabilityCard defect={defect} executionConsoleUrl={executionConsoleUrl} />
          {defect.execution_evidence && <EvidenceCard defect={defect} />}
          <RootCauseCard
            defect={defect}
            suggestion={aiSuggestion}
            pending={aiSuggestMutation.isPending}
            error={aiSuggestMutation.isError ? (aiSuggestMutation.error instanceof ApiError ? aiSuggestMutation.error.message : 'The assistant is unavailable.') : null}
            onSuggest={() => aiSuggestMutation.mutate()}
            applying={rootCauseMutation.isPending}
            onApply={(category) => rootCauseMutation.mutate(category as RootCause)}
            canEdit={perms.canEdit}
          />
          <CustomFieldsCard ownerType="defect" ownerId={defect.id} />
        </div>
      ),
    },
    { key: 'steps', label: 'Steps', count: defect.repro_steps?.length ?? 0, content: <StepsCard defect={defect} /> },
    {
      key: 'test-cases',
      label: 'Linked Test Cases',
      count: casesQuery.data?.length ?? defect.linked_test_case_count,
      content: (
        <LinkedCasesTab
          defect={defect}
          cases={casesQuery.data ?? []}
          loading={casesQuery.isLoading}
          canEdit={perms.canEdit}
          busy={linkMutation.isPending || unlinkMutation.isPending}
          onLink={(id) => linkMutation.mutate(id)}
          onUnlink={(tc) =>
            ask({
              title: `Unlink ${tc.display_id ?? 'this test case'}?`,
              description: `The defect and the test case stay as they are; only the link between them is removed. You can link it again later.`,
              confirmLabel: 'Unlink test case',
              run: () => unlinkMutation.mutateAsync(tc.id),
            })
          }
        />
      ),
    },
    {
      key: 'retests',
      label: 'Retests',
      count: retests.length,
      content: (
        <RetestsTab
          defect={defect}
          retests={retests}
          loading={retestsQuery.isLoading}
          canStart={actions.startRetest}
          onStart={() => setRetestOpen(true)}
        />
      ),
    },
    {
      key: 'discussion',
      label: 'Comments & Attachments',
      count: defect.attachment_count,
      content: (
        <div className="flex flex-col gap-6">
          <CommentsCard ownerType="defect" ownerId={defect.id} />
          <AttachmentsCard ownerType="defect" ownerId={defect.id} />
        </div>
      ),
    },
    {
      key: 'history',
      label: 'History',
      content: (
        <HistoryTimeline
          entries={historyQuery.data?.map((e) => ({
            id: e.id,
            action: e.action,
            user_name: e.user_name,
            created_at: e.created_at,
            changes: e.changes && Object.keys(e.changes).length > 0 ? e.changes : changesOf(e.event_metadata),
          }))}
          labels={HISTORY_ACTION_LABEL}
        />
      ),
    },
  ]

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        back={
          <Link
            to={`/defects?projectId=${defect.project_id}`}
            className="inline-flex text-xs text-[var(--muted-foreground)] hover:underline max-md:min-h-11 max-md:items-center max-md:text-sm"
          >
            <ArrowLeft aria-hidden="true" className="mr-1 inline size-3.5" />Defects
          </Link>
        }
        title={defect.title}
        meta={
          <>
            <RecordPin type="defect" id={defect.id} title={defect.title} url={defectPath(defect.project_id, defect.id)} />
            {defect.display_id && <Badge className="font-mono">{defect.display_id}</Badge>}
            <DefectStatusBadge status={defect.status} label={defect.status_label} />
            <LevelBadge tone={severityTone(defect.severity)}>{defect.severity} severity</LevelBadge>
            <LevelBadge tone={levelTone(defect.priority)}>{defect.priority} priority</LevelBadge>
            {defect.sla_breached && <Badge tone="critical">SLA Breached · {defect.age_days}d</Badge>}
            {defect.reopened_count > 0 && <Badge tone="neutral">Reopened {defect.reopened_count}x</Badge>}
          </>
        }
        actionsClassName="max-md:grid max-md:grid-cols-2 max-md:[&>*]:w-full"
        actions={
          <>
            {perms.canDelete && (
              <MoreActionsMenu
                label="More defect actions"
                items={[
                  {
                    label: 'Delete defect',
                    destructive: true,
                    onSelect: () =>
                      ask({
                        title: `Delete ${defect.display_id ?? 'defect'} "${defect.title}"?`,
                        description:
                          'The defect disappears from the defects list, dashboards and reports. Its history, links and comments are kept in the system but it can no longer be opened from here.',
                        confirmLabel: 'Delete defect',
                        run: () => deleteMutation.mutateAsync(),
                      }),
                  },
                ]}
              />
            )}
            {perms.canAssign && canListUsers && (
              <Button variant="outline" onClick={() => setAssignOpen(true)}>
                Assign
              </Button>
            )}
            {actions.startRetest && (
              <Button variant="outline" onClick={() => setRetestOpen(true)}>
                Start retest
              </Button>
            )}
            {actions.reopen && (
              <Button variant="outline" onClick={() => setStatusDialog({ target: 'Reopened' })}>
                Reopen
              </Button>
            )}
            {actions.close && (
              <Button variant="outline" onClick={() => setStatusDialog({ target: 'Closed' })}>
                Close
              </Button>
            )}
            {actions.changeStatus && (
              <DropdownMenu
                label="Change status"
                items={menu.map((o) => ({
                  label: o.shortReason ? `${o.status} (${o.shortReason})` : o.status,
                  disabled: !!o.disabledReason,
                  onSelect: () => {
                    const plan = planTransition(defect.status, o.status)
                    // Retest has its own flow (it creates the Retest run), so it keeps the dialog.
                    if (o.status === 'Retest' || statusMoveNeedsInput(plan)) setStatusDialog({ target: o.status })
                    else moveMutation.mutate({ status: o.status, resolution: plan.defaultResolution, version: defect.row_version })
                  },
                }))}
                trigger={(props) => (
                  <Button variant="outline" {...props}>
                    Change status
                    <ChevronDown className="size-4" aria-hidden="true" />
                  </Button>
                )}
              />
            )}
            {perms.canEdit && !locked && (
              <Link to={defectEditPath(defect.project_id, defect.id)} className={buttonVariants({ variant: 'default' })}>
                Edit
              </Link>
            )}
          </>
        }
      />
      {confirmDialog}

      {locked && (
        <p className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--muted)] px-3 py-2 text-sm">
          This defect is Closed, so its fields are locked. Reopen it to change them; its history and retests are kept.
        </p>
      )}

      {awaiting.length > 0 && (
        <RetestResultBanner
          defect={defect}
          awaiting={awaiting}
          canRecord={perms.canChangeStatus}
          canClose={perms.canClose}
          pending={resultMutation.isPending}
          onRecord={(result, runCaseId) => resultMutation.mutate({ result, runCaseId })}
        />
      )}
      <FormError>{resultMutation.error instanceof ApiError ? resultMutation.error.message : null}</FormError>

      {(duplicatesQuery.data ?? []).length > 0 && (
        <div className="rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--muted)] p-3 text-sm">
          <p className="font-medium">Possible duplicates found</p>
          <p className="text-xs text-[var(--muted-foreground)]">This is a suggestion only — nothing is linked or merged automatically.</p>
          <ul className="mt-2 flex flex-col gap-1">
            {duplicatesQuery.data?.map((d) => (
              <li key={d.defect_id} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-0.5">
                <Link to={defectPath(defect.project_id, d.defect_id)} className="underline-offset-2 hover:underline">
                  {d.title}
                </Link>
                <span className="text-xs text-[var(--muted-foreground)]">
                  {d.status} · {Math.round(d.similarity)}% similar
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Keyed by the URL's tab so a link to ?tab=retests (after Start retest) opens that tab on this same page. */}
      <Tabs key={searchParams.get('tab') ?? 'details'} defaultKey={searchParams.get('tab') ?? 'details'} items={tabs} />

      <StatusChangeDialog defect={statusDialog ? actionDefect : null} initialTarget={statusDialog?.target} onClose={() => setStatusDialog(null)} />
      <AssignDialog defect={assignOpen ? actionDefect : null} onClose={() => setAssignOpen(false)} />
      <RetestDialog defect={retestOpen ? actionDefect : null} onClose={() => setRetestOpen(false)} />
    </div>
  )
}
