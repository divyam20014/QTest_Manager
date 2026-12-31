// Every tab showed the bare Vite default "frontend" before this -- a
// single route -> title map (used by both the browser tab title and the
// breadcrumb trail's own labels) rather than a per-page hook duplicated
// across ~25 route components.
const EXACT_TITLES: Record<string, string> = {
  '/': 'Dashboard',
  '/login': 'Sign In',
  '/signup': 'Start Your Trial',
  '/platform-admin': 'Platform Administration',
  '/my-work': 'My Work',
  '/ai': 'AI',
  '/projects': 'Projects',
  '/metrics': 'Metrics',
  '/test-repository': 'Test Cases',
  '/repository': 'Test Library',
  '/test-runs': 'Test Runs',
  '/defects': 'Defects',
  '/defects/new': 'New Defect',
  '/dashboards': 'Manage Dashboards',
  '/reporting': 'Reports',
  '/reporting/builder': 'Report builder',
  '/reporting/print': 'Compliance Report',
  '/admin/users': 'Admin › Users & Roles',
  '/admin/teams': 'Admin › Teams',
  '/admin/roles': 'Admin › Roles & Permissions',
  '/admin/audit-logs': 'Admin › Audit Logs',
  '/admin/environments': 'Admin › Environments',
  '/admin/task-statuses': 'Admin › Task Statuses',
  '/admin/access-rules': 'Admin › Access Rules',
  '/admin/workspace': 'Admin › Navigation & layout',
  '/settings': 'Admin › Settings',
  '/account': 'My Account',
}

const SEGMENT_TITLES: Record<string, string> = {
  projects: 'Project',
  requirements: 'Requirement',
  'test-cases': 'Test Case',
  'test-runs': 'Test Run',
  'test-run-cases': 'Execution Console',
  defects: 'Defect',
  tasks: 'Task',
}

const PROJECT_TAB_TITLES: Record<string, string> = {
  tasks: 'Work items',
  'test-plans': 'Plan',
  releases: 'Releases',
  team: 'Team',
  activity: 'Activity',
  settings: 'Settings',
  'traceability-matrix': 'Traceability Matrix',
}

function isId(segment: string) {
  return /^[0-9a-f-]{8,}$/i.test(segment)
}

/** `single`: the single-sidebar layout, where the Plan page holds only releases, milestones and workload. */
export function getPageTitle(pathname: string, single = false): string {
  if (pathname.startsWith('/accept-invite')) return 'Accept Invitation'
  if (pathname.startsWith('/reset-password') || pathname === '/forgot-password') return 'Reset Password'
  if (pathname.startsWith('/verify-email')) return 'Confirm Email'
  if (pathname === '/user-guide') return 'User Guide'
  if (EXACT_TITLES[pathname]) return EXACT_TITLES[pathname]
  if (/^\/defects\/[^/]+\/edit$/.test(pathname)) return 'Edit Defect'
  if (/^\/projects\/[^/]+\/defects\/new$/.test(pathname)) return 'New Defect'
  if (/^\/projects\/[^/]+\/defects\/[^/]+\/edit$/.test(pathname)) return 'Edit Defect'
  if (/^\/projects\/[^/]+\/test-cases\/[^/]+\/edit$/.test(pathname)) return 'Edit Test Case'
  if (/^\/projects\/[^/]+\/test-cases\/new$/.test(pathname)) return 'New Test Case'
  if (pathname.startsWith('/dashboards/')) return 'Dashboard'
  if (/^\/projects\/[^/]+$/.test(pathname)) return 'Project Overview'
  // ADR-122: project workspace tabs.
  const projectTab = /^\/projects\/[^/]+\/(tasks|test-plans|releases|team|activity|settings|traceability-matrix)$/.exec(pathname)
  if (projectTab && single && projectTab[1] === 'test-plans') return 'Project Releases'
  if (projectTab) return `Project ${PROJECT_TAB_TITLES[projectTab[1]]}`

  const segments = pathname.split('/').filter(Boolean)
  // Walk backwards: the most specific recognizable segment wins (e.g.
  // /test-cases/:id -> the "test-cases" segment, not its trailing id).
  for (let i = segments.length - 1; i >= 0; i--) {
    const segment = segments[i]
    if (isId(segment)) continue
    if (SEGMENT_TITLES[segment]) {
      // If the id directly follows this segment, it's a detail view.
      const isDetail = i < segments.length - 1 && isId(segments[i + 1])
      return isDetail ? `${SEGMENT_TITLES[segment]} Detail` : `${SEGMENT_TITLES[segment]}s`
    }
  }
  return 'Q-Vera'
}
