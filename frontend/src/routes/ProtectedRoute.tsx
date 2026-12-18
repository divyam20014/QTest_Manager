import { LoadingBlock } from '@/components/ui/skeleton'
import { Navigate, Outlet } from 'react-router-dom'

import { useAuth } from '@/lib/auth'

export function ProtectedRoute() {
  const { isAuthenticated, isLoading } = useAuth()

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

  return <Outlet />
}
