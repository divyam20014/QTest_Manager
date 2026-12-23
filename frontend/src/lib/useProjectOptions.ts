import { useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'

import { listProjects, type Project } from '@/api/projects'
import { useRecents } from '@/lib/useRecents'

export interface ProjectOption {
  project: Project
  recent: boolean
}

/** The projects a switcher offers: recently opened first, then A to Z; filtered by `query`. Loads when `enabled`. */
export function useProjectOptions(enabled: boolean, query: string) {
  const recents = useRecents()
  const projectsQuery = useQuery({
    queryKey: ['projects', 'switcher'],
    queryFn: () => listProjects({ page_size: 100, sort: 'name' }),
    enabled,
    staleTime: 30_000,
  })
  const options = useMemo<ProjectOption[]>(() => {
    const all = projectsQuery.data?.items ?? []
    const recentIds = recents.items.filter((r) => r.type === 'project').map((r) => r.id)
    const rank = (id: string) => {
      const i = recentIds.indexOf(id)
      return i === -1 ? Number.MAX_SAFE_INTEGER : i
    }
    const needle = query.trim().toLowerCase()
    return all
      .filter((p) => !needle || p.name.toLowerCase().includes(needle))
      .map((p, index) => ({ project: p, index, recent: rank(p.id) !== Number.MAX_SAFE_INTEGER }))
      .sort((a, b) => rank(a.project.id) - rank(b.project.id) || a.index - b.index)
      .map(({ project, recent }) => ({ project, recent }))
  }, [projectsQuery.data, recents.items, query])
  return { options, query: projectsQuery }
}
