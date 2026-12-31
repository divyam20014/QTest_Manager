import { Navigate, useParams, useSearchParams } from 'react-router-dom'

import { useProjectAccess } from '@/lib/useProjectAccess'
import { useSingleSidebar } from '@/lib/workspaceConfig'
import { SectionTabs } from '@/routes/projects/SectionTabs'
import { TestSuitesCard } from '@/routes/projects/TestSuitesCard'

import { TestCasesListView } from './TestCasesListView'

/** A project's Test Cases tab: the shared test case list, scoped to the project in the URL. */
export function TestCasesList() {
  const { projectId = '' } = useParams<{ projectId: string }>()
  const [params] = useSearchParams()
  const { single, isLoading } = useSingleSidebar()
  const canManage = useProjectAccess(projectId).isManager

  if (params.get('section') === 'suites') {
    if (isLoading) return null
    // The other layouts keep the suites under Plan.
    if (!single) return <Navigate to={`/projects/${projectId}/test-plans?${params}`} replace />
    return (
      <div className="flex flex-col gap-4">
        <SectionTabs projectId={projectId} page="test-cases" />
        <TestSuitesCard projectId={projectId} canManage={canManage} page />
      </div>
    )
  }
  return (
    <div className="flex flex-col gap-3">
      {single && <SectionTabs projectId={projectId} page="test-cases" />}
      <TestCasesListView projectId={projectId} />
    </div>
  )
}
