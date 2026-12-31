import { useQuery } from '@tanstack/react-query'
import { Navigate, useParams, useSearchParams } from 'react-router-dom'

import { hasPermission } from '@/api/auth'
import { getProject } from '@/api/projects'
import { PageHeader } from '@/components/ui/PageHeader'
import { Tabs, type TabItem } from '@/components/ui/tabs'
import { useAuth } from '@/lib/auth'
import { useProjectAccess } from '@/lib/useProjectAccess'
import { useSingleSidebar } from '@/lib/workspaceConfig'
import { Backlog } from '@/routes/tasks/Backlog'
import { RequirementsView } from '@/routes/tasks/RequirementsView'
import { Sprints } from '@/routes/tasks/Sprints'

import { MilestonesCard } from './ProjectMilestones'
import { BuildsReleasesCard } from './ProjectReleases'
import { ProjectResourcing } from './ProjectResourcing'
import { TestPlansCard } from './TestPlansCard'
import { TestSuitesCard } from './TestSuitesCard'

// ADR-122 / ADR-131 / 2.4: the Plan tab (URL `test-plans`, kept so old links work). Everything that plans the
// work is a visible sub-tab here: test suites and plans, sprints, backlog, requirements, milestones,
// workload, releases and builds. Sprints, Backlog and Requirements are the same views the Tasks tab offers
// (`?view=`), given the same rights; `?section=` opens one, and Suites & plans stays the default.
const SECTIONS = ['suites', 'sprints', 'backlog', 'requirements', 'milestones', 'resourcing', 'releases'] as const
type Section = (typeof SECTIONS)[number]

/** Single-sidebar layout (ADR-237): this page is Releases and holds only these; every other section has one home elsewhere. */
const RELEASE_SECTIONS: Section[] = ['releases', 'milestones', 'resourcing']

/** Where a section that is not part of Releases lives in the single-sidebar layout; null when it stays here. */
function movedTo(projectId: string, params: URLSearchParams): string | null {
  const asked = params.get('section')
  const section = !asked && params.get('action') === 'new-suite' ? 'suites' : asked
  const next = new URLSearchParams(params)
  if (section === 'suites' || section === 'plans') {
    next.set('section', section)
    return `/projects/${projectId}/${section === 'suites' ? 'test-cases' : 'test-runs'}?${next}`
  }
  if (section === 'sprints' || section === 'backlog' || section === 'requirements') {
    next.delete('section')
    next.set('view', section)
    return `/projects/${projectId}/tasks?${next}`
  }
  return null
}

export function ProjectPlanning() {
  const { projectId = '' } = useParams<{ projectId: string }>()
  const [params, setParams] = useSearchParams()
  const { user } = useAuth()
  const { single, isLoading } = useSingleSidebar()
  const canManage = useProjectAccess(projectId).isManager
  const projectQuery = useQuery({
    queryKey: ['projects', projectId],
    queryFn: () => getProject(projectId),
    enabled: !!projectId,
  })
  // The same rules as the Tasks tab: nothing can be planned or reordered on an archived project.
  const open = !projectQuery.data?.archived_at
  const canPlan = hasPermission(user, 'planning.manage') && open
  const canReorder = hasPermission(user, 'task.manage') && open
  const canImport = hasPermission(user, 'requirement.manage') && open
  const asked = params.get('section')
  const moved = movedTo(projectId, params)
  // Wait for the layout before opening a section that may live on another page.
  if (moved && isLoading) return null
  if (moved && single) return <Navigate to={moved} replace />
  const sections: readonly Section[] = single ? RELEASE_SECTIONS : SECTIONS
  const section: Section = sections.find((s) => s === asked) ?? sections[0]
  const items: TabItem[] = [
    {
      key: 'suites',
      label: 'Suites & plans',
      content: (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <TestSuitesCard projectId={projectId} canManage={canManage} />
          <TestPlansCard projectId={projectId} canManage={canManage} />
        </div>
      ),
    },
    {
      key: 'sprints',
      label: 'Sprints',
      content: (
        <Sprints
          projectId={projectId}
          canPlan={canPlan}
          selectedId={params.get('sprint') ?? ''}
          onSelect={(id) =>
            setParams(
              (prev) => {
                const next = new URLSearchParams(prev)
                next.set('section', 'sprints')
                if (id) next.set('sprint', id)
                else next.delete('sprint')
                return next
              },
              { replace: true },
            )
          }
        />
      ),
    },
    { key: 'backlog', label: 'Backlog', content: <Backlog projectId={projectId} canReorder={canReorder} canPlan={canPlan} /> },
    {
      key: 'requirements',
      label: 'Requirements',
      content: <RequirementsView projectId={projectId} canImport={canImport} />,
    },
    {
      key: 'milestones',
      label: 'Milestones',
      content: (
        <div className="max-w-3xl">
          <MilestonesCard projectId={projectId} />
        </div>
      ),
    },
    {
      key: 'resourcing',
      label: 'Workload',
      content: <ProjectResourcing projectId={projectId} />,
    },
    {
      key: 'releases',
      label: 'Releases & builds',
      content: (
        <div className="max-w-3xl">
          <BuildsReleasesCard projectId={projectId} canManage={canManage} />
        </div>
      ),
    },
  ]
  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title={single ? 'Releases' : 'Plan'}
        description={single ? 'Releases and builds, milestones and the workload of this project.' : "Sprints, backlog and requirements, milestones, releases and workload, and the test suites and plans of this project."}
      />
      {/* Keyed so that a link to the other section switches to it while the page is open. */}
      <Tabs
        key={section}
        defaultKey={section}
        items={sections.map((key) => items.find((i) => i.key === key)!)}
      />
    </div>
  )
}
