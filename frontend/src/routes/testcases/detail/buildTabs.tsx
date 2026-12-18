import {} from '@/routes/defects/DefectActionDialogs'
import { type TestCase, type TestCaseVersion } from '@/api/testCases'
import type { HistoryEntry } from '@/api/history'
import { type TabItem } from '@/components/ui/tabs'
import { AttachmentsCard } from '@/components/AttachmentsCard'
import { CommentsCard } from '@/components/CommentsCard'
import { CustomFieldsCard } from '@/components/CustomFieldsCard'
import { TestDataSetsCard } from '@/components/TestDataSetsCard'
import { LinkedRequirementsCard } from '../LinkedRequirementsCard'
import { DefectsTab } from '@/routes/testcases/detail/DefectsTab'
import { DetailsCard, StepsCard } from '@/routes/testcases/detail/DetailsCard'
import { ExecutionsTab, HistoryTab } from '@/routes/testcases/detail/ExecutionsTab'
import { VersionHistoryCard } from '@/routes/testcases/detail/VersionHistoryCard'

export interface TabArgs {
  testCase: TestCase
  versions: TestCaseVersion[]
  usersById: Map<string, string>
  history: HistoryEntry[] | undefined
  executions: { items: import('@/api/testCases').TestCaseExecution[]; total: number } | undefined
  executionsLoading: boolean
  canManageRequirements: boolean
}

export function buildTabs({
  testCase,
  versions,
  usersById,
  history,
  executions,
  executionsLoading,
  canManageRequirements,
}: TabArgs): TabItem[] {
  return [
    {
      key: 'details',
      label: 'Details',
      content: (
        <div className="flex flex-col gap-6">
          <DetailsCard testCase={testCase} usersById={usersById} />
          <LinkedRequirementsCard
            testCaseId={testCase.id}
            projectId={testCase.project_id}
            canManage={canManageRequirements}
          />
          <TestDataSetsCard testCaseId={testCase.id} />
          <CustomFieldsCard ownerType="test_case" ownerId={testCase.id} />
        </div>
      ),
    },
    { key: 'steps', label: 'Steps', count: testCase.steps.length, content: <StepsCard testCase={testCase} /> },
    {
      key: 'executions',
      label: 'Executions',
      count: executions?.total,
      content: (
        <ExecutionsTab
          loading={executionsLoading}
          data={executions}
          testCaseId={testCase.id}
          projectId={testCase.project_id}
        />
      ),
    },
    {
      key: 'defects',
      label: 'Defects',
      count: testCase.linked_defect_count,
      content: <DefectsTab testCase={testCase} />,
    },
    {
      key: 'versions',
      label: 'Versions',
      count: versions.length,
      content: <VersionHistoryCard testCaseId={testCase.id} versions={versions} usersById={usersById} />,
    },
    {
      key: 'discussion',
      label: 'Comments & Attachments',
      count: testCase.comment_count + testCase.attachment_count,
      content: (
        <div className="flex flex-col gap-6">
          <CommentsCard ownerType="test_case" ownerId={testCase.id} />
          <AttachmentsCard ownerType="test_case" ownerId={testCase.id} />
        </div>
      ),
    },
    { key: 'history', label: 'History', content: <HistoryTab entries={history} /> },
  ]
}
