import { LoadingBlock } from '@/components/ui/skeleton'
import { Navigate, Outlet } from 'react-router-dom'

import { ForcePasswordChange } from '@/routes/ForcePasswordChange'
import { useAuth } from '@/lib/auth'

export function ProtectedRoute() {
  const { isAuthenticated, isLoading, user } = useAuth()

  if (isLoading) {
    return (
      <div className="mx-auto flex min-h-svh w-full max-w-md flex-col justify-center p-6">
        <LoadingBlock label="Loading…" rows={4} />
      </div>
    )
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" replace />
  }

  // ADR-216: after an admin reset the server refuses everything but this, so show only it.
  if (user?.must_change_password) return <ForcePasswordChange />

  return <Outlet />
}
