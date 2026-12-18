import { LoadingBlock } from '@/components/ui/skeleton'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Trash2 } from 'lucide-react'

import { ApiError } from '@/api/client'
import {
  getApproverRoles,
  getWorkflow,
  setWorkflow,
  type ApprovalMode,
  type Workflow,
} from '@/api/repository'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { useToast } from '@/lib/toast'

const MODES: { value: ApprovalMode; label: string; help: string }[] = [
  {
    value: 'none',
    label: 'No approval',
    help: 'Someone with the publish permission publishes a complete test case in one action.',
  },
  {
    value: 'single',
    label: 'Single approval',
    help: 'One reviewer approves. Leave the step without a role to let anyone who can approve decide.',
  },
  {
    value: 'multi',
    label: 'Multi-level approval',
    help: 'Two to five steps, in order. Each step is decided by the members of its role.',
  },
]

interface StepDraft {
  name: string
  role_id: string
}

/** How repository test cases are approved. A review already in progress keeps the steps it was
 * submitted with. */
export function SettingsTab() {
  const workflow = useQuery({ queryKey: ['repo-workflow'], queryFn: getWorkflow })
  if (workflow.isLoading) return <LoadingBlock label="Loading…" />
  if (workflow.isError || !workflow.data)
    return (
      <p role="alert" className="text-sm text-[var(--status-serious)]">
        Could not load the settings.
      </p>
    )
  return <SettingsForm initial={workflow.data} />
}

function SettingsForm({ initial }: { initial: Workflow }) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const roles = useQuery({ queryKey: ['repo-approver-roles'], queryFn: getApproverRoles })
  const [mode, setMode] = useState<ApprovalMode>(initial.mode)
  const [steps, setSteps] = useState<StepDraft[]>(
    initial.steps.map((s) => ({ name: s.name, role_id: s.role_id ?? '' })),
  )

  const save = useMutation({
    mutationFn: () =>
      setWorkflow({
        mode,
        steps: mode === 'none' ? [] : steps.map((s) => ({ name: s.name.trim(), role_id: s.role_id })),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['repo-workflow'] })
      showToast('success', 'Approval settings saved')
    },
  })
  const error = save.error instanceof ApiError ? save.error.message : null

  const chooseMode = (next: ApprovalMode) => {
    setMode(next)
    if (next === 'multi' && steps.length < 2) {
      setSteps([...steps, ...Array.from({ length: 2 - steps.length }, () => ({ name: '', role_id: '' }))])
    }
    if (next === 'single' && steps.length > 1) setSteps(steps.slice(0, 1))
  }
  const showSteps = mode !== 'none'
  const maxSteps = mode === 'single' ? 1 : 5
  const incomplete = showSteps && steps.some((s) => !s.name.trim() || !s.role_id)
  const stepCountOk = mode === 'multi' ? steps.length >= 2 : true

  return (
    <form
      className="grid max-w-5xl items-start gap-x-10 gap-y-5 lg:grid-cols-2"
      onSubmit={(e) => {
        e.preventDefault()
        save.mutate()
      }}
    >
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-sm font-semibold">Approval</legend>
        {MODES.map((m) => (
          <label key={m.value} className="flex min-h-11 items-start gap-3 text-sm md:min-h-0">
            <input
              type="radio"
              name="approval-mode"
              className="mt-1 size-4 accent-[var(--brand)]"
              checked={mode === m.value}
              onChange={() => chooseMode(m.value)}
            />
            <span>
              <span className="font-medium">{m.label}</span>
              <span className="block text-xs text-[var(--muted-foreground)]">{m.help}</span>
            </span>
          </label>
        ))}
      </fieldset>

      {showSteps && (
        <fieldset className="flex flex-col gap-3">
          <legend className="mb-1 text-sm font-semibold">Steps</legend>
          {steps.length === 0 && (
            <p className="text-xs text-[var(--muted-foreground)]">
              No step: anyone who can approve test cases may decide.
            </p>
          )}
          {steps.map((step, i) => (
            <div key={i} className="grid gap-2 rounded-[var(--radius-control)] border border-[var(--border)] p-3 md:grid-cols-[1fr_1fr_auto] md:items-end">
              <div className="flex flex-col gap-1.5">
                <Label htmlFor={`step-name-${i}`}>Step {i + 1} name</Label>
                <Input
                  id={`step-name-${i}`}
                  maxLength={80}
                  value={step.name}
                  onChange={(e) => setSteps(steps.map((s, n) => (n === i ? { ...s, name: e.target.value } : s)))}
                />
              </div>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor={`step-role-${i}`}>Decided by role</Label>
                <Select
                  id={`step-role-${i}`}
                  value={step.role_id}
                  onChange={(e) => setSteps(steps.map((s, n) => (n === i ? { ...s, role_id: e.target.value } : s)))}
                >
                  <option value="">Choose a role…</option>
                  {(roles.data ?? []).map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name}
                    </option>
                  ))}
                </Select>
              </div>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="max-md:min-h-11"
                aria-label={`Remove step ${i + 1}`}
                onClick={() => setSteps(steps.filter((_, n) => n !== i))}
              >
                <Trash2 aria-hidden="true" className="size-4" />
              </Button>
            </div>
          ))}
          {steps.length < maxSteps && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="self-start max-md:min-h-11"
              onClick={() => setSteps([...steps, { name: '', role_id: '' }])}
            >
              <Plus aria-hidden="true" className="size-4" /> Add step
            </Button>
          )}
          <p className="text-xs text-[var(--muted-foreground)]">
            Only roles that hold the permission to approve repository test cases are listed. An
            Admin can always decide any step. Nobody decides a test case they submitted, or two
            steps of the same review.
          </p>
        </fieldset>
      )}

      {error && (
        <p role="alert" className="text-xs text-[var(--destructive)] lg:col-span-2">
          {error}
        </p>
      )}
      <div className="lg:col-span-2">
        <Button type="submit" size="sm" className="max-md:min-h-11" disabled={save.isPending || incomplete || !stepCountOk}>
          {save.isPending ? 'Saving…' : 'Save settings'}
        </Button>
        {mode === 'multi' && !stepCountOk && (
          <span className="ml-3 text-xs text-[var(--muted-foreground)]">Multi-level needs at least two steps.</span>
        )}
      </div>
    </form>
  )
}
