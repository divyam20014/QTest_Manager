import { useSearchParams } from 'react-router-dom'

import { ExecutionQueue } from './ExecutionQueue'
import { TestRunsListView } from './TestRunsListView'

/**
 * The "Test Runs" sidebar page: every project's runs, or (`?tab=executions`) the queue of run
 * cases waiting to be executed. Both are views of one page.
 */
export function TestRunsOverview() {
  const [params] = useSearchParams()
  return params.get('tab') === 'executions' ? <ExecutionQueue /> : <TestRunsListView />
}
