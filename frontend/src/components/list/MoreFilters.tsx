import { ChevronDown, ChevronRight } from 'lucide-react'
import { type ReactNode, useId, useState } from 'react'

/**
 * The less common filters of a list, behind one "More filters" disclosure inside the Filters panel
 * (desktop popover and phone sheet alike). It starts open when one of them is already set, so an
 * active filter is never hidden, and shows how many are set. The controls stay mounted while it is
 * closed, so text typed but not yet committed is not lost.
 */
export function MoreFilters({ activeCount, children }: { activeCount: number; children: ReactNode }) {
  const [open, setOpen] = useState(activeCount > 0)
  const bodyId = useId()
  const Chevron = open ? ChevronDown : ChevronRight
  return (
    <div className="flex flex-col gap-4 border-t border-[var(--border)] pt-2">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={bodyId}
        onClick={() => setOpen((v) => !v)}
        className="flex min-h-9 w-full items-center gap-2 rounded-[var(--radius-control)] text-left text-sm font-medium hover:bg-[var(--muted)] focus-visible:outline-2 focus-visible:outline-[var(--ring)] max-md:min-h-11"
      >
        <Chevron className="size-4 shrink-0" aria-hidden="true" />
        More filters
        {activeCount > 0 && (
          <span className="rounded-full bg-[var(--muted)] px-1.5 text-xs tabular-nums">
            {activeCount}
            <span className="sr-only"> active</span>
          </span>
        )}
      </button>
      <div id={bodyId} hidden={!open} className={open ? 'flex flex-col gap-4' : 'hidden'}>
        {children}
      </div>
    </div>
  )
}
