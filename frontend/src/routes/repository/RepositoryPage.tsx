import { hasPermission, isManagerOrAbove } from '@/api/auth'
import { NoAccess } from '@/components/NoAccess'
import { UrlTabs } from '@/components/ui/tabs'
import { Link } from 'react-router-dom'

import { useAuth } from '@/lib/auth'
import { canAccessPath } from '@/lib/routeAccess'

import { AllocationsTab } from './AllocationsTab'
import { ApprovalsTab } from './ApprovalsTab'
import { GlobalLibraryTab } from './GlobalLibraryTab'
import { ImportExportTab } from './ImportExportTab'
import { MyRepositoryTab } from './MyRepositoryTab'
import { OverviewTab } from './OverviewTab'
import { SettingsTab } from './SettingsTab'
import { SuitesTab } from './SuitesTab'
import { TrashTab } from './TrashTab'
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
  // ADR-205: the cross-project case list is a separate page; say so, and link to it.
  const heading = (
    <div className="flex shrink-0 items-baseline gap-3 pb-1.5">
      <h1 className="qth-type-page-title qth-gradient-text">Test Library</h1>
      <span className="text-xs text-[var(--muted-foreground)] max-lg:hidden">
        Reusable, approved tests shared across projects
      </span>
      {canAccessPath(user, '/test-repository') && (
        <Link to="/test-repository" className="text-xs text-[var(--link)] underline hover:no-underline max-md:hidden">
          Test cases across projects
        </Link>
      )}
    </div>
  )
  // A tester sees only the test cases, domains and products allocated to them (the server enforces it).
  const ownOnly = canRepo && !hasPermission(user, 'repository.edit') && !isManagerOrAbove(user)
  if (ownOnly) {
    return (
      <div className="mx-auto flex w-full max-w-[100rem] flex-col gap-3 md:h-[calc(100svh-7.5rem)]">
        <UrlTabs
          fill
          items={[{ key: 'mine', label: 'My Library', content: <MyRepositoryTab /> }]}
          leading={heading}
        />
      </div>
    )
  }

  const items = [
    ...(canRepo ? [{ key: 'overview', label: 'Overview', content: <OverviewTab /> }] : []),
    ...(canRepo ? [{ key: 'mine', label: 'My Library', content: <MyRepositoryTab /> }] : []),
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
    ...(canRepo && hasPermission(user, 'repository.edit')
      ? [{ key: 'trash', label: 'Trash', content: <TrashTab /> }]
      : []),
    ...(canIo ? [{ key: 'io', label: 'Import / Export', content: <ImportExportTab /> }] : []),
    ...(canSettings ? [{ key: 'settings', label: 'Settings', content: <SettingsTab /> }] : []),
  ]
  // The page fits the window (top bar 3.5rem + page padding 3rem): the title shares the tab row, and only
  // the case list and the structure tree scroll, each inside its own pane.
  return (
    <div className="mx-auto flex w-full max-w-[100rem] flex-col gap-3 md:h-[calc(100svh-7.5rem)]">
      <UrlTabs
        fill
        items={items}
        leading={heading}
      />
    </div>
  )
}
