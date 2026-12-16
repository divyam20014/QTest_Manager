import { useParams } from 'react-router-dom'

import { TestCasesListView } from './TestCasesListView'

/** A project's Test Cases tab: the shared test case list, scoped to the project in the URL. */
export function TestCasesList() {
  const { projectId } = useParams<{ projectId: string }>()
  return <TestCasesListView projectId={projectId} />
}
