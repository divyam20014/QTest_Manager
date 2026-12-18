import { ChevronDown } from 'lucide-react'
import { Link } from 'react-router-dom'

import { type TestRun } from '@/api/execution'
import { Badge } from '@/components/ui/badge'
import { humanizeKey } from '@/lib/labels'
import { RUN_CASE_STATUS_TONE } from '@/lib/statusTones'
import { cn } from '@/lib/utils'

/** The left rail of the console: the cases in this run, with the one being executed highlighted.
 * On a phone it is a collapsed "cases in this run" header so the steps come first. */
export function RunCasesPanel({
  cockpit,
  run,
  runName,
  runId,
  runCaseId,
  open: casesOpen,
  onToggle,
}: {
  cockpit: boolean
  run: TestRun | undefined
  runName: string | undefined
  runId: string | null | undefined
  runCaseId: string | undefined
  open: boolean
  onToggle: () => void
}) {
  return (
  <aside aria-label="Test cases in this run" className={cn('flex shrink-0 flex-col overflow-hidden rounded-[var(--radius-card)] border border-[var(--border)] bg-[var(--surface)] shadow-[var(--shadow-card)] xl:w-64', cockpit && 'cockpit-panel')}>
    <div className="flex shrink-0 items-center justify-between gap-2 border-b border-[var(--border)] p-3 max-xl:border-b-0 max-xl:py-1">
      <div className="min-w-0">
        <p className="text-xs font-semibold uppercase tracking-wide text-[var(--muted-foreground)]">Test Run</p>
        <p className="truncate text-sm font-medium">{runName ?? '—'}</p>
      </div>
      {run && (
        <button
          type="button"
          onClick={() => onToggle()}
          aria-expanded={casesOpen}
          aria-controls="run-cases-list"
          className="inline-flex min-h-11 shrink-0 items-center gap-1 rounded-[var(--radius-control)] px-2 text-sm text-[var(--muted-foreground)] xl:hidden"
        >
          {run.cases.length} cases
          <ChevronDown className={cn('size-4 transition-transform motion-reduce:transition-none', casesOpen && 'rotate-180')} aria-hidden="true" />
        </button>
      )}
    </div>
    <div
      id="run-cases-list"
      className={cn('flex-1 overflow-y-auto p-2 max-xl:max-h-72 max-xl:border-t max-xl:border-[var(--border)]', !casesOpen && 'max-xl:hidden')}
    >
      {!run && (
        <p className="p-2 text-xs text-[var(--muted-foreground)]">
          No run context — opened outside a test run.
        </p>
      )}
      {run?.cases.map((c) => (
        <Link
          key={c.id}
          to={`/test-run-cases/${c.id}?runId=${runId}`}
          className={cn(
            'flex flex-col gap-1 rounded-[var(--radius-control)] px-2.5 py-2 text-sm relative transition-[background-color,transform] duration-[var(--motion-base)] hover:bg-[var(--muted)] hover:translate-x-0.5 max-md:min-h-11 max-md:justify-center',
            c.id === runCaseId && 'bg-[var(--brand-muted)] font-semibold before:absolute before:inset-y-2 before:left-0 before:w-1 before:rounded-full before:bg-[image:var(--gradient-brand)]',
          )}
        >
          <span className="truncate">{c.title}</span>
          <span className="flex items-center justify-between gap-2">
            <Badge tone={RUN_CASE_STATUS_TONE[c.status]} className="text-xs">
              {humanizeKey(c.status)}
            </Badge>
            <span className="text-xs text-[var(--muted-foreground)]">
              {c.passed_count}/{c.step_count}
            </span>
          </span>
        </Link>
      ))}
    </div>
  </aside>
  )
}
