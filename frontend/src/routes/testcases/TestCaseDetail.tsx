import { isStaleWrite } from '@/lib/staleWrite'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { ApiError } from '@/api/client'
import {} from '@/routes/defects/DefectActionDialogs'
import { approveTestCase, deleteTestCase, deprecateTestCase, duplicateTestCase, unquarantineTestCase, getTestCase, getTestCaseHistory, listTestCaseExecutions, listTestCaseVersions, requestChanges, submitForReview } from '@/api/testCases'
import { listUsers } from '@/api/users'
import { Tabs } from '@/components/ui/tabs'
import { StatusBadge } from '@/components/ui/StatusBadge'
import { RecordPin } from '@/components/RecordPin'
import { PageHeader } from '@/components/ui/PageHeader'
import { DetailSkeleton } from '@/components/ui/skeleton'
import { EmptyState, ErrorState } from '@/components/ui/empty-state'
import { Button } from '@/components/ui/button'
import { useConfirm } from '@/components/ui/useConfirm'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { useAuth } from '@/lib/auth'
import { hasPermission, isAdmin, isManagerOrAbove } from '@/api/auth'
import { useProjectAccess } from '@/lib/useProjectAccess'
import { QuarantinedBadge } from '@/components/ui/QuarantinedBadge'
import { RepositoryOriginBadge } from './RepositoryOriginBadge'
import { QuarantineDialog } from '@/components/ui/QuarantineDialog'
import { useToast } from '@/lib/toast'
import { useCanListUsers } from '@/lib/useCanListUsers'
import { FormError } from '@/components/ui/form-field'
import { ExecutionStatusBadge } from './ExecutionStatusBadge'
import { STATUS_DISPLAY } from './statusDisplay'
import { testCaseEditPath, testCasePath } from '@/lib/entityRoutes'
import { ReviewWithAIDialog } from '@/routes/testcases/detail/ReviewWithAIDialog'
import { buildTabs } from '@/routes/testcases/detail/buildTabs'

export function TestCaseDetail() {
  const { testCaseId } = useParams<{ testCaseId: string }>()
  const { user } = useAuth()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const [searchParams] = useSearchParams()
  const [quarantineOpen, setQuarantineOpen] = useState(false)
  const [reviewOpen, setReviewOpen] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [submitReviewOpen, setSubmitReviewOpen] = useState(false)
  const [reviewerId, setReviewerId] = useState('')
  const [requestChangesOpen, setRequestChangesOpen] = useState(false)
  const [changesComment, setChangesComment] = useState('')

  const caseQuery = useQuery({
    queryKey: ['test-cases', 'detail', testCaseId],
    queryFn: () => getTestCase(testCaseId!),
    enabled: !!testCaseId,
  })
  const access = useProjectAccess(caseQuery.data?.project_id)
  const versionsQuery = useQuery({
    queryKey: ['test-cases', 'versions', testCaseId],
    queryFn: () => listTestCaseVersions(testCaseId!),
    enabled: !!testCaseId,
  })
  const canListUsers = useCanListUsers()
  const usersQuery = useQuery({ queryKey: ['users'], queryFn: listUsers, enabled: canListUsers })
  const executionsQuery = useQuery({
    queryKey: ['test-cases', 'executions', testCaseId],
    queryFn: () => listTestCaseExecutions(testCaseId!, { page_size: 50 }),
    enabled: !!testCaseId,
  })
  const historyQuery = useQuery({
    queryKey: ['test-cases', 'history', testCaseId],
    queryFn: () => getTestCaseHistory(testCaseId!),
    enabled: !!testCaseId,
  })

  function invalidate() {
    queryClient.invalidateQueries({ queryKey: ['test-cases', 'detail', testCaseId] })
    queryClient.invalidateQueries({ queryKey: ['test-cases', 'versions', testCaseId] })
  }

  const duplicateMutation = useMutation({
    mutationFn: () => duplicateTestCase(testCaseId!),
    onSuccess: (copy) => {
      queryClient.invalidateQueries({ queryKey: ['test-cases'] })
      showToast('success', `Duplicated as ${copy.display_id ?? 'a new draft'}`)
      navigate(testCasePath(copy.project_id, copy.id))
    },
    onError: (err) => showToast('error', err instanceof ApiError ? err.message : 'Could not duplicate the test case'),
  })

  const ACTION_SUCCESS_MESSAGE: Record<'submit' | 'approve' | 'deprecate' | 'delete', string> = {
    submit: 'Submitted for review.',
    approve: 'Test case approved.',
    deprecate: 'Test case deprecated.',
    delete: 'Test case deleted.',
  }

  const runAction = useMutation({
    mutationFn: async (action: 'submit' | 'approve' | 'deprecate' | 'delete'): Promise<unknown> => {
      if (action === 'submit') return submitForReview(testCaseId!, reviewerId || null)
      if (action === 'approve') return approveTestCase(testCaseId!, caseQuery.data?.row_version)
      if (action === 'deprecate') return deprecateTestCase(testCaseId!)
      return deleteTestCase(testCaseId!)
    },
    onSuccess: (_, action) => {
      setActionError(null)
      showToast('success', ACTION_SUCCESS_MESSAGE[action])
      if (action === 'submit') {
        setSubmitReviewOpen(false)
        setReviewerId('')
      }
      if (action === 'delete') {
        navigate(`/projects/${testCase!.project_id}/test-cases`)
        return
      }
      invalidate()
    },
    onError: (err) => {
      // Show what it says now, so the next decision is about what is on screen.
      if (isStaleWrite(err)) invalidate()
      const message = err instanceof ApiError ? err.message : 'Something went wrong'
      setActionError(message)
      showToast('error', message)
    },
  })

  const requestChangesMutation = useMutation({
    mutationFn: () => requestChanges(testCaseId!, changesComment, caseQuery.data?.row_version),
    onSuccess: () => {
      showToast('success', 'Changes requested — sent back to draft.')
      setRequestChangesOpen(false)
      setChangesComment('')
      invalidate()
      queryClient.invalidateQueries({ queryKey: ['comments', 'test_case', testCaseId] })
    },
    onError: (err) => {
      if (isStaleWrite(err)) invalidate()
      showToast('error', err instanceof ApiError ? err.message : 'Something went wrong')
    },
  })

  const { ask, dialog: confirmDialog } = useConfirm()

  const testCase = caseQuery.data
  if (caseQuery.isLoading) return <DetailSkeleton />
  if (caseQuery.isError)
    return (
      <ErrorState
        message="Could not load this test case."
        error={caseQuery.error}
        onRetry={() => caseQuery.refetch()}
      />
    )
  if (!testCase)
    return (
      <EmptyState
        title="Test case not found"
        description="It may have been deleted, or you may not have access to it."
      />
    )

  const canApprove = access.isManager
  const canQuarantine = hasPermission(user, 'testcase.approve')
  const isAssignedReviewer = testCase.reviewer_id === null || testCase.reviewer_id === user?.user_id || isAdmin(user)
  const canActOnReview = canApprove && isAssignedReviewer
  const usersById = new Map((usersQuery.data ?? []).map((u) => [u.id, u.name]))
  const canEdit = hasPermission(user, 'testcase.edit')
  const canCreate = hasPermission(user, 'testcase.create')
  const canDelete = hasPermission(user, 'testcase.delete')
  const executions = executionsQuery.data

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <PageHeader
          back={
            <Link
              to={`/projects/${testCase.project_id}/test-cases`}
              className="inline-flex text-xs text-[var(--muted-foreground)] hover:underline max-md:min-h-11 max-md:items-center max-md:text-sm"
            >
              <ArrowLeft aria-hidden="true" className="mr-1 inline size-3.5" />
              Test Cases
            </Link>
          }
          title={testCase.title}
          meta={
            <>
              <RecordPin
                type="test_case"
                id={testCase.id}
                title={testCase.title}
                url={testCasePath(testCase.project_id, testCase.id)}
              />
              {testCase.display_id && (
                <span className="rounded-[var(--radius-control)] bg-[var(--muted)] px-1.5 py-0.5 font-mono text-xs">
                  {testCase.display_id}
                </span>
              )}
              <StatusBadge tone={STATUS_DISPLAY[testCase.status].tone}>
                Review Status: {STATUS_DISPLAY[testCase.status].label}
              </StatusBadge>
              <ExecutionStatusBadge status={testCase.execution_status} />
              {testCase.quarantined && <QuarantinedBadge title={testCase.quarantine_reason} />}
              <RepositoryOriginBadge origin={testCase} />
              <span className="text-xs text-[var(--muted-foreground)]">v{testCase.version_number}</span>
            </>
          }
          description={testCase.description || undefined}
          actionsClassName="grid grid-cols-2 md:flex md:flex-wrap"
          actions={
            <>
              <Button
                variant="outline"
                size="sm"
                disabled={!canEdit}
                title={canEdit ? undefined : 'You need the Edit test case permission'}
                onClick={() => navigate(testCaseEditPath(testCase.project_id, testCase.id))}
              >
                Edit
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={!canCreate || duplicateMutation.isPending}
                title={canCreate ? 'Copy this test case into a new draft' : 'You need the Create test case permission'}
                onClick={() => duplicateMutation.mutate()}
              >
                Duplicate
              </Button>
              <Button variant="outline" size="sm" onClick={() => setReviewOpen(true)}>
                Review with AI
              </Button>
              {testCase.status === 'draft' && (
                <Button size="sm" onClick={() => setSubmitReviewOpen(true)} disabled={runAction.isPending}>
                  Submit for Review
                </Button>
              )}
              {testCase.status === 'ready_for_review' && canActOnReview && (
                <>
                  <Button size="sm" onClick={() => runAction.mutate('approve')} disabled={runAction.isPending}>
                    Approve
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => setRequestChangesOpen(true)}
                    disabled={runAction.isPending}
                  >
                    Request Changes
                  </Button>
                </>
              )}
              {canQuarantine &&
                (testCase.quarantined ? (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() =>
                      ask({
                        title: 'Remove this test case from quarantine?',
                        description: 'New runs will include it again.',
                        confirmLabel: 'Remove quarantine',
                        run: async () => {
                          await unquarantineTestCase(testCase.id)
                          invalidate()
                          queryClient.invalidateQueries({ queryKey: ['reports'] })
                        },
                      })
                    }
                  >
                    Remove quarantine
                  </Button>
                ) : (
                  <Button variant="outline" size="sm" onClick={() => setQuarantineOpen(true)}>
                    Quarantine
                  </Button>
                ))}
              {testCase.status !== 'deprecated' && canApprove && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() =>
                    ask({
                      title: 'Deprecate this test case?',
                      description:
                        'A deprecated test case can no longer be added to new runs and cannot be returned to Approved. Past results and history are kept.',
                      confirmLabel: 'Deprecate',
                      run: () => runAction.mutateAsync('deprecate'),
                    })
                  }
                  disabled={runAction.isPending}
                >
                  Deprecate
                </Button>
              )}
              <Button
                variant="destructive"
                size="sm"
                onClick={() =>
                  ask({
                    title: 'Delete this test case?',
                    description: `“${testCase.title}” is removed from lists, search, reports and exports. Its runs, defects, versions and comments are kept, so past results stay intact.`,
                    confirmLabel: 'Delete test case',
                    run: () => runAction.mutateAsync('delete'),
                  })
                }
                disabled={runAction.isPending || !canDelete}
                title={canDelete ? undefined : 'You need the Delete test case permission'}
              >
                Delete
              </Button>
            </>
          }
        />
        <p className="text-xs text-[var(--muted-foreground)]">
          Assignee: {testCase.assignee_id ? (usersById.get(testCase.assignee_id) ?? 'Unknown') : 'Unassigned'}
        </p>
        {testCase.status === 'ready_for_review' && (
          <p className="text-xs text-[var(--muted-foreground)]">
            Reviewer: {testCase.reviewer_id ? (testCase.reviewer_name ?? 'Unknown') : 'Anyone who can approve'}
          </p>
        )}
      </div>
      {confirmDialog}
      <FormError>{actionError}</FormError>

      <Tabs
        defaultKey={searchParams.get('tab') ?? 'details'}
        items={buildTabs({
          testCase,
          versions: versionsQuery.data ?? [],
          usersById,
          history: historyQuery.data,
          executions,
          executionsLoading: executionsQuery.isLoading,
          canManageRequirements: hasPermission(user, 'requirement.manage'),
        })}
      />

      <ReviewWithAIDialog open={reviewOpen} onClose={() => setReviewOpen(false)} testCaseId={testCase.id} />
      <QuarantineDialog
        testCaseId={testCase.id}
        title={testCase.title}
        open={quarantineOpen}
        onClose={() => setQuarantineOpen(false)}
      />
      <Dialog open={submitReviewOpen} onClose={() => setSubmitReviewOpen(false)} title="Submit for Review">
        <div className="flex flex-col gap-3 text-sm">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="reviewer">Reviewer (optional)</Label>
            <Select id="reviewer" value={reviewerId} onChange={(e) => setReviewerId(e.target.value)}>
              <option value="">Anyone who can approve</option>
              {(usersQuery.data ?? [])
                .filter((u) => u.role === 'admin' || u.role === 'manager')
                .map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.name}
                  </option>
                ))}
            </Select>
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setSubmitReviewOpen(false)}>
              Cancel
            </Button>
            <Button size="sm" disabled={runAction.isPending} onClick={() => runAction.mutate('submit')}>
              {runAction.isPending ? 'Submitting…' : 'Submit'}
            </Button>
          </DialogFooter>
        </div>
      </Dialog>
      <Dialog open={requestChangesOpen} onClose={() => setRequestChangesOpen(false)} title="Request Changes">
        <div className="flex flex-col gap-3 text-sm">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="changes-comment">Feedback for the author</Label>
            <Textarea
              id="changes-comment"
              value={changesComment}
              onChange={(e) => setChangesComment(e.target.value)}
              rows={4}
            />
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setRequestChangesOpen(false)}>
              Cancel
            </Button>
            <Button
              size="sm"
              disabled={requestChangesMutation.isPending || changesComment.trim().length === 0}
              onClick={() => requestChangesMutation.mutate()}
            >
              {requestChangesMutation.isPending ? 'Sending…' : 'Send Back for Changes'}
            </Button>
          </DialogFooter>
        </div>
      </Dialog>
    </div>
  )
}
