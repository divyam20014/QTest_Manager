import { TestCasesListView } from '@/routes/testcases/TestCasesListView'

/** The "Test Cases" sidebar page: every project's cases. The same list as a project's tab, unscoped (ADR-190). */
export function TestRepository() {
  return <TestCasesListView />
}
