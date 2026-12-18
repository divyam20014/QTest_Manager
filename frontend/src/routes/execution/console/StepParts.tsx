import { useId, useState } from 'react'
import { Bug } from 'lucide-react'

import { type Defect } from '@/api/defects'
import { type ExecutionStep, type Verdict } from '@/api/execution'
import { AttachmentsPanel } from '@/components/AttachmentsCard'
import { CommentsPanel } from '@/components/CommentsCard'
import { Badge } from '@/components/ui/badge'
import { StatusBadge } from '@/components/ui/StatusBadge'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { formatDurationMs } from '@/lib/duration'
import { VERDICT_TONE } from '@/lib/statusTones'
import { LiveElapsed } from '@/routes/execution/console/LiveElapsed'

export function StepCard({
  step,
  isCurrent,
  defects,
  onOpenDefect,
  onVerdict,
  isSubmitting,
  disabled,
  timerPaused,
  hideTimer,
}: {
  step: ExecutionStep
  isCurrent: boolean
  defects: Defect[]
  onOpenDefect: (defect: Defect) => void
  onVerdict: (verdict: Verdict, actualResult?: string) => void
  isSubmitting: boolean
  disabled: boolean
  // ADR-075: the step timer does not run while the case is blocked.
  timerPaused: boolean
  hideTimer?: boolean
}) {
  return (
    <div
      className={`qth-rise-in rounded-[var(--radius-card)] border bg-[var(--surface)] p-5 transition-[border-color,box-shadow] duration-[var(--motion-base)] ${isCurrent ? 'border-[var(--primary)] shadow-[0_0_0_3px_var(--brand-muted),var(--shadow-card)]' : 'border-[var(--border)] shadow-[var(--shadow-sm)]'}`}
    >
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="break-words text-sm font-medium max-md:text-base">
            {step.step_number}. {step.action}
          </p>
          <p className="break-words text-sm text-[var(--muted-foreground)] max-md:text-base">Expected: {step.expected}</p>
          {defects.length > 0 && (
            <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
              <Badge tone="critical" className="gap-1"><Bug className="size-3" aria-hidden="true" />Defect reported</Badge>
              {defects.map((d) => (
                <button
                  key={d.id}
                  type="button"
                  onClick={() => onOpenDefect(d)}
                  aria-haspopup="dialog"
                  aria-label={`View defect: ${d.title}`}
                  className="inline-flex max-w-full items-center gap-1 rounded-full border border-[var(--status-serious)] px-2.5 py-0.5 text-xs font-medium text-[var(--foreground)] transition-colors hover:bg-[var(--muted)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--ring)] motion-reduce:transition-none max-md:min-h-11 max-md:px-3 max-md:text-sm"
                >
                  <Bug className="size-3.5 shrink-0 text-[var(--status-serious)]" aria-hidden="true" />
                  <span className="truncate">{d.title}</span>
                </button>
              ))}
            </div>
          )}
          {isCurrent && step.opened_at && !step.verdict && !hideTimer && (
            <div>
              {timerPaused ? (
                <span className="mt-1 inline-flex text-xs text-[var(--muted-foreground)] max-md:text-sm">
                  Timer paused while blocked
                </span>
              ) : (
                <LiveElapsed openedAt={step.opened_at} />
              )}
            </div>
          )}
        </div>
        {step.verdict && (
          <div className="flex shrink-0 flex-col items-end gap-1">
            <StatusBadge tone={VERDICT_TONE[step.verdict]}>{step.verdict}</StatusBadge>
            {step.duration_ms !== null && (
              <span
                className="text-xs tabular-nums text-[var(--muted-foreground)]"
                title={`${step.duration_ms.toLocaleString()} ms`}
              >
                {formatDurationMs(step.duration_ms)}
              </span>
            )}
          </div>
        )}
      </div>

      {/* BRD Journey 4: after a fix, a previously-verdicted step (most
       * often a Fail) can be re-run and re-verdicted within the same test
       * run -- the backend already supports this (ADR-024 recomputes the
       * case rollup from scratch from current verdicts), so the console
       * must offer it, not just the one-shot "current step" flow above.
       * The sticky bottom bar handles the current step's actions; this
       * inline control is only for re-verdicting an already-answered step. */}
      {!isCurrent && step.verdict && !disabled && <ReverdictControl onVerdict={onVerdict} isSubmitting={isSubmitting} />}

      <StepAttachments stepId={step.id} />
      <StepComments stepId={step.id} />
    </div>
  )
}

// Phase 7 (GAP-75): lets a tester attach evidence (a screenshot, a log
// file) directly to the step they're executing, not just to the defect
// filed afterward -- collapsed by default so it doesn't crowd the console's
// already-dense step list.
export function StepAttachments({ stepId }: { stepId: string }) {
  const [open, setOpen] = useState(false)

  return (
    <div className="mt-2 border-t border-[var(--border)] pt-2">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="inline-flex text-xs text-[var(--muted-foreground)] underline-offset-2 hover:underline max-md:min-h-11 max-md:items-center max-md:text-sm"
      >
        {open ? 'Hide attachments' : 'Attachments'}
      </button>
      {open && (
        <div className="mt-2">
          <AttachmentsPanel ownerType="execution_step" ownerId={stepId} />
        </div>
      )}
    </div>
  )
}

// Phase 8 (GAP-74): same collapsed-by-default placement as StepAttachments,
// reusing the same polymorphic owner_type pattern.
export function StepComments({ stepId }: { stepId: string }) {
  const [open, setOpen] = useState(false)

  return (
    <div className="mt-2 border-t border-[var(--border)] pt-2">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="inline-flex text-xs text-[var(--muted-foreground)] underline-offset-2 hover:underline max-md:min-h-11 max-md:items-center max-md:text-sm"
      >
        {open ? 'Hide comments' : 'Comments'}
      </button>
      {open && (
        <div className="mt-2">
          <CommentsPanel ownerType="execution_step" ownerId={stepId} />
        </div>
      )}
    </div>
  )
}

export function ReverdictControl({
  onVerdict,
  isSubmitting,
}: {
  onVerdict: (verdict: Verdict, actualResult?: string) => void
  isSubmitting: boolean
}) {
  const [open, setOpen] = useState(false)
  const [actual, setActual] = useState('')
  const [error, setError] = useState<string | null>(null)
  const id = useId()

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="mt-2 inline-flex text-xs text-[var(--muted-foreground)] underline-offset-2 hover:underline max-md:min-h-11 max-md:items-center max-md:text-sm"
      >
        Re-run step
      </button>
    )
  }

  function submit(verdict: Verdict) {
    if (verdict === 'fail' && !actual.trim()) {
      setError('Describe what actually happened to fail this step.')
      return
    }
    onVerdict(verdict, verdict === 'ignore' ? undefined : actual)
    setOpen(false)
    setActual('')
    setError(null)
  }

  return (
    <div className="mt-3 flex flex-col gap-2">
      <div className="flex flex-col gap-1">
        <label htmlFor={id} className="text-xs font-medium">
          Actual result <span className="font-normal text-[var(--muted-foreground)]">(required to fail, optional for Pass)</span>
        </label>
        <Textarea
          id={id}
          rows={2}
          className="min-h-14"
          value={actual}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${id}-error` : undefined}
          onChange={(e) => {
            setActual(e.target.value)
            setError(null)
          }}
        />
        {error && (
          <p id={`${id}-error`} role="alert" className="text-xs text-[var(--destructive)]">
            {error}
          </p>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="success" onClick={() => submit('pass')} disabled={isSubmitting}>
          Pass
        </Button>
        <Button size="sm" variant="destructive" onClick={() => submit('fail')} disabled={isSubmitting}>
          Fail
        </Button>
        <Button size="sm" variant="outline" onClick={() => submit('ignore')} disabled={isSubmitting}>
          N/A
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setOpen(false)} disabled={isSubmitting}>
          Cancel
        </Button>
      </div>
    </div>
  )
}
