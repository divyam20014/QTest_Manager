import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'

import { hasPermission } from '@/api/auth'
import { ApiError } from '@/api/client'
import { createTestRun, type RunType, type TestRunCreateRequest } from '@/api/execution'
import { getSettings } from '@/api/settings'
import { listTestCases } from '@/api/testCases'
import { NO_CONTEXT, RunContextFields, type RunContext } from '@/components/RunContextFields'
import { Button } from '@/components/ui/button'
import { Dialog, DialogFooter } from '@/components/ui/dialog'
import { FormError } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { DatePicker } from '@/components/ui/date-picker'
import { Label } from '@/components/ui/label'
import { QuarantinedBadge } from '@/components/ui/QuarantinedBadge'
import { Select } from '@/components/ui/select'
import { useAuth } from '@/lib/auth'
import { testRunPath } from '@/lib/entityRoutes'
import { useToast } from '@/lib/toast'

export const RUN_TYPES: RunType[] = ['Regression', 'Sanity', 'Smoke']

/** The "New Test Run" form. A run belongs to one project, so this is only offered inside a project. */
export function NewTestRunDialog({
  projectId,
  open,
  onClose,
}: {
  projectId: string
  open: boolean
  onClose: () => void
}) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { user } = useAuth()
  const { show: showToast } = useToast()
  const [name, setName] = useState('')
  // ADR-123: optional due date given to every case of the new run.
  const [dueDate, setDueDate] = useState('')
  const [context, setContext] = useState<RunContext>(NO_CONTEXT)
  const settingsQuery = useQuery({ queryKey: ['settings'], queryFn: getSettings, retry: false })
  const contextRequired = !!settingsQuery.data?.require_run_environment_build
  // ADR-106: remember the last chosen run type per user.
  const typeKey = `qth:last-run-type:${user?.user_id ?? 'anon'}`
  const [runType, setRunType] = useState<RunType>(() => {
    try {
      const saved = localStorage.getItem(typeKey)
      return (RUN_TYPES as readonly string[]).includes(saved ?? '') ? (saved as RunType) : 'Regression'
    } catch {
      return 'Regression'
    }
  })
  const [startAfter, setStartAfter] = useState(false)
  const canExecute = hasPermission(user, 'executionstep.record')
  const [selectedCaseIds, setSelectedCaseIds] = useState<string[]>([])
  const [skipQuarantined, setSkipQuarantined] = useState(false)

  const testCasesQuery = useQuery({
    queryKey: ['test-cases', projectId, 'all-for-run-picker'],
    queryFn: () => listTestCases(projectId, { page_size: 100, sort: 'title' }),
    enabled: open,
  })
  const approvedCases = (testCasesQuery.data?.items ?? []).filter((tc) => tc.status === 'approved')
  const quarantinedCount = approvedCases.filter((tc) => tc.quarantined).length

  const createMutation = useMutation({
    mutationFn: (req: TestRunCreateRequest) => createTestRun(projectId, req),
    onSuccess: (run) => {
      queryClient.invalidateQueries({ queryKey: ['test-runs'] })
      const first = run.cases[0]
      // "Create and start": straight into the Execution Console on the first case.
      navigate(startAfter && first ? `/test-run-cases/${first.id}?runId=${run.id}` : testRunPath(run.project_id, run.id))
      showToast('success', 'Test run created')
    },
    // No onError toast -- `createError` below already renders this inline.
  })

  function toggleCase(id: string) {
    setSelectedCaseIds((prev) => (prev.includes(id) ? prev.filter((c) => c !== id) : [...prev, id]))
  }

  function submitCreate(start: boolean) {
    setStartAfter(start)
    try {
      localStorage.setItem(typeKey, runType)
    } catch {
      /* private mode: the default is fine */
    }
    createMutation.mutate({
      name,
      run_type: runType,
      test_case_ids: selectedCaseIds,
      exclude_quarantined: skipQuarantined && quarantinedCount > 0,
      ...(dueDate ? { due_date: dueDate } : {}),
      ...(context.environment_id ? { environment_id: context.environment_id } : {}),
      ...(context.build_id ? { build_id: context.build_id } : {}),
      ...(!context.build_id && context.release_id ? { release_id: context.release_id } : {}),
    })
  }

  const createError = createMutation.error instanceof ApiError ? createMutation.error.message : null

  return (
    <Dialog open={open} onClose={onClose} title="New Test Run" className="max-w-xl">
      <div className="flex flex-col gap-3 text-sm">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="run-name">Name</Label>
          <Input id="run-name" value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="run-type">Type</Label>
          <Select id="run-type" value={runType} onChange={(e) => setRunType(e.target.value as RunType)}>
            {RUN_TYPES.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </Select>
        </div>
        <RunContextFields
          projectId={projectId}
          value={context}
          onChange={setContext}
          required={contextRequired}
          errors={createMutation.error instanceof ApiError ? createMutation.error.fields : undefined}
        />
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="run-due">Due date (optional)</Label>
          <DatePicker id="run-due" value={dueDate} onChange={(e) => setDueDate(e.target.value)} />
          <p className="text-xs text-[var(--muted-foreground)]">
            Cases not executed by this date show as overdue. You can change it per case on the run.
          </p>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label>Approved Test Cases</Label>
          {approvedCases.length === 0 && (
            <p className="text-xs text-[var(--muted-foreground)]">
              No approved test cases in this project yet — only approved cases can be bundled into a run.
            </p>
          )}
          <ul className="flex max-h-48 flex-col gap-1 overflow-y-auto rounded-[var(--radius-control)] border border-[var(--border)] p-2 max-md:max-h-[40svh]">
            {approvedCases.map((tc) => (
              <li key={tc.id}>
                <label className="flex items-center gap-2 max-md:min-h-11">
                  <input
                    type="checkbox"
                    checked={selectedCaseIds.includes(tc.id)}
                    onChange={() => toggleCase(tc.id)}
                  />
                  {tc.title}
                  {tc.quarantined && <QuarantinedBadge title={tc.quarantine_reason} />}
                </label>
              </li>
            ))}
          </ul>
        </div>
        {quarantinedCount > 0 && (
          <label className="flex items-center gap-2 text-sm max-md:min-h-11">
            <input
              type="checkbox"
              checked={skipQuarantined}
              onChange={(e) => setSkipQuarantined(e.target.checked)}
            />
            Skip quarantined cases ({quarantinedCount})
          </label>
        )}
        <FormError>{createError}</FormError>
        <DialogFooter>
          {canExecute && (
            <Button
              disabled={!name || selectedCaseIds.length === 0}
              loading={createMutation.isPending && startAfter}
              onClick={() => submitCreate(true)}
            >
              Create and start
            </Button>
          )}
          <Button
            variant={canExecute ? 'outline' : 'default'}
            disabled={!name || selectedCaseIds.length === 0 || createMutation.isPending}
            onClick={() => submitCreate(false)}
          >
            {createMutation.isPending && !startAfter ? 'Creating…' : 'Create Test Run'}
          </Button>
        </DialogFooter>
      </div>
    </Dialog>
  )
}
