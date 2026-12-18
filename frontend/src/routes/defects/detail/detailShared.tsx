import { type ReactNode } from 'react'

export const HISTORY_ACTION_LABEL: Record<string, string> = {
  'defect.created': 'Defect created',
  'defect.updated': 'Fields updated',
  'defect.status_changed': 'Status changed',
  'defect.assigned': 'Assignee changed',
  'defect.link_added': 'Link added',
  'defect.link_removed': 'Link removed',
  'defect.root_cause_set': 'Root cause set',
  'defect.reopened': 'Reopened',
  'defect.environment_set': 'Environment set',
  'defect.build_release_set': 'Build/Release set',
  'defect.retest_started': 'Retest started',
  'defect.retest_result': 'Retest result recorded',
  'defect.attachment_added': 'Attachment added',
  'defect.attachment_removed': 'Attachment removed',
}

export function Field({ label, children, wide }: { label: string; children: ReactNode; wide?: boolean }) {
  return (
    <div className={wide ? 'sm:col-span-2 lg:col-span-3' : undefined}>
      <p className="text-xs text-[var(--muted-foreground)]">{label}</p>
      <div className="mt-0.5 min-w-0 break-words text-sm">{children}</div>
    </div>
  )
}

export const dash = <span className="text-[var(--muted-foreground)]">—</span>
