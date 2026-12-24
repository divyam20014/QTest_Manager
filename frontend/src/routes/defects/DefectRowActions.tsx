import { MoreHorizontal } from 'lucide-react'
import { useNavigate } from 'react-router-dom'

import type { Defect } from '@/api/defects'
import { DropdownMenu } from '@/components/ui/dropdown-menu'
import { IconButton } from '@/components/ui/icon-button'
import { defectEditPath, defectPath } from '@/lib/entityRoutes'
import type { useDefectPermissions } from '@/lib/useDefectPermissions'
import type { ActionDefect } from './DefectActionDialogs'

/** The fields the status / assign / retest dialogs need from a list row. */
export const toActionDefect = (d: Defect): ActionDefect => ({
  id: d.id,
  status: d.status,
  title: d.title,
  display_id: d.display_id,
  resolution: d.resolution,
  assigned_to: d.assigned_to,
  reported_by: d.reported_by,
  project_id: d.project_id,
  row_version: d.row_version,
})

/** The "..." menu at the end of a defect row; each entry is offered only to people who may use it. */
export function DefectRowActions({
  defect: d,
  perms,
  canListUsers,
  onAssign,
  onChangeStatus,
  onDelete,
}: {
  defect: Defect
  perms: ReturnType<typeof useDefectPermissions>
  canListUsers: boolean
  onAssign: (defect: Defect) => void
  onChangeStatus: (defect: Defect) => void
  onDelete: (defect: Defect) => void
}) {
  const navigate = useNavigate()
  return (
    <div className="flex justify-end">
      <DropdownMenu
        label={`Actions for ${d.display_id ?? d.title}`}
        items={[
          { label: 'Open', onSelect: () => navigate(defectPath(d.project_id, d.id)) },
          ...(perms.canEdit ? [{ label: 'Edit', onSelect: () => navigate(defectEditPath(d.project_id, d.id)) }] : []),
          ...(perms.canAssign && canListUsers ? [{ label: 'Assign', onSelect: () => onAssign(d) }] : []),
          ...(perms.canChangeStatus || perms.canClose ? [{ label: 'Change status', onSelect: () => onChangeStatus(d) }] : []),
          ...(perms.canDelete
            ? [{ type: 'separator' as const }, { label: 'Delete', destructive: true, onSelect: () => onDelete(d) }]
            : []),
        ]}
        trigger={(props) => (
          <IconButton {...props} tooltipAlign="end" aria-label={`Actions for ${d.display_id ?? d.title}`}>
            <MoreHorizontal aria-hidden="true" />
          </IconButton>
        )}
      />
    </div>
  )
}
