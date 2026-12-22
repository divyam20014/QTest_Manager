import { useQuery } from '@tanstack/react-query'

import { hasPermission, isManagerOrAbove } from '@/api/auth'
import { getProject } from '@/api/projects'
import { useAuth } from '@/lib/auth'

export interface ProjectAccess {
  /** Whether this person may do `permission` on the project. */
  can: (permission: string) => boolean
  /** Manager or Admin on the project (a project role counts, ADR-143). */
  isManager: boolean
}

/** Audit F1: what the person may do on ONE project. A project role replaces the organization
 * role there, so the organization-wide `/auth/me` permissions can show buttons the server
 * will refuse, or hide ones it would accept. The project endpoint reports the permissions in
 * force on it (`my_access`); until it has loaded, or when there is no project, this falls
 * back to the organization role. The server still decides every request. */
export function useProjectAccess(projectId: string | undefined): ProjectAccess {
  const { user } = useAuth()
  const project = useQuery({
    queryKey: ['projects', projectId],
    queryFn: () => getProject(projectId!),
    enabled: !!projectId,
  })
  const access = project.data?.my_access
  if (!access) {
    return { can: (permission) => hasPermission(user, permission), isManager: isManagerOrAbove(user) }
  }
  return {
    can: (permission) => access.permissions.includes(permission),
    isManager: access.tier === 'admin' || access.tier === 'manager',
  }
}
