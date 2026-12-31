import { Navigate, useParams, useSearchParams } from 'react-router-dom'

import { useProjectAccess } from '@/lib/useProjectAccess'
import { useSingleSidebar } from '@/lib/workspaceConfig'
import { SectionTabs } from '@/routes/projects/SectionTabs'
import { TestPlansCard } from '@/routes/projects/TestPlansCard'

import { TestRunsListView } from './TestRunsListView'

/** A project's Test Runs tab: the shared run list, scoped to the project in the URL. */
export function TestRunsList() {
  const { projectId = '' } = useParams<{ projectId: string }>()
  const [params] = useSearchParams()
  const { single, isLoading } = useSingleSidebar()
  const canManage = useProjectAccess(projectId).isManager

  if (params.get('section') === 'plans') {
    if (isLoading) return null
    // The other layouts keep the test plans under Plan.
    if (!single) return <Navigate to={`/projects/${projectId}/test-plans?${params}`} replace />
    return (
      <div className="flex flex-col gap-4">
        <SectionTabs projectId={projectId} page="test-runs" />
        <TestPlansCard projectId={projectId} canManage={canManage} page />
      </div>
    )
  }
  return (
    <div className="flex flex-col gap-3">
      {single && <SectionTabs projectId={projectId} page="test-runs" />}
      <TestRunsListView projectId={projectId} />
    </div>
  )
}
