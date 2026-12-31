import { useSearchParams } from 'react-router-dom'

import { hasPermission } from '@/api/auth'
import { LinkTabs, type LinkTabItem } from '@/components/ui/tabs'
import { useAuth } from '@/lib/auth'
import { useSingleSidebar } from '@/lib/workspaceConfig'

import { DEFAULT_REPORT_VIEW, REPORT_VIEWS, parseReportView } from './reportViews'

// ADR-108 / ADR-191 / ADR-198: one strip for the whole Reports area. The three analytics views share the
// /reporting page (and keep the chosen project, which the breadcrumbs and the filter bar read);
// Compliance is the print-ready report (it opens outside the app shell and is only offered to roles
// that can export it) and the Report builder is its own page.
export function ReportTabs({ projectId }: { projectId?: string }) {
  const { user } = useAuth()
  const [params] = useSearchParams()
  const { single } = useSingleSidebar()
  const project = projectId ?? params.get('project')
  const items: LinkTabItem[] = [
    ...REPORT_VIEWS.map((v) => {
      const query = new URLSearchParams()
      if (v.key !== DEFAULT_REPORT_VIEW) query.set('view', v.key)
      if (project) query.set('project', project)
      const qs = query.toString()
      return {
        label: v.label,
        to: `/reporting${qs ? `?${qs}` : ''}`,
        isActive: (loc: { pathname: string; search: string }) =>
          loc.pathname === '/reporting' && parseReportView(new URLSearchParams(loc.search).get('view')) === v.key,
      }
    }),
    ...(single && project ? [{ label: 'Traceability', to: `/projects/${project}/traceability-matrix`, end: true }] : []),
    // 2.2 (N4): the Metrics page was reachable only by one text link; it is a part of Reports.
    { label: 'Metrics', to: '/metrics', end: true },
    ...(hasPermission(user, 'report.compliance_export')
      ? [{ label: 'Compliance', to: '/reporting/print', end: true }]
      : []),
    { label: 'Report builder', to: `/reporting/builder${project ? `?project=${encodeURIComponent(project)}` : ''}`, end: true },
  ]
  return <LinkTabs items={items} label="Report sections" className="-mb-2" />
}
