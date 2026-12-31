import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { ApiError } from '@/api/client'
import { listModules } from '@/api/modules'
import { submitForReview, updateTestCase, type TestCase } from '@/api/testCases'
import type { User } from '@/api/users'
import { Button } from '@/components/ui/button'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { FormError } from '@/components/ui/form-field'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { testCaseEditPath } from '@/lib/entityRoutes'
import { missingForReview } from '@/lib/testCaseForm'
import { useToast } from '@/lib/toast'
import { ModulePicker } from './ModulePicker'

/**
 * Submits a draft for review. A case can be saved without a module (Quick add, AI drafts), but not
 * reviewed without one, so a missing module is chosen here. Anything else missing is named, with a
 * way to the form.
 */
export function SubmitForReviewDialog({
  testCase,
  users,
  canEdit,
  open,
  onClose,
}: {
  testCase: TestCase
  users: User[]
  canEdit: boolean
  open: boolean
  onClose: () => void
}) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const [reviewerId, setReviewerId] = useState('')
  const [moduleId, setModuleId] = useState('')

  const missing = missingForReview(testCase)
  // With more than the module missing, everything is filled in on the form instead.
  const pickModule = canEdit && missing.length === 1 && missing[0] === 'Module'
  const others = pickModule ? [] : missing

  const modulesQuery = useQuery({
    queryKey: ['test-modules', testCase.project_id],
    queryFn: () => listModules(testCase.project_id),
    enabled: open && pickModule,
  })

  const submit = useMutation({
    mutationFn: async () => {
      if (pickModule) {
        await updateTestCase(testCase.id, { module_id: moduleId, expected_version: testCase.row_version })
      }
      return submitForReview(testCase.id, reviewerId || null)
    },
    onSuccess: () => {
      showToast('success', 'Submitted for review.')
      setReviewerId('')
      setModuleId('')
      onClose()
    },
    // Also after a failure: the module may have been saved, or someone else changed the case.
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['test-cases'] }),
  })

  function close() {
    submit.reset()
    onClose()
  }

  return (
    <Dialog open={open} onClose={close} title="Submit for Review">
      <div className="flex flex-col gap-3 text-sm">
        {pickModule &&
          (modulesQuery.isError ? (
            <FormError>Could not load this project&apos;s modules. Close this and try again.</FormError>
          ) : (
            <>
              <p className="text-[var(--muted-foreground)]">
                This test case has no module yet. Choose one to submit it for review.
              </p>
              <ModulePicker
                modules={modulesQuery.data ?? []}
                value={moduleId}
                onChange={setModuleId}
                projectId={testCase.project_id}
                loading={modulesQuery.isLoading}
              />
            </>
          ))}
        {others.length > 0 && (
          <p role="alert" className="text-[var(--destructive)]">
            Fill in before submitting: {others.join(', ')}.
            {!canEdit && ' You need the Edit test case permission, so ask someone who has it.'}
          </p>
        )}
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="reviewer">Reviewer (optional)</Label>
          <Select id="reviewer" value={reviewerId} onChange={(e) => setReviewerId(e.target.value)}>
            <option value="">Anyone who can approve</option>
            {users
              .filter((u) => u.role === 'admin' || u.role === 'manager')
              .map((u) => (
                <option key={u.id} value={u.id}>
                  {u.name}
                </option>
              ))}
          </Select>
        </div>
        {submit.isError && (
          <FormError>{submit.error instanceof ApiError ? submit.error.message : 'Something went wrong'}</FormError>
        )}
        <DialogFooter>
          <Button variant="outline" size="sm" onClick={close}>
            Cancel
          </Button>
          {others.length > 0 && canEdit ? (
            <Button size="sm" onClick={() => navigate(testCaseEditPath(testCase.project_id, testCase.id))}>
              Edit test case
            </Button>
          ) : (
            <Button
              size="sm"
              disabled={submit.isPending || others.length > 0 || (pickModule && !moduleId)}
              onClick={() => submit.mutate()}
            >
              {submit.isPending ? 'Submitting…' : 'Submit'}
            </Button>
          )}
        </DialogFooter>
      </div>
    </Dialog>
  )
}
