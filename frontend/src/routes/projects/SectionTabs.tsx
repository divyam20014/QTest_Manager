import { LinkTabs } from '@/components/ui/tabs'

const SECTIONS = {
  'test-cases': { label: 'Test case sections', list: 'Test cases', other: 'suites', otherLabel: 'Suites' },
  'test-runs': { label: 'Test run sections', list: 'Test runs', other: 'plans', otherLabel: 'Test plans' },
} as const

/** Single-sidebar layout: the suites are a part of Test Cases and the test plans a part of Test Runs. */
export function SectionTabs({ projectId, page }: { projectId: string; page: keyof typeof SECTIONS }) {
  const { label, list, other, otherLabel } = SECTIONS[page]
  const base = `/projects/${projectId}/${page}`
  const open = (search: string) => new URLSearchParams(search).get('section') === other
  return (
    <LinkTabs
      label={label}
      items={[
        { label: list, to: base, isActive: (l) => l.pathname === base && !open(l.search) },
        { label: otherLabel, to: `${base}?section=${other}`, isActive: (l) => l.pathname === base && open(l.search) },
      ]}
    />
  )
}
