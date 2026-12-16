import { approveTestCase, deprecateTestCase, submitForReview, type TestCase, type TestCaseStatus } from '@/api/testCases'

/**
 * The one next step each review status has, so a case can move through its lifecycle without
 * opening it. A deprecated case has none.
 */
export const NEXT_ACTION: Partial<Record<TestCaseStatus, { label: string }>> = {
  draft: { label: 'Submit for review' },
  ready_for_review: { label: 'Approve' },
  approved: { label: 'Deprecate' },
}

export async function runNextAction(tc: { id: string; status: TestCaseStatus; row_version?: number }): Promise<void> {
  if (tc.status === 'draft') await submitForReview(tc.id)
  else if (tc.status === 'ready_for_review') await approveTestCase(tc.id, tc.row_version)
  else if (tc.status === 'approved') await deprecateTestCase(tc.id)
}

export type NextActionTarget = Pick<TestCase, 'id' | 'status' | 'row_version'>
