import { ChevronDown, History, Star, X } from 'lucide-react'
import {
  type ComponentType,
  type ReactNode,
  type Ref,
  type RefObject,
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
} from 'react'
import { Link, useLocation } from 'react-router-dom'

import { PIN_ICON } from '@/components/pinIcons'
import { useActiveProject } from '@/lib/activeProject'
import { useAuth } from '@/lib/auth'
import { navBadgeLabel, navBadgeText } from '@/lib/navBadges'
import {
  type BadgeCounts,
  type NavChild,
  type NavLeaf,
  groupEntries,
  isLeafActive,
  leafBadge,
  leafChildren,
} from '@/lib/navRegistry'
import { PIN_TYPE_LABEL, type PinnedItem, pinKey } from '@/lib/pinnedItems'
import { useFavourites } from '@/lib/useFavourites'
import { useRecents } from '@/lib/useRecents'
import { cn } from '@/lib/utils'

type Icon = ComponentType<{ className?: string }>

// ---- shared styling --------------------------------------------------------------

const FOCUS =
  'outline-offset-[-2px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--sidebar-accent)]'
const ROW =
  'group/row relative flex h-10 w-full items-center gap-3 rounded-xl px-3 text-sm text-[var(--sidebar-foreground)] transition-[background-color,color,box-shadow] duration-[var(--motion-base)] ease-[var(--ease-out)] hover:bg-[var(--sidebar-bg-raised)] hover:text-[var(--sidebar-active-foreground)] active:scale-[0.985] motion-reduce:transition-none motion-reduce:active:scale-100'
// Active page: soft brand-tinted fill, a glowing pill on the leading edge and a brand-coloured icon,
// so the state is not carried by colour alone.
const ACTIVE =
  'bg-[linear-gradient(90deg,var(--sidebar-active-bg),transparent_135%)] font-semibold text-[var(--sidebar-active-foreground)] shadow-[inset_0_0_0_1px_var(--brand-muted),0_6px_16px_-10px_var(--sidebar-accent)] before:absolute before:inset-y-2.5 before:left-0 before:w-[3px] before:rounded-full before:bg-[image:var(--gradient-brand)] before:shadow-[0_0_10px_var(--sidebar-accent)] before:animate-[qth-grow-x_300ms_var(--ease-spring)] [&_svg]:text-[var(--sidebar-accent)]'

const COMPACT = 'h-9 [@media(max-height:820px)]:h-8'

function rowClass(opts: { rail?: boolean; active?: boolean; className?: string }) {
  return cn(ROW, FOCUS, opts.rail && 'justify-center', opts.active && ACTIVE, opts.className)
}

// ---- remembered open/closed state -------------------------------------------------

function readOpenState(key: string | null): Record<string, boolean> {
  if (!key) return {}
  try {
    const raw = localStorage.getItem(key)
    const data: unknown = raw ? JSON.parse(raw) : {}
    if (typeof data !== 'object' || data === null || Array.isArray(data)) return {}
    return Object.fromEntries(Object.entries(data).filter(([, v]) => typeof v === 'boolean'))
  } catch {
    return {}
  }
}

/**
 * Open/closed state of the menu groups, their submenus and the Favourites / Recent sections,
 * remembered per tenant and user. Everything but a submenu is open until the user closes it. Storage failures just mean the state is not
 * remembered across reloads.
 */
function useOpenState() {
  const { user } = useAuth()
  const key = user ? `qtesthub:nav-groups:${user.tenant_id}:${user.user_id}` : null
  const [store, setStore] = useState(() => ({ key, data: readOpenState(key) }))
  // A different signed-in user reads their own remembered state.
  const data = store.key === key ? store.data : readOpenState(key)

  const setOpen = useCallback(
    (id: string, value: boolean) => {
      setStore((prev) => {
        const base = prev.key === key ? prev.data : readOpenState(key)
        if (base[id] === value) return prev.key === key ? prev : { key, data: base }
        const next = { ...base, [id]: value }
        if (key) {
          try {
            localStorage.setItem(key, JSON.stringify(next))
          } catch {
            // Blocked storage: the toggle still works for this page view.
          }
        }
        return { key, data: next }
      })
    },
    [key],
  )

  return { isOpen: (id: string, byDefault = true) => data[id] ?? byDefault, setOpen }
}

/** Animated show / hide. `invisible` also takes the closed content out of the tab order and the accessibility tree. */
function Collapsible({ open, id, children }: { open: boolean; id?: string; children: ReactNode }) {
  return (
    <div
      id={id}
      className={cn(
        'grid transition-[grid-template-rows,visibility] duration-200 motion-reduce:transition-none',
        open ? 'visible grid-rows-[1fr]' : 'invisible grid-rows-[0fr]',
      )}
    >
      <div className="min-h-0 overflow-hidden">{children}</div>
    </div>
  )
}

function Chevron({ open }: { open: boolean }) {
  return (
    <ChevronDown
      aria-hidden="true"
      className={cn('size-3.5 shrink-0 transition-transform duration-200 motion-reduce:transition-none', !open && '-rotate-90')}
    />
  )
}

// ---- collapsed-rail tooltip --------------------------------------------------------

// The nav is overflow-clipped, so tooltips are position:fixed, placed from the element's
// bounding box on hover / keyboard focus; Escape dismisses.
function useRailTip(enabled: boolean, externalRef?: RefObject<HTMLElement | null>) {
  const [tip, setTip] = useState<{ top: number; left: number } | null>(null)
  const ownRef = useRef<HTMLElement>(null)
  const ref = externalRef ?? ownRef
  const show = () => {
    if (!enabled || !ref.current) return
    const r = ref.current.getBoundingClientRect()
    setTip({ top: r.top + r.height / 2, left: r.right + 8 })
  }
  const hide = () => setTip(null)
  useEffect(() => {
    if (!tip) return undefined
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setTip(null)
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [tip])
  return { ref, tip, events: { onMouseEnter: show, onMouseLeave: hide, onFocus: show, onBlur: hide } }
}

function RailTooltip({ tip, label }: { tip: { top: number; left: number } | null; label: string }) {
  if (!tip) return null
  return (
    <span
      role="tooltip"
      style={{ top: tip.top, left: tip.left }}
      className="pointer-events-none fixed z-[var(--z-overlay)] -translate-y-1/2 whitespace-nowrap rounded-lg bg-[var(--foreground)] px-2.5 py-1.5 text-xs font-medium text-[var(--background)] shadow-lg animate-[qth-page-in_140ms_var(--ease-out)]"
    >
      {label}
    </span>
  )
}

// ---- one link -----------------------------------------------------------------------

export function SidebarLink({
  item,
  collapsed,
  counts,
  className,
  childCurrent,
  compact,
}: {
  item: NavLeaf
  /** Icon-rail rendering: icon only, with tooltip. */
  collapsed: boolean
  counts?: BadgeCounts
  className?: string
  /** A visible submenu row is the current page, so this row only marks the current section. */
  childCurrent?: boolean
  /** Shorter rows, so the single sidebar fits a laptop screen without scrolling. */
  compact?: boolean
}) {
  const { pathname } = useLocation()
  const { ref, tip, events } = useRailTip(collapsed)
  const active = isLeafActive(item, pathname)
  const badgeInfo = counts ? leafBadge(item, counts) : null
  const count = badgeInfo?.count ?? 0
  const badge = navBadgeText(count)
  const badgedLabel = badge ? navBadgeLabel(item.label, count, badgeInfo?.noun) : item.label

  const content = (
    <>
      <span className="relative flex shrink-0">
        <item.icon className="size-[18px] shrink-0 transition-transform duration-[var(--motion-base)] ease-[var(--ease-spring)] group-hover/row:scale-110 motion-reduce:transition-none" aria-hidden="true" />
        {badge && collapsed && (
          <span
            aria-hidden="true"
            className="absolute -right-1.5 -top-1.5 flex min-w-3.5 items-center justify-center rounded-full bg-[var(--sidebar-accent)] px-0.5 text-xs font-semibold leading-3.5 text-[var(--sidebar-bg)]"
          >
            {badge}
          </span>
        )}
      </span>
      {!collapsed && (
        <span className="truncate">
          {item.label}
          {badge && (
            <span className="sr-only">
              , {count} {badgeInfo?.noun ?? 'open'}
            </span>
          )}
        </span>
      )}
      {badge && !collapsed && (
        <span
          aria-hidden="true"
          className="ml-auto rounded-full bg-[var(--sidebar-accent)]/12 px-2 text-xs font-semibold leading-5 text-[var(--sidebar-accent)]"
        >
          {badge}
        </span>
      )}
    </>
  )

  const cls = rowClass({ rail: collapsed, active, className: cn(compact && COMPACT, className) })
  return (
    <>
      <Link
        ref={ref as Ref<HTMLAnchorElement>}
        to={item.to}
        aria-label={collapsed ? badgedLabel : undefined}
        aria-current={active ? (childCurrent ? 'true' : 'page') : undefined}
        data-testid={`nav-${item.id}`}
        className={cls}
        {...events}
      >
        {content}
      </Link>
      {collapsed && <RailTooltip tip={tip} label={badgedLabel} />}
    </>
  )
}

// ---- a link with an expandable submenu ----------------------------------------------

function SidebarSubmenu({
  item,
  items,
  counts,
  open,
  onToggle,
  compact,
}: {
  item: NavLeaf
  items: NavChild[]
  counts: BadgeCounts
  open: boolean
  onToggle: (open: boolean) => void
  compact?: boolean
}) {
  const location = useLocation()
  const panelId = useId()
  const childCurrent = open && items.some((c) => c.isActive(location))
  return (
    <div>
      <div className="relative">
        <SidebarLink item={item} collapsed={false} counts={counts} childCurrent={childCurrent} compact={compact} className="pr-10" />
        <button
          type="button"
          aria-expanded={open}
          aria-controls={panelId}
          aria-label={`${item.label} submenu`}
          data-testid={`nav-submenu-${item.id}`}
          onClick={() => onToggle(!open)}
          className={cn(
            'absolute right-1 top-1/2 flex size-7 -translate-y-1/2 items-center justify-center rounded-[var(--radius-control)] text-[var(--sidebar-foreground-muted)] transition-colors hover:bg-[var(--sidebar-bg)] hover:text-[var(--sidebar-active-foreground)] motion-reduce:transition-none',
            FOCUS,
          )}
        >
          <Chevron open={open} />
        </button>
      </div>
      <Collapsible open={open} id={panelId}>
        <ul className="ml-[1.375rem] mt-0.5 flex flex-col gap-0.5 border-l border-[var(--sidebar-border)] pl-2.5">
          {items.map((child) => {
            const active = child.isActive(location)
            return (
              <li key={child.label}>
                <Link
                  to={child.to}
                  aria-current={active ? 'page' : undefined}
                  className={rowClass({
                    className: cn(
                      'h-8 rounded-lg text-[13px]',
                      active && 'bg-[var(--sidebar-bg-raised)] font-medium text-[var(--sidebar-active-foreground)]',
                    ),
                  })}
                >
                  <span className="truncate">{child.label}</span>
                </Link>
              </li>
            )
          })}
        </ul>
      </Collapsible>
    </div>
  )
}

// ---- icon-rail flyout (favourites, recent) ---------------------------------------

function RailFlyout({
  icon: IconCmp,
  label,
  testId,
  children,
}: {
  icon: Icon
  label: string
  testId?: string
  children: ReactNode
}) {
  // Open for the page it was opened on: any navigation closes it without an effect.
  const { pathname } = useLocation()
  const [openAt, setOpenAt] = useState<string | null>(null)
  const open = openAt === pathname
  const setOpen = (value: boolean) => setOpenAt(value ? pathname : null)
  const [pos, setPos] = useState({ top: 0, left: 0 })
  const wrapRef = useRef<HTMLDivElement>(null)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const panelId = useId()
  const tipState = useRailTip(!open, buttonRef)

  useEffect(() => {
    if (!open) return undefined
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpenAt(null)
        buttonRef.current?.focus()
      }
    }
    const onMouseDown = (event: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(event.target as Node)) setOpenAt(null)
    }
    document.addEventListener('keydown', onKeyDown)
    document.addEventListener('mousedown', onMouseDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      document.removeEventListener('mousedown', onMouseDown)
    }
  }, [open])

  function toggle() {
    if (!open && buttonRef.current) {
      const r = buttonRef.current.getBoundingClientRect()
      setPos({ top: Math.max(8, r.top), left: r.right + 8 })
    }
    tipState.events.onMouseLeave()
    setOpen(!open)
  }

  return (
    <div
      ref={wrapRef}
      onBlur={(event) => {
        if (open && !wrapRef.current?.contains(event.relatedTarget as Node | null)) setOpen(false)
      }}
    >
      <button
        ref={buttonRef}
        type="button"
        aria-label={label}
        aria-expanded={open}
        aria-haspopup="true"
        aria-controls={open ? panelId : undefined}
        data-testid={testId}
        onClick={toggle}
        className={rowClass({ rail: true })}
        {...tipState.events}
      >
        <IconCmp className="size-4 shrink-0" aria-hidden="true" />
      </button>
      {!open && <RailTooltip tip={tipState.tip} label={label} />}
      {open && (
        <div
          id={panelId}
          role="group"
          aria-label={label}
          style={{ top: pos.top, left: pos.left, maxHeight: `calc(100vh - ${pos.top}px - 16px)` }}
          className="fixed z-[var(--z-overlay)] flex w-60 flex-col gap-0.5 overflow-y-auto rounded-2xl border border-[var(--sidebar-border)] bg-[var(--sidebar-bg)]/95 p-1.5 shadow-xl backdrop-blur-xl animate-[qth-page-in_180ms_var(--ease-out)]"
        >
          <p className="px-2.5 pb-1 pt-1 text-xs font-semibold uppercase tracking-wider text-[var(--sidebar-foreground-muted)]">
            {label}
          </p>
          {children}
        </div>
      )}
    </div>
  )
}

// ---- favourites and recent ---------------------------------------------------------

function PinnedRow({
  item,
  noun,
  onRemove,
}: {
  item: PinnedItem
  noun: 'favourites' | 'recent'
  onRemove: () => void
}) {
  const TypeIcon = PIN_ICON[item.type]
  const { pathname } = useLocation()
  const here = pathname === item.url.split('?')[0]
  const titleId = useId()
  return (
    <li className="group/pin relative">
      <Link
        to={item.url}
        title={`${PIN_TYPE_LABEL[item.type]}: ${item.title}`}
        className={rowClass({ active: here, className: 'pr-8' })}
      >
        <TypeIcon className="size-4 shrink-0" aria-hidden="true" />
        <span id={titleId} className="truncate">{item.title}</span>
      </Link>
      <button
        type="button"
        // The title is the description, not part of the name, so the button never matches a
        // search for a page's own words (an item called "Edited payout" is not an Edit button).
        aria-label={noun === 'favourites' ? 'Unpin favourite' : 'Clear from recent'}
        aria-describedby={titleId}
        onClick={onRemove}
        className="absolute right-1 top-1/2 flex size-6 -translate-y-1/2 items-center justify-center rounded-[var(--radius-control)] text-[var(--sidebar-foreground-muted)] opacity-0 hover:bg-[var(--sidebar-bg)] hover:text-[var(--sidebar-active-foreground)] focus-visible:opacity-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--sidebar-accent)] group-focus-within/pin:opacity-100 group-hover/pin:opacity-100 pointer-coarse:opacity-100"
      >
        <X className="size-3.5" aria-hidden="true" />
      </button>
    </li>
  )
}

function PinnedSection({
  id,
  label,
  noun,
  icon: IconCmp,
  items,
  collapsed,
  open,
  onToggle,
  onRemove,
}: {
  id: 'favourites' | 'recent'
  label: string
  noun: 'favourites' | 'recent'
  icon: Icon
  items: PinnedItem[]
  collapsed: boolean
  open: boolean
  onToggle: (open: boolean) => void
  onRemove: (key: string) => void
}) {
  const panelId = useId()
  if (items.length === 0) return null

  const rows = items.map((item) => (
    <PinnedRow key={pinKey(item)} item={item} noun={noun} onRemove={() => onRemove(pinKey(item))} />
  ))

  if (collapsed) {
    return (
      <RailFlyout icon={IconCmp} label={label} testId={`nav-pinned-${id}`}>
        <ul className="flex flex-col gap-0.5">{rows}</ul>
      </RailFlyout>
    )
  }

  return (
    <section aria-label={label} className="flex flex-col gap-0.5">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        data-testid={`nav-pinned-${id}`}
        onClick={() => onToggle(!open)}
        className={cn(
          ROW,
          FOCUS,
          'h-7 text-xs font-semibold uppercase tracking-[0.12em] text-[var(--sidebar-foreground-muted)] hover:bg-transparent',
        )}
      >
        <span className="truncate">{label}</span>
        <span className="ml-auto flex items-center gap-1.5 font-medium normal-case tracking-normal">
          <span aria-hidden="true">{items.length}</span>
          <ChevronDown
            aria-hidden="true"
            className={cn('size-3.5 transition-transform duration-150 motion-reduce:transition-none', !open && '-rotate-90')}
          />
        </span>
      </button>
      <ul id={panelId} hidden={!open} className="flex flex-col gap-0.5">
        {rows}
      </ul>
    </section>
  )
}

// ---- the whole navigation ------------------------------------------------------------

export function SidebarNav({
  entries,
  collapsed,
  counts,
  announcement,
  projectSwitcher,
}: {
  entries: NavLeaf[]
  collapsed: boolean
  counts: BadgeCounts
  /** Polite live-region text for badge changes. */
  announcement: string
  /** Single-sidebar layout: shown between the general entries and the project's own, which then need no headings. */
  projectSwitcher?: ReactNode
}) {
  const { isOpen, setOpen } = useOpenState()
  const { user } = useAuth()
  const { pathname } = useLocation()
  const { projectId } = useActiveProject()
  const favourites = useFavourites()
  const recents = useRecents()

  const single = projectSwitcher !== undefined
  const groups = groupEntries(entries)

  const renderGroup = (group: ReturnType<typeof groupEntries<NavLeaf>>[number], index: number) => {
    // The switcher above them is the heading of the project's entries.
    const plain = single && group.id !== 's-org'
    const open = collapsed || plain || isOpen(`group:${group.id}`)
    // A closed group still shows the page you are on, and the counts of what it hides.
    const hiddenCount = open
      ? 0
      : group.items.reduce((sum, i) => sum + (isLeafActive(i, pathname) ? 0 : (leafBadge(i, counts)?.count ?? 0)), 0)
    const hiddenBadge = navBadgeText(hiddenCount)
    return (
    <section
      key={group.id}
      aria-labelledby={collapsed || plain ? undefined : `nav-group-${group.id}`}
      aria-label={collapsed || plain ? group.label : undefined}
      data-testid={`nav-group-${group.id}`}
      className="flex flex-col gap-0.5"
    >
      {collapsed ? (
        index > 0 && !(single && group.id === 's-project') && <hr aria-hidden="true" className="mx-2 my-1.5 border-0 border-t border-[var(--sidebar-border)]" />
      ) : plain ? null : (
        <h2 className={index === 0 ? undefined : 'pt-2'}>
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setOpen(`group:${group.id}`, !open)}
            className={cn(
              ROW,
              FOCUS,
              'h-7 gap-1.5 text-left text-xs font-semibold uppercase tracking-[0.12em] text-[var(--sidebar-foreground-muted)] hover:bg-transparent',
            )}
          >
            <span id={`nav-group-${group.id}`} className="min-w-0 truncate">
              {group.label}
            </span>
            <span className="ml-auto flex items-center gap-1.5">
              {hiddenBadge && (
                <span className="rounded-full bg-[var(--sidebar-bg-raised)] px-1.5 font-medium leading-5 tracking-normal text-[var(--sidebar-foreground)]">
                  {hiddenBadge}
                </span>
              )}
              <Chevron open={open} />
            </span>
          </button>
        </h2>
      )}
      {group.items.map((item) => {
        const children = collapsed ? [] : leafChildren(user, item.id, projectId, single)
        return (
          <Collapsible key={item.id} open={open || isLeafActive(item, pathname)}>
            {children.length > 0 ? (
              <SidebarSubmenu
                item={item}
                items={children}
                counts={counts}
                open={isOpen(`submenu:${item.id}`, false)}
                onToggle={(v) => setOpen(`submenu:${item.id}`, v)}
                compact={single}
              />
            ) : (
              <SidebarLink item={item} collapsed={collapsed} counts={counts} compact={single && !collapsed} />
            )}
          </Collapsible>
        )
      })}
    </section>
    )
  }

  return (
    <nav aria-label="Workspace" className="flex min-h-0 flex-1 flex-col">
      {single && (
        <>
          <div className="shrink-0 px-3 pb-2">{groups.filter((g) => g.id === 's-main').map(renderGroup)}</div>
          {projectSwitcher}
        </>
      )}
      <div className="flex min-h-0 flex-1 flex-col gap-1 overflow-y-auto overflow-x-hidden px-3 pb-4 [scrollbar-width:thin] [scrollbar-color:var(--sidebar-border)_transparent]">
      <div aria-live="polite" aria-atomic="true" className="sr-only">
        {announcement}
      </div>
      {groups.map((g, i) => (single && g.id === 's-main' ? null : renderGroup(g, i)))}
      {(favourites.items.length > 0 || recents.items.length > 0) && (
        <hr aria-hidden="true" className="mx-2 my-2 border-0 border-t border-[var(--sidebar-border)]" />
      )}
      <PinnedSection
        id="favourites"
        label="Favourites"
        noun="favourites"
        icon={Star}
        items={favourites.items}
        collapsed={collapsed}
        open={isOpen('favourites')}
        onToggle={(v) => setOpen('favourites', v)}
        onRemove={favourites.remove}
      />
      <PinnedSection
        id="recent"
        label="Recent"
        noun="recent"
        icon={History}
        items={recents.items}
        collapsed={collapsed}
        open={isOpen('recent')}
        onToggle={(v) => setOpen('recent', v)}
        onRemove={recents.remove}
      />
      </div>
    </nav>
  )
}
