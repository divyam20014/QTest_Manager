// The Test Library's ten tabs are three groups (3.8): what is in the library, how it is planned out to
// projects, and how it is governed. The address still carries the one `?tab=` of the tab itself, so every
// existing link (a notification's `?tab=approvals`, a bookmark) keeps opening the same page.
export type RepositoryGroupKey = 'library' | 'plan' | 'govern'

const GROUPS: { key: RepositoryGroupKey; label: string; tabs: string[] }[] = [
  { key: 'library', label: 'Library', tabs: ['overview', 'mine', 'suites', 'library', 'trash'] },
  { key: 'plan', label: 'Plan', tabs: ['allocations', 'workload'] },
  { key: 'govern', label: 'Govern', tabs: ['approvals', 'io', 'settings'] },
]

export interface RepositoryGroup {
  key: RepositoryGroupKey
  label: string
  /** The tab keys of this group that the person may open, in order. */
  tabs: string[]
}

/** The groups that have at least one tab among `available`. */
export function groupRepositoryTabs(available: string[]): RepositoryGroup[] {
  return GROUPS.map((g) => ({ ...g, tabs: g.tabs.filter((t) => available.includes(t)) })).filter((g) => g.tabs.length > 0)
}

export function groupOfTab(tab: string): RepositoryGroupKey | undefined {
  return GROUPS.find((g) => g.tabs.includes(tab))?.key
}
