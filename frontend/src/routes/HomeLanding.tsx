import type { ReactNode } from 'react'
import { Navigate } from 'react-router-dom'

import { isManagerOrAbove } from '@/api/auth'
import { useAuth } from '@/lib/auth'

const SEEN_KEY = 'qvera.landingDone'

/** True once, per browser session: the first arrival at `/` is the "landing". */
function firstArrival(): boolean {
  try {
    if (sessionStorage.getItem(SEEN_KEY)) return false
    sessionStorage.setItem(SEEN_KEY, '1')
  } catch {
    // Blocked storage: land on the Dashboard rather than redirect on every visit.
    return false
  }
  return true
}

/**
 * Role-based landing (2.5). A tester has no use for the portfolio Dashboard, so their
 * first arrival at `/` in a session goes to My Work. Later visits (the Dashboard link,
 * the logo) show the Dashboard, so it stays reachable. Managers and admins, including
 * custom roles with tenant-wide access, always get the Dashboard.
 */
export function HomeLanding({ home }: { home: ReactNode }) {
  const { user } = useAuth()
  if (user && !isManagerOrAbove(user) && firstArrival()) {
    return <Navigate to="/my-work" replace />
  }
  return <>{home}</>
}
