import { useQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { useLocation } from 'react-router-dom'

import { getWorkspaceConfig } from '@/api/workspace'
import { useAuth } from '@/lib/auth'
import { getPageTitle } from '@/lib/pageTitle'
import { WORKSPACE_QUERY_KEY } from '@/lib/workspaceConfig'
import { isMarketingPath } from '@/routes/marketingPaths'

const SUFFIX = ' · Q-Vera'

/** Drives the browser tab title from the current route, centrally -- one
 * call (in App.tsx) instead of a hook duplicated across ~25 route
 * components. See `pageTitle.ts` for the route -> title mapping, which
 * Breadcrumbs.tsx's own labels intentionally mirror. Public marketing pages
 * (including `/` for signed-out visitors) set their own title and meta
 * description, so this hook leaves them alone. */
export function usePageTitleFromRoute() {
  const location = useLocation()
  const { isAuthenticated, isLoading } = useAuth()
  const isMarketing =
    isMarketingPath(location.pathname) || (location.pathname === '/' && !isLoading && !isAuthenticated)
  // Only reads what the signed-in shell has loaded: this also runs on public pages, which must not ask for it.
  const { data: workspace } = useQuery({ queryKey: WORKSPACE_QUERY_KEY, queryFn: getWorkspaceConfig, enabled: false })
  const single = workspace?.sidebar_layout === 'single'
  useEffect(() => {
    if (isMarketing) return
    document.title = getPageTitle(location.pathname, single) + SUFFIX
  }, [location.pathname, isMarketing, single])
}
