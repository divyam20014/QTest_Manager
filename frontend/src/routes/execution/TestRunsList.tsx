import { useParams } from 'react-router-dom'

import { TestRunsListView } from './TestRunsListView'

/** A project's Test Runs tab: the shared run list, scoped to the project in the URL. */
export function TestRunsList() {
  const { projectId } = useParams<{ projectId: string }>()
  return <TestRunsListView projectId={projectId} />
}
