import type { ReactNode } from 'react'
import { useRef } from 'react'
import { X } from 'lucide-react'

import { useOverlayBehavior } from '@/components/ui/useOverlayBehavior'
import { Portal } from '@/components/ui/portal'
import { useIsMobile } from '@/lib/useMediaQuery'
import { cn } from '@/lib/utils'

/**
 * A route-backed pop-up for the big create forms (New Test Case, New Defect). It is a wide centred
 * panel (a bottom sheet on phones) with a pinned header, a scrolling body and a sticky action bar
 * inside the form. Closing (X, Escape, backdrop) calls `onClose`, which the page routes through its
 * unsaved-changes guard.
 */
function FormModalImpl({
  title,
  description,
  actions,
  onClose,
  children,
}: {
  title: string
  description?: string
  actions?: ReactNode
  onClose: () => void
  children: ReactNode
}) {
  const panelRef = useRef<HTMLDivElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  const isMobile = useIsMobile()
  useOverlayBehavior(true, onClose, panelRef, closeRef)

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-[var(--overlay-backdrop)] backdrop-blur-sm md:items-center md:p-6"
      style={{ animation: 'qth-fade-in 0.15s ease-out' }}
      onClick={onClose}
      role="presentation"
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onClick={(e) => e.stopPropagation()}
        style={{ animation: isMobile ? 'qth-sheet-in 0.2s ease-out' : 'qth-scale-in 0.16s ease-out' }}
        className={cn(
          ' shadow-lg relative flex max-h-[92vh] w-full max-w-4xl flex-col rounded-xl border border-[var(--border)] bg-[var(--surface-raised)]',
          'max-md:max-h-[94svh] max-md:max-w-none max-md:rounded-b-none max-md:rounded-t-2xl max-md:border-b-0',
        )}
      >
        <div className="flex shrink-0 items-start justify-between gap-3 border-b border-[var(--border)] px-6 py-4 max-md:px-4">
          <div className="min-w-0">
            <h2 className="text-base font-semibold">{title}</h2>
            {description && <p className="mt-0.5 text-xs text-[var(--muted-foreground)]">{description}</p>}
          </div>
          <div className="flex shrink-0 items-center gap-1">
            {actions}
            <button
              ref={closeRef}
              type="button"
              onClick={onClose}
              aria-label="Close dialog"
              className="flex size-9 items-center justify-center rounded-md text-[var(--muted-foreground)] transition-colors hover:bg-[var(--muted)] hover:text-[var(--foreground)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--ring)] max-md:size-11"
            >
              <X className="size-4" />
            </button>
          </div>
        </div>
        <div className="overflow-y-auto overscroll-contain px-6 pt-5 max-md:px-4">{children}</div>
      </div>
    </div>
  )
}

/** Rendered under <body> (see Portal) so no transformed ancestor can clip it. */
export function FormModal(props: React.ComponentProps<typeof FormModalImpl>) {
  return (
    <Portal>
      <FormModalImpl {...props} />
    </Portal>
  )
}
