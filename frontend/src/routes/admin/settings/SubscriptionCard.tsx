import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { ApiError } from '@/api/client'
import { LoadingBlock } from '@/components/ui/skeleton'
import { ErrorState } from '@/components/ui/empty-state'
import { getSubscription, getSubscriptionHistory, getSubscriptionUsage, listAvailablePlans, switchPlan } from '@/api/settings'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { humanizeActionCode } from '@/lib/labels'
import { useToast } from '@/lib/toast'
import { formatWhen } from '@/lib/formatWhen'

// Tier 1 / ADR-053: read-only -- assignment is platform-admin-only
// (schema/admin-assignment only, no payment gateway).
export const SUBSCRIPTION_STATUS_TONE = {
  trialing: 'neutral',
  active: 'positive',
  past_due: 'critical',
  canceled: 'critical',
} as const

export function UsageBar({ label, used, limit }: { label: string; used: number; limit: number | null }) {
  const pct = limit ? Math.min(100, Math.round((used / limit) * 100)) : 0
  return (
    <div className="flex flex-col gap-1">
      <div className="flex justify-between text-xs text-[var(--muted-foreground)]">
        <span>{label}</span>
        <span>
          {used}
          {limit !== null ? ` / ${limit}` : ' (unlimited)'}
        </span>
      </div>
      {limit !== null && (
        <div className="h-1.5 w-full rounded-full bg-[var(--muted)]">
          <div
            className="h-1.5 rounded-full bg-[var(--primary)]"
            style={{ width: `${pct}%` }}
          />
        </div>
      )}
    </div>
  )
}

// Pass 2 (ADR-064): self-serve plan browsing/switching, schema + UI only --
// no payment gateway. Switching changes Subscription.plan_id immediately;
// there is no checkout, so the UI must say that plainly rather than imply
// a real billing transaction occurred.
export function SubscriptionCard() {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const subscriptionQuery = useQuery({ queryKey: ['subscription'], queryFn: getSubscription })
  const plansQuery = useQuery({ queryKey: ['subscription-plans'], queryFn: listAvailablePlans })
  const usageQuery = useQuery({ queryKey: ['subscription-usage'], queryFn: getSubscriptionUsage })
  const historyQuery = useQuery({
    queryKey: ['subscription-history'],
    queryFn: getSubscriptionHistory,
  })
  const forbidden =
    subscriptionQuery.error instanceof ApiError && subscriptionQuery.error.code === 'forbidden'

  const switchMutation = useMutation({
    mutationFn: (planCode: string) => switchPlan(planCode),
    onSuccess: (data) => {
      queryClient.setQueryData(['subscription'], data)
      queryClient.invalidateQueries({ queryKey: ['subscription-usage'] })
      queryClient.invalidateQueries({ queryKey: ['subscription-history'] })
      showToast('success', `Switched to the ${data.plan.name} plan`)
    },
    onError: (err) => {
      if (err instanceof ApiError) showToast('error', err.message)
    },
  })

  if (forbidden) return null

  return (
    <Card>
      <CardHeader>
        <CardTitle>Subscription</CardTitle>
      </CardHeader>
      <CardContent>
        {subscriptionQuery.isError ? (
          <ErrorState error={subscriptionQuery.error} onRetry={() => subscriptionQuery.refetch()} />
        ) : subscriptionQuery.isLoading || !subscriptionQuery.data ? (
          <LoadingBlock label="Loading subscription" rows={2} />
        ) : (
          <div className="flex flex-col gap-5 text-sm">
            <div className="flex items-center gap-2">
              <span className="font-medium">{subscriptionQuery.data.plan.name}</span>
              <Badge tone={SUBSCRIPTION_STATUS_TONE[subscriptionQuery.data.status]}>
                {subscriptionQuery.data.status}
              </Badge>
            </div>

            {usageQuery.data && (
              <div className="flex max-w-sm flex-col gap-3">
                <UsageBar
                  label="Seats"
                  used={usageQuery.data.seat_count}
                  limit={usageQuery.data.seat_limit}
                />
                <UsageBar
                  label="Storage (MB)"
                  used={usageQuery.data.storage_used_mb}
                  limit={usageQuery.data.storage_limit_mb}
                />
                <UsageBar
                  label="AI requests this month"
                  used={usageQuery.data.ai_requests_this_period}
                  limit={usageQuery.data.ai_monthly_request_limit}
                />
              </div>
            )}

            <div>
              <p className="mb-2 text-xs font-medium text-[var(--muted-foreground)]">
                Available plans
              </p>
              <p className="mb-2 text-xs text-[var(--muted-foreground)]">
                No payment required — plan changes take effect immediately.
              </p>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                {plansQuery.data?.map((plan) => {
                  const isCurrent = plan.code === subscriptionQuery.data?.plan.code
                  return (
                    <div
                      key={plan.id}
                      className={`flex flex-col gap-2 rounded-[var(--radius-card)] border p-3 ${
                        isCurrent
                          ? 'border-[var(--primary)] bg-[var(--muted)]'
                          : 'border-[var(--border)]'
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-medium">{plan.name}</span>
                        {isCurrent && <Badge tone="positive">Current</Badge>}
                      </div>
                      <ul className="flex flex-col gap-0.5 text-xs text-[var(--muted-foreground)]">
                        <li>Seats: {plan.seat_limit ?? 'Unlimited'}</li>
                        <li>Storage: {plan.storage_limit_mb ?? 'Unlimited'} MB</li>
                        <li>AI requests/mo: {plan.ai_monthly_request_limit ?? 'Unlimited'}</li>
                      </ul>
                      {!isCurrent && (
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={switchMutation.isPending}
                          onClick={() => switchMutation.mutate(plan.code)}
                        >
                          Switch to this plan
                        </Button>
                      )}
                    </div>
                  )
                })}
              </div>
            </div>

            {historyQuery.data && historyQuery.data.length > 0 && (
              <div>
                <p className="mb-2 text-xs font-medium text-[var(--muted-foreground)]">
                  Plan change history
                </p>
                <ul className="flex flex-col gap-1 text-xs text-[var(--muted-foreground)]">
                  {historyQuery.data.map((entry) => (
                    <li key={entry.id}>
                      {formatWhen(entry.created_at)} —{' '}
                      {humanizeActionCode(entry.action)}
                      {entry.metadata?.to_plan_code
                        ? ` → ${String(entry.metadata.to_plan_code)}`
                        : ''}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  )
}
