import { Library } from 'lucide-react'

import { Badge } from '@/components/ui/badge'

export interface RepositoryOrigin {
  source_repo_case_id?: string | null
  source_repo_display_id?: string | null
  source_repo_version?: number | null
  repo_current_version?: number | null
}

/** Audit F7: a project copy of a Test Library case says where it came from, and when the
 * library has moved on. Text and icon, never colour alone. */
export function RepositoryOriginBadge({ origin }: { origin: RepositoryOrigin }) {
  if (!origin.source_repo_case_id) return null
  const { source_repo_display_id: id, source_repo_version: copied, repo_current_version: current } = origin
  const behind = copied != null && current != null && current > copied
  return (
    <>
      <Badge
        tone="neutral"
        className="gap-1"
        title="This test case is the project's copy of a Test Library case"
      >
        <Library aria-hidden="true" className="h-3 w-3" />
        From Test Library
        {id ? ` · ${id}` : ''}
        {copied != null ? ` v${copied}` : ''}
      </Badge>
      {behind && <Badge tone="warning">{`v${current} available`}</Badge>}
    </>
  )
}
