import { useMutation, useQuery } from '@tanstack/react-query'
import { type CSSProperties, useEffect, useMemo, useRef, useState } from 'react'
import { Outlet, useLocation, useNavigate } from 'react-router-dom'

import { logout } from '@/api/auth'
import { getProject } from '@/api/projects'
import { getBranding, useLogoUrl } from '@/api/settings'
import { CommandPalette } from '@/components/CommandPalette'
import { ShortcutsDialog } from '@/components/ShortcutsDialog'
import { RouteBoundary } from '@/components/RouteBoundary'
import { MobileTabBar, MoreSheet } from '@/components/MobileNav'
import { NoAccess } from '@/components/NoAccess'
import { AccessRuleBanner } from '@/components/AccessRuleBanner'
import { PIN_ICON } from '@/components/pinIcons'
import { SidebarLink, SidebarNav } from '@/components/SidebarNav'
import { SidebarProjectSwitcher } from '@/components/SidebarProjectSwitcher'
import { TopBar } from '@/components/TopBar'
import { NAV_REGISTRY, PROFILE_ITEM, USER_GUIDE_ITEM, applyNavConfig, lifecycleEntries, resolveRegistry, sheetSections } from '@/lib/navRegistry'
import { resolveProjectTabs, singleTabs } from '@/lib/projectNav'
import { singleEntries } from '@/lib/singleSidebar'
import { effectiveNavConfig, useWorkspaceConfig } from '@/lib/workspaceConfig'
import { projectInLocation, retargetPath, scopeEntries, useActiveProject } from '@/lib/activeProject'
import { GO_WINDOW_MS, resolveShortcut } from '@/lib/shortcuts'
import { canAccessPath } from '@/lib/routeAccess'
import { BrandMark } from '@/components/BrandMark'
import { cn } from '@/lib/utils'
import { useAuth } from '@/lib/auth'
import { useIsTablet } from '@/lib/useMediaQuery'
import { useFavourites } from '@/lib/useFavourites'
import { useBadgeAnnouncement, useNavBadges } from '@/lib/useNavBadges'
import { usePinSync } from '@/lib/pinSync'
import { useRecents } from '@/lib/useRecents'

// The sidebar's destinations live in lib/navRegistry.ts (ADR-121). Which ones a role sees
// comes from lib/routeAccess.ts, shared with the route gate, so the menu and the URL can
// never disagree.

const COLLAPSE_STORAGE_KEY = 'qtesthub:sidebar-collapsed'

// SAAS-GAP-10/9: a per-viewer UI preference, not tenant data -- fine to
// keep in localStorage (per-device convenience, never a source of truth),
// wrapped defensively since private-browsing/blocked-storage contexts can
// throw on read or write.
export function useCollapsedPreference(): [boolean, (value: boolean) => void] {
  // ADR-203: null = the viewer never chose. Then the sidebar is an icon rail in the tablet
  // range (768-1023px, where a 240px sidebar leaves too little room for content) and
  // expanded everywhere else. An explicit choice always wins and is stored.
  const [stored, setStored] = useState<boolean | null>(() => {
    try {
      const v = localStorage.getItem(COLLAPSE_STORAGE_KEY)
      return v === null ? null : v === '1'
    } catch {
      return null
    }
  })
  const tablet = useIsTablet()

  function update(value: boolean) {
    setStored(value)
    try {
      localStorage.setItem(COLLAPSE_STORAGE_KEY, value ? '1' : '0')
    } catch {
      // Private browsing / blocked storage -- the toggle still works for
      // this page view, it just won't persist across reloads.
    }
  }

  return [stored ?? tablet, update]
}

export function AppShell() {
  const { user, refresh } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [collapsed, setCollapsed] = useCollapsedPreference()
  const [moreOpen, setMoreOpen] = useState(false)
  const [paletteOpen, setPaletteOpen] = useState(false)
  const [shortcutsOpen, setShortcutsOpen] = useState(false)
  const goArmedUntil = useRef(0)
  const shortcutProject = useRef<string | null>(null)

  // Phase 2: Ctrl+K / Cmd+K opens the command palette from anywhere in
  // the authenticated shell -- the single global hotkey listener lives
  // here since AppShell wraps every authenticated route via <Outlet />.
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setPaletteOpen((v) => !v)
      }
    }
    // ADR-186: "?" opens the shortcut help; "g" then a letter jumps to a main page.
    function handleShortcut(event: KeyboardEvent) {
      if (event.defaultPrevented || document.querySelector('[role="dialog"]')) return
      const armed = Date.now() < goArmedUntil.current
      const action = resolveShortcut(event, armed)
      if (!action) {
        if (armed) goArmedUntil.current = 0
        return
      }
      if (action.type === 'arm') goArmedUntil.current = Date.now() + GO_WINDOW_MS
      else {
        goArmedUntil.current = 0
        if (action.type === 'help') setShortcutsOpen(true)
        else {
          // The jump opens the same page the sidebar would: the chosen project's, when there is one.
          const [path, query = ''] = action.path.split('?')
          const project = shortcutProject.current
          navigate((project && retargetPath(path, query && `?${query}`, project)) || action.path)
        }
      }
    }
    document.addEventListener('keydown', handleKeyDown)
    document.addEventListener('keydown', handleShortcut)
    return () => {
      document.removeEventListener('keydown', handleKeyDown)
      document.removeEventListener('keydown', handleShortcut)
    }
  }, [navigate])
  // Tier 4 / ADR-054: tenant branding (PV-11.4). Any authenticated user
  // can read it (the shell needs it for everyone, not just admins).
  const brandingQuery = useQuery({ queryKey: ['branding'], queryFn: getBranding })
  const logoUrl = useLogoUrl()
  const branding = brandingQuery.data

  const logoutMutation = useMutation({
    mutationFn: logout,
    onSuccess: async () => {
      await refresh()
      navigate('/login', { replace: true })
    },
  })

  const { config: workspace } = useWorkspaceConfig()
  // 2.3: the project in use. The page decides: one that shows a project sets it, a list of every
  // project clears it, and any other page leaves the choice alone.
  const activeProject = useActiveProject()
  const { projectId: activeProjectId, choose: rememberProject, clear: forgetProject } = activeProject
  useEffect(() => {
    const shown = projectInLocation(location.pathname, location.search)
    if (shown) rememberProject(shown)
    else if (shown === null) forgetProject()
  }, [location.pathname, location.search, rememberProject, forgetProject])
  useEffect(() => {
    shortcutProject.current = activeProjectId
  }, [activeProjectId])
  // ADR-237: the single sidebar lists the chosen project's pages, as that project set them up.
  const single = workspace.sidebar_layout === 'single'
  const chosenProject = useQuery({
    queryKey: ['projects', activeProjectId],
    queryFn: () => getProject(activeProjectId!),
    enabled: single && !!activeProjectId,
    staleTime: 60_000,
    retry: false,
  })
  const entries = useMemo(
    () => {
      const base = resolveRegistry(user, applyNavConfig(NAV_REGISTRY, workspace.sidebar))
      if (single) {
        const id = activeProject.projectId
        return singleEntries({
          entries: base,
          registry: resolveRegistry(user),
          savedOrder: workspace.sidebar.order.length > 0,
          projectId: id,
          tabs: id ? singleTabs(resolveProjectTabs(id, effectiveNavConfig(chosenProject.data?.nav_config, workspace), user)) : [],
        })
      }
      const laidOut = workspace.sidebar_layout === 'lifecycle' ? lifecycleEntries(base, activeProject.projectId) : base
      return scopeEntries(laidOut, activeProject.projectId)
    },
    [user, workspace, single, activeProject.projectId, chosenProject.data?.nav_config],
  )
  const { counts, ready } = useNavBadges(activeProjectId)
  const announcement = useBadgeAnnouncement(counts, ready, activeProjectId)
  usePinSync()
  const favourites = useFavourites()
  const recents = useRecents()

  // The phone More sheet: the same registry, plus Favourites and Recent when there are any.
  const sections = useMemo(() => {
    const pinned = (label: string, items: typeof favourites.items) =>
      items.length > 0
        ? [{ label, items: items.map((i) => ({ to: i.url, label: i.title, icon: PIN_ICON[i.type] })) }]
        : []
    return [
      ...sheetSections(entries, counts),
      ...pinned('Favourites', favourites.items),
      ...pinned('Recent', recents.items),
    ]
  }, [entries, counts, favourites.items, recents.items])

  return (
    <div className="flex min-h-svh">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[var(--z-toast)] focus:rounded-[var(--radius-control)] focus:bg-[var(--background)] focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-[var(--foreground)] focus:shadow-lg focus:ring-2 focus:ring-[var(--ring)]"
      >
        Skip to main content
      </a>
      <aside
        aria-label="Sidebar"
        className={cn(
          'qth-shell-chrome',
          // Mobile redesign Phase 1: below md the sidebar is replaced by the
          // bottom tab bar + More sheet (components/MobileNav.tsx).
          'hidden w-60 flex-col border-r border-[var(--sidebar-border)] bg-[var(--sidebar-bg)] bg-[radial-gradient(120%_40%_at_0%_0%,var(--sidebar-active-bg),transparent_70%)] text-[var(--sidebar-foreground)] md:sticky md:top-0 md:flex md:h-svh md:self-start md:transition-[width] md:duration-300 md:ease-[var(--ease-out)] motion-reduce:md:transition-none',
          // The rail's project list opens over the page, so the sidebar rises above it only while it is open.
          'has-data-overlay-popup:z-[var(--z-dropdown)]',
          collapsed ? 'md:w-16' : 'md:w-60',
        )}
        style={branding?.primary_color ? ({ '--sidebar-accent': branding.primary_color } as CSSProperties) : undefined}
      >
        <div className={cn('flex h-16 shrink-0 items-center gap-2.5 px-4', collapsed && 'justify-center px-0')}>
          {branding?.has_logo ? (
            <img
              src={logoUrl}
              alt=""
              width={28}
              height={28}
              decoding="async"
              className="size-8 shrink-0 rounded-[var(--radius-control)] object-contain"
            />
          ) : (
            <BrandMark className="size-8 shrink-0 drop-shadow-[0_4px_10px_rgb(15_118_110/0.45)]" />
          )}
          {!collapsed && (
            <span className="truncate text-base font-bold tracking-tight text-[var(--foreground)]">
              {branding?.display_name || 'Q-Vera'}
            </span>
          )}
        </div>

        {!single && <SidebarProjectSwitcher collapsed={collapsed} />}

        <SidebarNav
          entries={entries}
          collapsed={collapsed}
          counts={counts}
          announcement={announcement}
          projectSwitcher={single ? <SidebarProjectSwitcher collapsed={collapsed} /> : undefined}
        />

        <div className="flex shrink-0 flex-col gap-0.5 border-t border-[var(--sidebar-border)] bg-[var(--sidebar-bg)]/60 px-3 py-3 backdrop-blur">
          {canAccessPath(user, USER_GUIDE_ITEM.to) && <SidebarLink item={USER_GUIDE_ITEM} collapsed={collapsed} />}
          <SidebarLink item={PROFILE_ITEM} collapsed={collapsed} />
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar
          collapsed={collapsed}
          onToggleSidebar={() => setCollapsed(!collapsed)}
          onOpenPalette={() => setPaletteOpen(true)}
          onLogout={() => logoutMutation.mutate()}
          onShortcuts={() => setShortcutsOpen(true)}
        />
        <main
          id="main-content"
          tabIndex={-1}
          className="qth-app-bg min-w-0 flex-1 bg-[var(--background)] p-4 max-md:pb-[calc(5rem+env(safe-area-inset-bottom))] md:px-8 md:pb-8 md:pt-5"
        >
          <RouteBoundary resetKey={location.pathname}>
            <AccessRuleBanner />
            {/* Restricted screens are blocked here, before the route element
                renders, so a user who may not open one never downloads it or
                fires its data requests. The API still enforces access. */}
            {user && !canAccessPath(user, location.pathname) ? (
              <NoAccess />
            ) : (
              <div key={location.pathname} className="qth-page-enter mx-auto w-full max-w-[1600px]">
                <Outlet />
              </div>
            )}
          </RouteBoundary>
        </main>
      </div>
      <MobileTabBar moreOpen={moreOpen} onMore={() => setMoreOpen(true)} />
      <MoreSheet
        open={moreOpen}
        onClose={() => setMoreOpen(false)}
        sections={sections}
        userName={user?.name}
        userRole={user?.role}
        onSearch={() => setPaletteOpen(true)}
        onLogout={() => {
          setMoreOpen(false)
          logoutMutation.mutate()
        }}
      />
      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} />
      <ShortcutsDialog open={shortcutsOpen} onClose={() => setShortcutsOpen(false)} />
    </div>
  )
}
