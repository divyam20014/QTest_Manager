import type { Defect } from '@/api/defects'
import type { RowDetailConfig } from '@/components/list/RowDetailDrawer'
import { LevelBadge } from '@/components/ui/LevelBadge'
import { defectPath } from '@/lib/entityRoutes'
import { formatWhen } from '@/lib/formatWhen'
import { levelTone } from '@/lib/statusTones'
import { DefectStatusBadge } from './DefectStatusBadge'
import { severityTone } from './statusDisplay'

/** What the side drawer shows for one defect in the list. */
export const defectDetailConfig: RowDetailConfig<Defect> = {
  entity: 'defect',
  title: (d) => d.title,
  badges: (d) => (
    <>
      <DefectStatusBadge status={d.status} label={d.status_label} />
      <LevelBadge tone={severityTone(d.severity)}>{d.severity} severity</LevelBadge>
      <LevelBadge tone={levelTone(d.priority)}>{d.priority} priority</LevelBadge>
    </>
  ),
  fields: (d) => [
    { label: 'Defect ID', value: <span className="font-mono text-xs">{d.display_id ?? d.id.slice(0, 8)}</span> },
    { label: 'Project', value: d.project_name },
    { label: 'Module', value: d.module_name ?? '—' },
    { label: 'Assignee', value: d.assigned_to_name ?? 'Unassigned' },
    { label: 'Reporter', value: d.reported_by_name ?? 'Unknown' },
    { label: 'Environment', value: d.environment ?? '—' },
    { label: 'Fix version', value: d.fix_version ?? '—' },
    { label: 'Resolution', value: d.resolution ?? '—' },
    { label: 'Labels', value: d.labels.length ? d.labels.join(', ') : '—' },
    {
      label: 'Test cases',
      value: d.linked_test_cases.length ? d.linked_test_cases.map((t) => t.display_id ?? t.title).join(', ') : '—',
    },
    { label: 'Reported', value: formatWhen(d.date_reported ?? d.created_at) },
    { label: 'Age', value: d.sla_breached ? 'SLA breached' : `${d.age_days}d` },
  ],
  description: (d) => d.description,
  href: (d) => defectPath(d.project_id, d.id),
}
