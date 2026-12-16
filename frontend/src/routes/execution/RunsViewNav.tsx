import { Link } from 'react-router-dom'

import { cn } from '@/lib/utils'

/** Path of the Active executions view of Test Runs. */
export const ACTIVE_EXECUTIONS_PATH = '/test-runs?tab=executions'

/**
 * The two views of the Test Runs page: every run, and the queue of run cases waiting to be
 * executed. Plain links, so each view has its own URL and Back works.
 */
export function RunsViewNav({ current }: { current: 'runs' | 'executions' }) {
  const items = [
    { key: 'runs', label: 'All runs', to: '/test-runs' },
    { key: 'executions', label: 'Active executions', to: ACTIVE_EXECUTIONS_PATH },
  ] as const
  return (
    <nav aria-label="Test runs views" className="flex gap-1 border-b border-[var(--border)]">
      {items.map((item) => (
        <Link
          key={item.key}
          to={item.to}
          aria-current={current === item.key ? 'page' : undefined}
          className={cn(
            'inline-flex h-10 items-center rounded-t-md border-b-2 px-3 text-sm font-medium transition-colors max-md:min-h-11',
            current === item.key
              ? 'border-[var(--primary)] text-[var(--foreground)]'
              : 'border-transparent text-[var(--muted-foreground)] hover:text-[var(--foreground)]',
          )}
        >
          {item.label}
        </Link>
      ))}
    </nav>
  )
}
