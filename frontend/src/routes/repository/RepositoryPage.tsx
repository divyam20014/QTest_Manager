import type { ReactNode } from 'react'

import { hasPermission, isManagerOrAbove } from '@/api/auth'
import { NoAccess } from '@/components/NoAccess'
import { Tabs, UrlTabs, type TabItem } from '@/components/ui/tabs'
import { Link, useSearchParams } from 'react-router-dom'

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
import { groupOfTab, groupRepositoryTabs } from './repositoryTabs'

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
      <GroupedTabs items={items} leading={heading} />
    </div>
  )
}

/**
 * 3.8: the ten tabs are three groups (Library, Plan, Govern). The group strip carries the page title; the
 * second row holds the tabs of the open group. The address keeps the one `?tab=` of the tab itself, so
 * every earlier link still lands on the same tab (and so on its group).
 */
function GroupedTabs({ items, leading }: { items: TabItem[]; leading: ReactNode }) {
  const [params, setParams] = useSearchParams()
  const groups = groupRepositoryTabs(items.map((i) => i.key))
  // A person who can open only one group needs no group strip.
  if (groups.length < 2) return <UrlTabs fill items={items} leading={leading} />

  const asked = params.get('tab')
  const byKey = new Map(items.map((i) => [i.key, i]))
  const askedGroup = asked ? groupOfTab(asked) : undefined
  const group = groups.find((g) => g.key === askedGroup && g.tabs.includes(asked as string)) ?? groups[0]
  const tab = asked && group.tabs.includes(asked) ? asked : group.tabs[0]
  const choose = (key: string) => {
    const next = new URLSearchParams(params)
    // Only the very first tab of the page is the bare address.
    if (key === groups[0].tabs[0]) next.delete('tab')
    else next.set('tab', key)
    setParams(next)
  }
  return (
    <Tabs
      fill
      leading={leading}
      value={group.key}
      onValueChange={(key) => choose(groups.find((g) => g.key === key)!.tabs[0])}
      items={groups.map((g) => ({
        key: g.key,
        label: g.label,
        content: (
          <Tabs
            fill
            value={tab}
            onValueChange={choose}
            items={g.tabs.map((k) => byKey.get(k)!)}
          />
        ),
      }))}
    />
  )
}
