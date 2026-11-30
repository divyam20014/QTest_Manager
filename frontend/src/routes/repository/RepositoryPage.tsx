import { hasPermission } from '@/api/auth'
import { NoAccess } from '@/components/NoAccess'
import { PageHeader } from '@/components/ui/PageHeader'
import { Tabs } from '@/components/ui/tabs'
import { useAuth } from '@/lib/auth'

import { AllocationsTab } from './AllocationsTab'
import { ApprovalsTab } from './ApprovalsTab'
import { GlobalLibraryTab } from './GlobalLibraryTab'
import { ImportExportTab } from './ImportExportTab'
import { MyRepositoryTab } from './MyRepositoryTab'
import { OverviewTab } from './OverviewTab'
import { SettingsTab } from './SettingsTab'
import { SuitesTab } from './SuitesTab'
import { WorkloadTab } from './WorkloadTab'

/** ADR-164: the organization's test case repository and the platform's global library. */
export function RepositoryPage() {
  const { user } = useAuth()
  const canRepo = hasPermission(user, 'repository.view')
  const canGlobal = hasPermission(user, 'repository.global.view')
  const canSettings = hasPermission(user, 'repository.settings.manage')
  const canAllocate = hasPermission(user, 'allocation.view')
  const canIo = hasPermission(user, 'repository.import') || hasPermission(user, 'repository.export')
  if (!canRepo && !canGlobal) return <NoAccess />

  const items = [
    ...(canRepo ? [{ key: 'overview', label: 'Overview', content: <OverviewTab /> }] : []),
    ...(canRepo ? [{ key: 'mine', label: 'My Repository', content: <MyRepositoryTab /> }] : []),
    ...(canRepo ? [{ key: 'suites', label: 'Test Suites', content: <SuitesTab /> }] : []),
    ...(canRepo ? [{ key: 'approvals', label: 'Approvals', content: <ApprovalsTab /> }] : []),
    ...(canAllocate
      ? [
          { key: 'allocations', label: 'Allocation', content: <AllocationsTab /> },
          { key: 'workload', label: 'Workload', content: <WorkloadTab /> },
        ]
      : []),
    ...(canGlobal
      ? [
          {
            key: 'library',
            label: 'Global Library',
            content: <GlobalLibraryTab />,
          },
        ]
      : []),
    ...(canIo ? [{ key: 'io', label: 'Import / Export', content: <ImportExportTab /> }] : []),
    ...(canSettings ? [{ key: 'settings', label: 'Settings', content: <SettingsTab /> }] : []),
  ]
  return (
    <main id="main-content" className="mx-auto flex max-w-7xl flex-col gap-6 p-4 md:p-6">
      <PageHeader
        title="Test Case Repository"
        description="Reusable test cases kept at organization level, plus the platform's shared library."
      />
      <Tabs items={items} />
    </main>
  )
}
