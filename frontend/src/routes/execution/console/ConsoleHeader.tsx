import { Ban, Gauge, PauseCircle } from 'lucide-react'

import { type ExecutionStep } from '@/api/execution'
import { cn } from '@/lib/utils'

import { LiveElapsed } from './LiveElapsed'

/** Title, cockpit toggle, progress bar and (in cockpit mode) the status line above the steps. */
export function ConsoleHeader({
  cockpit,
  onToggleCockpit,
  title,
  progressPercent,
  answeredCount,
  stepCount,
  blocked,
  runPaused,
  runLocked,
  currentStep,
}: {
  cockpit: boolean
  onToggleCockpit: () => void
  title: string
  progressPercent: number
  answeredCount: number
  stepCount: number
  blocked: boolean
  runPaused: boolean
  runLocked: boolean
  currentStep: ExecutionStep | null
}) {
  return (
  <div className={cn('shrink-0 border-b border-[var(--border)] bg-[image:linear-gradient(180deg,var(--brand-muted),transparent)] p-5', cockpit && 'cockpit-header cockpit-dense')}>
    <div className="flex items-start justify-between gap-2">
      <h1 className="min-w-0 break-words text-xl font-bold tracking-tight">{title}</h1>
      <button
        type="button"
        aria-pressed={cockpit}
        onClick={() => onToggleCockpit()}
        className={cn(
          'inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-full border border-[var(--border)] px-3.5 text-sm font-semibold transition-[background-color,transform] active:scale-95 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--ring)]',
          cockpit ? 'bg-[var(--primary)] text-[var(--primary-foreground)]' : 'text-[var(--foreground)] hover:bg-[var(--muted)]',
        )}
      >
        <Gauge className="size-4" aria-hidden="true" />
        Cockpit mode
      </button>
    </div>
    <div className={cn('mt-3 h-2.5 w-full overflow-hidden rounded-full bg-[var(--muted)]', cockpit && 'cockpit-track')}>
      <div className="qth-grow h-full rounded-full bg-[image:var(--gradient-brand)] transition-all duration-500" style={{ width: `${progressPercent}%` }} />
    </div>
    <p className="mt-1 text-xs text-[var(--muted-foreground)]">
      {answeredCount}/{stepCount} steps complete
    </p>
    {cockpit && (
      <div className="cockpit-statusbar mt-2 flex flex-wrap items-center gap-x-4 gap-y-1">
        {blocked ? (
          <span className="inline-flex items-center gap-1.5 text-[var(--status-critical)]">
            <Ban className="size-4" aria-hidden="true" />
            Blocked
          </span>
        ) : runPaused ? (
          <span className="inline-flex items-center gap-1.5 text-[var(--status-warning)]">
            <PauseCircle className="size-4" aria-hidden="true" />
            Run paused
          </span>
        ) : null}
        {currentStep && currentStep.opened_at && blocked && (
          <span className="text-[var(--muted-foreground)]">Timer paused while blocked</span>
        )}
        {currentStep && currentStep.opened_at && !blocked && !runLocked && (
          <LiveElapsed openedAt={currentStep.opened_at} cockpit />
        )}
        {currentStep && (
          <span className="text-[var(--muted-foreground)]">
            Step {currentStep.step_number} of {stepCount}
          </span>
        )}
      </div>
    )}
  </div>
  )
}
