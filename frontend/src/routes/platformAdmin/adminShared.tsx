import { Ban, CheckCircle2, Clock, PauseCircle } from 'lucide-react'

import { type TenantStatus } from '@/api/platformAdmin'
import { Badge } from '@/components/ui/badge'

export const STATUS_TONE: Record<TenantStatus, 'positive' | 'neutral' | 'critical' | 'warning'> = {
  approved: 'positive',
  pending: 'neutral',
  suspended: 'critical',
  inactive: 'warning',
}

export const STATUS_ICON: Record<TenantStatus, typeof CheckCircle2> = {
  approved: CheckCircle2,
  pending: Clock,
  suspended: Ban,
  inactive: PauseCircle,
}

export function StatusBadge({ status }: { status: TenantStatus }) {
  const Icon = STATUS_ICON[status]
  return (
    <Badge tone={STATUS_TONE[status]} className="gap-1">
      <Icon aria-hidden="true" className="h-3 w-3" />
      {status}
    </Badge>
  )
}

export const PAGE_SIZE = 25

export const REGION_OPTIONS = ['us', 'eu', 'apac']

export const PASSWORD_HINT =
  'At least 12 characters, with an uppercase letter, a lowercase letter, and a digit.'
