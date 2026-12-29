import { AlertTriangle, Loader2 } from 'lucide-react'
import { Link } from 'react-router-dom'

/** ADR-229: shown while an AI feature runs in the background on the organization's own model. */
export function AIProgressNote({ pending, progress }: { pending: boolean; progress?: string | null }) {
  if (!pending) return null
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex items-start gap-2 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--muted)] p-2 text-xs text-[var(--muted-foreground)]"
    >
      <Loader2 className="mt-0.5 size-3.5 shrink-0 animate-spin motion-reduce:animate-none" aria-hidden="true" />
      <div className="flex flex-col gap-0.5">
        <span className="font-medium text-[var(--foreground)]">{progress || 'Waiting for the AI model'}</span>
        <span>
          This usually takes 1–2 minutes. It keeps running if you close this; you can find it under{' '}
          <Link to="/ai?tab=tasks" className="text-[var(--link)] hover:underline">
            AI › Tasks
          </Link>
          .
        </span>
      </div>
    </div>
  )
}

/** Warnings a finished AI run returned with its result. */
export function AIWarnings({ warnings }: { warnings?: string[] }) {
  if (!warnings || warnings.length === 0) return null
  return (
    <ul className="flex flex-col gap-1 rounded-[var(--radius-control)] bg-[var(--status-warning-bg)] p-2 text-xs text-[var(--foreground)]">
      {warnings.map((w, i) => (
        <li key={i} className="flex items-start gap-1.5">
          <AlertTriangle className="mt-0.5 size-3.5 shrink-0 text-[var(--status-warning)]" aria-hidden="true" />
          <span>{w}</span>
        </li>
      ))}
    </ul>
  )
}
