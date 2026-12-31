import {
  BookOpen,
  Bot,
  Building2,
  ClipboardList,
  LayoutDashboard,
  ListChecks,
  LogOut,
  Menu,
  Search,
  User,
  X,
} from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { type ComponentType, useEffect, useMemo, useRef, useState } from 'react'
import { Link, NavLink, useLocation } from 'react-router-dom'

import { getMyWorkSummary } from '@/api/myWork'
import { myWorkPending, navBadgeText } from '@/lib/navBadges'
import { getUnreadCount } from '@/api/notifications'
import { AIAssistantPanel } from '@/components/AIAssistantPanel'
import { SidebarProjectSwitcher } from '@/components/SidebarProjectSwitcher'
import { ThemeToggle } from '@/components/ThemeToggle'
import { useOverlayBehavior } from '@/components/ui/useOverlayBehavior'
import { useAuth } from '@/lib/auth'
import { scopeEntries, useActiveProject } from '@/lib/activeProject'
import { hiddenNavIds, isLeafActive } from '@/lib/navRegistry'
import { canAccessPath } from '@/lib/routeAccess'
import { INITIAL_SCROLL_STATE, nextScrollState } from '@/lib/scrollDirection'
import { useWorkspaceConfig } from '@/lib/workspaceConfig'
import { cn } from '@/lib/utils'

// Mobile redesign Phase 1: below `md` the desktop sidebar is replaced by a
// fixed bottom tab bar (the four most-used destinations, in thumb reach) plus
// a "More" bottom sheet for everything else. Desktop is untouched -- both
// components render `md:hidden`.

export interface MobileNavItem {
  to: string
  label: string
  icon: ComponentType<{ className?: string }>
  id?: string
  /** One item covering several routes: active on all of them. */
  paths?: string[]
  /** Badge count (from real data) and what it counts ("open", "pending"). */
  count?: number
  countNoun?: string
}

export interface MobileNavSection {
  label: string
  items: MobileNavItem[]
}

interface TabItem extends MobileNavItem {
  end?: boolean
  /** The sidebar entry the tab belongs to; the workspace defaults (ADR-125) may hide it. */
  navId?: string
}

// ADR-133, changed in 2.2: Test Runs is a tab (testers live there); Defects and the rest, with their
// own counts, are in the "More" sheet.
const MOBILE_TABS: TabItem[] = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/my-work', label: 'My Work', icon: ListChecks, navId: 'my-work' },
  { to: '/projects', label: 'Projects', icon: Building2, navId: 'projects' },
  { to: '/test-runs', label: 'Test Runs', icon: ClipboardList, navId: 'test-runs' },
]

const PRIMARY_PATHS = new Set(MOBILE_TABS.map((t) => t.to))
const PRIMARY_IDS = new Set(MOBILE_TABS.map((t) => t.navId))

const SAFE_BOTTOM = { paddingBottom: 'env(safe-area-inset-bottom)' }

// Pinned action bars (the Execution Console's verdict bar sits just above this
// bar) must never lose their anchor, so the bar never hides there.
const NEVER_HIDE_PATH = /^\/test-run-cases\//

function prefersReducedMotion(): boolean {
  return typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/** True while the bar should slide away: scrolled down >48px, and not exempt. */
function useScrollHidden(exempt: boolean): boolean {
  const [hidden, setHidden] = useState(false)
  useEffect(() => {
    if (exempt) return
    let state = { ...INITIAL_SCROLL_STATE, lastY: window.scrollY }
    function onScroll() {
      if (prefersReducedMotion() || document.querySelector('[role="dialog"][aria-modal="true"]')) {
        state = { ...INITIAL_SCROLL_STATE, lastY: window.scrollY }
        setHidden(false)
        return
      }
      state = nextScrollState(state, window.scrollY)
      setHidden(state.hidden)
    }
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [exempt])
  return hidden
}

function TabBadge({ count }: { count: number }) {
  if (count <= 0) return null
  return (
    <span
      aria-hidden="true"
      data-testid="tab-badge"
      className="absolute -right-2.5 -top-1.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-[var(--destructive)] px-1 text-xs font-semibold leading-none text-[var(--destructive-foreground)]"
    >
      {count > 99 ? '99+' : count}
    </span>
  )
}

export function MobileTabBar({ moreOpen, onMore }: { moreOpen: boolean; onMore: () => void }) {
  const { user } = useAuth()
  const { config: workspace } = useWorkspaceConfig()
  // A tab whose sidebar entry the workspace hides is not offered here either; the bar re-flows.
  // Test Runs opens the chosen project's runs, as the sidebar does.
  const { projectId } = useActiveProject()
  const tabs = useMemo(() => {
    const hiddenIds = hiddenNavIds(workspace.sidebar.hidden)
    const shown = MOBILE_TABS.filter((t) => !t.navId || !hiddenIds.has(t.navId))
    return scopeEntries(shown.map((t) => ({ ...t, id: t.navId ?? 'home' })), projectId)
  }, [workspace.sidebar.hidden, projectId])
  const columns = tabs.length + 1
  const location = useLocation()
  const [focusWithin, setFocusWithin] = useState(false)
  // Same cache key as the desktop bell, so the unread count is shared.
  const unread = useQuery({
    queryKey: ['notifications', 'unread-count'],
    queryFn: getUnreadCount,
    enabled: !!user,
    staleTime: 30_000,
  })
  const unreadCount = unread.data?.count ?? 0
  // Same cache key as the sidebar badge, so the two can never disagree.
  const myWork = useQuery({
    queryKey: ['my-work', 'summary', user?.user_id],
    queryFn: getMyWorkSummary,
    enabled: !!user,
    staleTime: 30_000,
  })
  const pending = myWorkPending(myWork.data)

  const exempt = moreOpen || focusWithin || NEVER_HIDE_PATH.test(location.pathname)
  const scrollHidden = useScrollHidden(exempt)
  const hidden = scrollHidden && !exempt

  const activeIndex = moreOpen
    ? tabs.length
    : tabs.findIndex((t) => isLeafActive(t, location.pathname))

  const itemClass = (active: boolean) =>
    cn(
      'relative z-10 flex min-h-14 flex-1 flex-col items-center justify-center gap-0.5 rounded-[var(--radius-panel)] px-1 text-xs font-medium leading-tight transition-colors motion-reduce:transition-none',
      'outline-offset-[-2px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--ring)]',
      active ? 'text-[var(--foreground)]' : 'text-[var(--muted-foreground)] active:bg-[var(--muted)]',
    )

  return (
    <nav
      aria-label="Primary"
      data-hidden={hidden ? 'true' : 'false'}
      onFocusCapture={(e) => setFocusWithin(e.target.matches(':focus-visible'))}
      onBlurCapture={() => setFocusWithin(false)}
      className={cn(
        'qth-shell-chrome shadow-md fixed inset-x-0 bottom-0 z-40 border-t border-[var(--border)] bg-[var(--surface-raised)] transition-transform duration-200 ease-out motion-reduce:transition-none md:hidden',
        hidden && 'translate-y-full',
      )}
      style={{
        ...SAFE_BOTTOM,
        paddingLeft: 'env(safe-area-inset-left)',
        paddingRight: 'env(safe-area-inset-right)',
      }}
    >
      <div className="relative flex items-stretch gap-1 px-2 py-1.5">
        {/* Sliding indicator: equal columns (five by default), so a pure transform moves it. */}
        <span
          aria-hidden="true"
          data-testid="tab-indicator"
          data-index={activeIndex}
          className=" pointer-events-none absolute inset-y-1.5 left-2 rounded-[var(--radius-panel)] bg-[var(--surface)] transition-[transform,opacity] duration-200 ease-out motion-reduce:transition-none"
          style={{
            width: `calc((100% - 1rem - ${(columns - 1) * 0.25}rem) / ${columns})`,
            transform: `translateX(calc(${Math.max(activeIndex, 0)} * (100% + 0.25rem)))`,
            opacity: activeIndex < 0 ? 0 : 1,
          }}
        />
        {tabs.map((tab, index) => {
          const active = index === activeIndex
          const badge = tab.to === '/my-work' ? pending : 0
          return (
            <Link
              key={tab.id}
              to={tab.to}
              aria-current={isLeafActive(tab, location.pathname) ? 'page' : undefined}
              className={itemClass(active)}
            >
              <span className="relative">
                <tab.icon className="size-5 shrink-0" aria-hidden="true" />
                <TabBadge count={badge} />
              </span>
              <span className="max-w-full truncate">{tab.label}</span>
              {badge > 0 && (
                <span className="sr-only">, {badge} pending</span>
              )}
            </Link>
          )
        })}
        <button
          type="button"
          onClick={onMore}
          aria-haspopup="dialog"
          aria-expanded={moreOpen}
          className={itemClass(moreOpen)}
        >
          <span className="relative">
            <Menu className="size-5 shrink-0" aria-hidden="true" />
            <TabBadge count={unreadCount} />
          </span>
          <span>More</span>
          {unreadCount > 0 && <span className="sr-only">, {unreadCount} unread</span>}
        </button>
      </div>
    </nav>
  )
}

export function MoreSheet({
  open,
  onClose,
  sections,
  userName,
  userRole,
  onSearch,
  onLogout,
}: {
  open: boolean
  onClose: () => void
  sections: MobileNavSection[]
  userName?: string
  userRole?: string
  onSearch: () => void
  onLogout: () => void
}) {
  const panelRef = useRef<HTMLDivElement>(null)
  const closeButtonRef = useRef<HTMLButtonElement>(null)
  const [aiOpen, setAiOpen] = useState(false)
  const location = useLocation()
  const { user } = useAuth()

  useOverlayBehavior(open && !aiOpen, onClose, panelRef, closeButtonRef)

  // Any navigation (including browser back) dismisses the sheet.
  const lastPath = useRef(location.pathname)
  useEffect(() => {
    if (lastPath.current !== location.pathname) {
      lastPath.current = location.pathname
      if (open) onClose()
    }
  }, [location.pathname, open, onClose])

  // Lock background scroll while the sheet is open.
  useEffect(() => {
    if (!open) return
    const previous = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = previous
    }
  }, [open])

  const rowClass = ({ isActive }: { isActive: boolean }) =>
    cn(
      'flex min-h-11 items-center gap-3 rounded-[var(--radius-card)] px-3 text-sm text-[var(--foreground)] hover:bg-[var(--muted)]',
      'outline-offset-[-2px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--ring)]',
      isActive && ' bg-[var(--surface)] font-medium',
    )

  const plainRow =
    'flex min-h-11 w-full items-center gap-3 rounded-[var(--radius-card)] px-3 text-left text-sm text-[var(--foreground)] hover:bg-[var(--muted)] outline-offset-[-2px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--ring)]'

  const visible = sections
    .map((s) => ({ ...s, items: s.items.filter((i) => !PRIMARY_PATHS.has(i.to) && !(i.id && PRIMARY_IDS.has(i.id))) }))
    .filter((s) => s.items.length > 0)

  return (
    <>
      {open && (
        <div
          className="qth-shell-chrome qth-animate-in fixed inset-0 z-50 flex items-end bg-[var(--overlay-backdrop)] backdrop-blur-sm md:hidden"
          style={{ animation: 'qth-fade-in 0.15s ease-out' }}
          onClick={onClose}
          role="presentation"
        >
          <div
            ref={panelRef}
            role="dialog"
            aria-modal="true"
            aria-label="More"
            onClick={(e) => e.stopPropagation()}
            className=" shadow-lg flex max-h-[85svh] w-full flex-col rounded-t-2xl border border-b-0 border-[var(--border)] bg-[var(--surface-raised)] qth-animate-in"
            style={{ animation: 'qth-sheet-in 0.2s ease-out' }}
          >
            <div className="flex shrink-0 items-center justify-between gap-3 border-b border-[var(--border)] px-4 py-3">
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold">{userName ?? 'Account'}</p>
                {userRole && <p className="truncate text-xs capitalize text-[var(--muted-foreground)]">{userRole}</p>}
              </div>
              <button
                ref={closeButtonRef}
                type="button"
                onClick={onClose}
                aria-label="Close menu"
                className="flex size-11 shrink-0 items-center justify-center rounded-[var(--radius-card)] text-[var(--muted-foreground)] hover:bg-[var(--muted)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--ring)]"
              >
                <X className="size-5" />
              </button>
            </div>

            <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto overscroll-contain px-3 py-3">
              <SidebarProjectSwitcher sheet onPicked={onClose} />

              <button
                type="button"
                className={plainRow}
                onClick={() => {
                  onClose()
                  onSearch()
                }}
              >
                <Search className="size-4 shrink-0" />
                Search…
              </button>

              {visible.map((section) => (
                <div key={section.label} className="flex flex-col gap-0.5">
                  <p className="px-3 pb-1 text-xs font-semibold uppercase tracking-wider text-[var(--muted-foreground)]">
                    {section.label}
                  </p>
                  {section.items.map((item) => (
                    <NavLink
                      key={item.to}
                      to={item.to}
                      end
                      className={(state) =>
                        rowClass({ isActive: state.isActive || (item.paths ?? []).some((p) => location.pathname === p || location.pathname.startsWith(p + '/')) })
                      }
                    >
                      <item.icon className="size-4 shrink-0" />
                      <span className="truncate">{item.label}</span>
                      {(item.count ?? 0) > 0 && (
                        <>
                          <span
                            aria-hidden="true"
                            className="ml-auto rounded-full bg-[var(--muted)] px-2 text-xs font-medium tabular-nums text-[var(--muted-foreground)]"
                          >
                            {navBadgeText(item.count ?? 0)}
                          </span>
                          <span className="sr-only">
                            , {item.count} {item.countNoun ?? 'open'}
                          </span>
                        </>
                      )}
                    </NavLink>
                  ))}
                </div>
              ))}

              <div className="flex flex-col gap-0.5 border-t border-[var(--border)] pt-3">
                {canAccessPath(user, '/user-guide') && (
                  <NavLink to="/user-guide" className={rowClass}>
                    <BookOpen className="size-4 shrink-0" />
                    User Guide
                  </NavLink>
                )}
                <NavLink to="/account" className={rowClass}>
                  <User className="size-4 shrink-0" />
                  Profile
                </NavLink>
                <button type="button" className={plainRow} onClick={() => setAiOpen(true)}>
                  <Bot className="size-4 shrink-0" />
                  Ask AI
                </button>
                <ThemeToggle />
              </div>
            </div>

            {/* Phase 2: Sign out is pinned below the scrolling list so it is
                always reachable, however long the admin menu is. */}
            <div
              className="shrink-0 border-t border-[var(--border)] px-3 pt-2"
              style={{ paddingBottom: 'max(0.5rem, env(safe-area-inset-bottom))' }}
            >
              <button type="button" className={cn(plainRow, 'text-[var(--status-serious)]')} onClick={onLogout}>
                <LogOut className="size-4 shrink-0" />
                Sign out
              </button>
            </div>
          </div>
        </div>
      )}
      <AIAssistantPanel
        hideTrigger
        open={aiOpen}
        onOpenChange={(value) => {
          setAiOpen(value)
          if (value === false) onClose()
        }}
      />
    </>
  )
}
