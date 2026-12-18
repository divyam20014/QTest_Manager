import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'

import { ApiError } from '@/api/client'
import { getPlatformSession, PLATFORM_SESSION_EXPIRED_EVENT, PLATFORM_SESSION_KEY, platformLogout, SESSION_IDLE_CODE, type PlatformSessionInfo } from '@/api/platformAdmin'
import { ErrorState } from '@/components/ui/empty-state'
import { PlatformSignIn } from './platformAdmin/PlatformSignIn'
import { AdminConsole } from '@/routes/platformAdmin/AdminConsole'

// Platform Administration manages tenant lifecycle (create/approve/suspend/
// deactivate) and platform admin accounts, deliberately separate from the
// tenant app's own auth/RBAC (ADR-008): a different identity
// (platform_admins) with its own session cookie. ADR-074: sign-in is password
// + TOTP MFA (or a recovery code). This screen is not linked from the main app
// shell/nav -- reachable only via its own URL, matching that separation.
export function PlatformAdmin() {
  const queryClient = useQueryClient()
  // Forget everything the signed-in console fetched, but keep the session query
  // itself: clearing it would detach the observer that drives this screen, so
  // setting it to null afterwards would never re-render the page.
  const dropConsoleData = () =>
    queryClient.removeQueries({
      predicate: (q) => q.queryKey[0] !== PLATFORM_SESSION_KEY[0],
    })

  // The session lives in an HttpOnly cookie the page cannot read; this asks
  // the server who (if anyone) is signed in. 401 -> null -> show sign-in.
  const sessionQuery = useQuery({
    queryKey: PLATFORM_SESSION_KEY,
    queryFn: () =>
      getPlatformSession().catch((err: unknown) => {
        if (
          err instanceof ApiError &&
          (err.code === 'unauthorized' || err.code === SESSION_IDLE_CODE)
        )
          return null
        throw err
      }),
    retry: false,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  })

  // ADR-083: why the console fell back to sign-in (idle timeout), shown above the
  // form. Cleared as soon as somebody signs in again.
  const [expiredNotice, setExpiredNotice] = useState<string | null>(null)

  useEffect(() => {
    const onExpired = (event: Event) => {
      const message = (event as CustomEvent<{ message?: string | null }>).detail?.message
      if (message) setExpiredNotice(message)
      queryClient.removeQueries({
        predicate: (q) => q.queryKey[0] !== PLATFORM_SESSION_KEY[0],
      })
      queryClient.setQueryData(PLATFORM_SESSION_KEY, null)
    }
    window.addEventListener(PLATFORM_SESSION_EXPIRED_EVENT, onExpired)
    return () => window.removeEventListener(PLATFORM_SESSION_EXPIRED_EVENT, onExpired)
  }, [queryClient])

  const setSession = (next: PlatformSessionInfo | null) => {
    if (next) setExpiredNotice(null)
    queryClient.setQueryData(PLATFORM_SESSION_KEY, next)
  }

  if (sessionQuery.isLoading) {
    return (
      <div className="flex min-h-svh items-center justify-center p-4">
        <p role="status" className="text-sm text-[var(--muted-foreground)]">
          Checking your session…
        </p>
      </div>
    )
  }

  if (sessionQuery.isError) {
    return (
      <div className="flex min-h-svh items-center justify-center p-4">
        <ErrorState
          message="Could not reach the server."
          error={sessionQuery.error}
          onRetry={() => sessionQuery.refetch()}
        />
      </div>
    )
  }

  const session = sessionQuery.data ?? null
  if (session?.stage === 'mfa_verified') {
    return (
      <AdminConsole
        email={session.email}
        onSignOut={() => {
          void platformLogout().finally(() => {
            dropConsoleData()
            setSession(null)
          })
        }}
      />
    )
  }
  return <PlatformSignIn session={session} onSession={setSession} initialNotice={expiredNotice} />
}
