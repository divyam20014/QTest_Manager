import { useQuery } from '@tanstack/react-query'

import { listClaimable } from '@/api/repositoryAllocation'
import { useAuth } from '@/lib/auth'

/** ADR-176: unassigned test cases of allocations that allow claiming, in the caller's projects. */
export function useClaimableQuery() {
  const { user } = useAuth()
  return useQuery({
    queryKey: ['my-claimable', user?.user_id],
    queryFn: listClaimable,
    retry: false,
  })
}
