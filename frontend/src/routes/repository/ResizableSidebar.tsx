import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowLeftRight, PanelLeftClose, PanelLeftOpen } from 'lucide-react'

import { cn } from '@/lib/utils'

export type Dock = 'left' | 'right'

const MIN = 200
const MAX = 560
const DEFAULT = 256
const RAIL = 40
const KEY = 'repo-structure-layout'
const STEP = 16

type Layout = { width: number; dock: Dock; collapsed: boolean }

const clamp = (n: number) => Math.min(MAX, Math.max(MIN, Math.round(n)))

function load(): Layout {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? '{}') as Partial<Layout>
    return {
      width: typeof raw.width === 'number' ? clamp(raw.width) : DEFAULT,
      dock: raw.dock === 'right' ? 'right' : 'left',
      collapsed: raw.collapsed === true,
    }
  } catch {
    return { width: DEFAULT, dock: 'left', collapsed: false }
  }
}

/** Layout of the structure panel beside the case list: drag the edge (or use the arrow keys on it)
 * to resize, double-click the edge to reset, collapse it to a rail, or dock it to the other side.
 * The choice is remembered in this browser. On a phone the panel simply stacks above the list. */
export function useStructureLayout() {
  const [layout, setLayout] = useState<Layout>(load)
  const dragging = useRef(false)

  useEffect(() => {
    try {
      localStorage.setItem(KEY, JSON.stringify(layout))
    } catch {
      /* storage can be blocked; the layout then lasts for this visit only */
    }
  }, [layout])

  const setWidth = useCallback((width: number) => setLayout((l) => ({ ...l, width: clamp(width) })), [])
  const toggleDock = () => setLayout((l) => ({ ...l, dock: l.dock === 'left' ? 'right' : 'left' }))
  const toggleCollapsed = () => setLayout((l) => ({ ...l, collapsed: !l.collapsed }))
  const reset = () => setLayout((l) => ({ ...l, width: DEFAULT }))

  const startDrag = (e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault()
    const startX = e.clientX
    const startWidth = layout.width
    const sign = layout.dock === 'left' ? 1 : -1
    dragging.current = true
    const move = (ev: PointerEvent) => setWidth(startWidth + sign * (ev.clientX - startX))
    const up = () => {
      dragging.current = false
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      document.body.style.userSelect = ''
      document.body.style.cursor = ''
    }
    document.body.style.userSelect = 'none'
    document.body.style.cursor = 'col-resize'
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }

  const onKeyDown = (e: React.KeyboardEvent) => {
    const grow = layout.dock === 'left' ? 'ArrowRight' : 'ArrowLeft'
    const shrink = layout.dock === 'left' ? 'ArrowLeft' : 'ArrowRight'
    if (e.key === grow) setWidth(layout.width + STEP)
    else if (e.key === shrink) setWidth(layout.width - STEP)
    else if (e.key === 'Home') setWidth(MIN)
    else if (e.key === 'End') setWidth(MAX)
    else return
    e.preventDefault()
  }

  const size = layout.collapsed ? RAIL : layout.width
  return {
    layout,
    gridStyle: {
      '--structure-cols': layout.dock === 'left' ? `${size}px minmax(0,1fr)` : `minmax(0,1fr) ${size}px`,
    } as React.CSSProperties,
    toggleDock,
    toggleCollapsed,
    reset,
    startDrag,
    onKeyDown,
  }
}

type Api = ReturnType<typeof useStructureLayout>

export function ResizableSidebar({ api, children }: { api: Api; children: React.ReactNode }) {
  const { layout, toggleDock, toggleCollapsed, reset, startDrag, onKeyDown } = api
  const { collapsed, dock } = layout
  const edge = dock === 'left' ? 'md:-right-3' : 'md:-left-3'

  return (
    <aside
      className={cn(
        'relative min-h-0 min-w-0 rounded-[var(--radius-card)] border border-[var(--border)] bg-[var(--surface)] shadow-[var(--shadow-card)] p-2',
        dock === 'right' && 'md:order-2',
      )}
    >
      <div className={cn('mb-1 flex items-center gap-1 max-md:hidden', collapsed ? 'flex-col' : 'justify-end')}>
        <button
          type="button"
          aria-label={collapsed ? 'Expand structure panel' : 'Collapse structure panel'}
          title={collapsed ? 'Expand' : 'Collapse'}
          aria-expanded={!collapsed}
          className="inline-flex size-7 items-center justify-center rounded-[var(--radius-control)] text-[var(--muted-foreground)] hover:bg-[var(--muted)] hover:text-[var(--foreground)]"
          onClick={toggleCollapsed}
        >
          {collapsed === (dock === 'left') ? (
            <PanelLeftOpen className="size-4" aria-hidden="true" />
          ) : (
            <PanelLeftClose className="size-4" aria-hidden="true" />
          )}
        </button>
        {!collapsed && (
          <button
            type="button"
            aria-label={`Move structure panel to the ${dock === 'left' ? 'right' : 'left'}`}
            title={`Move to the ${dock === 'left' ? 'right' : 'left'}`}
            className="inline-flex size-7 items-center justify-center rounded-[var(--radius-control)] text-[var(--muted-foreground)] hover:bg-[var(--muted)] hover:text-[var(--foreground)]"
            onClick={toggleDock}
          >
            <ArrowLeftRight className="size-4" aria-hidden="true" />
          </button>
        )}
      </div>

      {/* Kept mounted while collapsed so the folds, filter and open dialogs are not lost. */}
      <div className={cn('md:h-[calc(100%-2rem)] md:min-h-0', collapsed && 'md:hidden')}>{children}</div>

      {!collapsed && (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize structure panel"
          aria-valuemin={MIN}
          aria-valuemax={MAX}
          aria-valuenow={layout.width}
          tabIndex={0}
          title="Drag to resize, double-click to reset"
          className={cn(
            'group absolute inset-y-0 z-10 w-3 cursor-col-resize touch-none focus-visible:outline-2 focus-visible:outline-[var(--ring)] max-md:hidden',
            edge,
          )}
          onPointerDown={startDrag}
          onDoubleClick={reset}
          onKeyDown={onKeyDown}
        >
          <span className="absolute inset-y-2 left-1/2 w-0.5 -translate-x-1/2 rounded-[var(--radius-control)] bg-transparent transition-colors group-hover:bg-[var(--brand)] group-focus-visible:bg-[var(--brand)]" />
        </div>
      )}
    </aside>
  )
}
