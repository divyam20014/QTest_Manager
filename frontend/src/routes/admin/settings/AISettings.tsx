import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { getAIStatus, type AIModelStatus, type ExternalAIStatus } from '@/api/ai'
import { ApiError } from '@/api/client'
import { getSettings, updateSettings, type TenantSettings } from '@/api/settings'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { FormError } from '@/components/ui/form-field'
import { useToast } from '@/lib/toast'

// ADR-228: AI runs on the organization's own model server (local model), so there is
// no API key to manage -- only the on/off switch and the model server's status.
// ADR-236: an admin may also allow external models for test case and defect tasks. Their keys
// belong to the server's operator and never reach this screen.
export function AISettingsCard() {
  const settingsQuery = useQuery({ queryKey: ['settings'], queryFn: getSettings })
  const forbidden = settingsQuery.error instanceof ApiError && settingsQuery.error.code === 'forbidden'

  if (forbidden || settingsQuery.isLoading || !settingsQuery.data) {
    return null
  }

  return <AISettingsForm initial={settingsQuery.data} />
}

function statusText(status: AIModelStatus | undefined, failed: boolean): string {
  if (failed) return 'Could not check the model server.'
  if (!status) return 'Checking the model server…'
  if (!status.reachable) return 'Model server not reachable. AI features will fail until it is running.'
  if (!status.model_installed) return `Model server running, but the model ${status.model} is not installed.`
  return `Ready: model ${status.model} on your own server.`
}

// ADR-235: simple capabilities may run on a smaller, faster model; without it they use the main one.
function fastModelText(status: AIModelStatus | undefined): string | null {
  if (!status?.fast_model) return null
  return status.fast_model_installed
    ? `Fast model ${status.fast_model}: installed`
    : `Fast model ${status.fast_model}: not installed (simple tasks use the standard model)`
}

const EXTERNAL_STATE: Record<ExternalAIStatus['state'], string> = {
  not_configured: 'Not set up on this server',
  not_approved: 'Waiting for its quality check',
  paused: 'Paused after an error',
  limit_reached: 'Daily limit reached',
  ready: 'Ready',
}

function leftToday(p: ExternalAIStatus): string {
  const parts: string[] = []
  if (p.requests_limit != null) parts.push(`${p.requests_left} of ${p.requests_limit} requests`)
  if (p.units_limit != null) {
    parts.push(`${(p.units_left ?? 0).toLocaleString()} of ${p.units_limit.toLocaleString()} ${p.unit}`)
  }
  return parts.join(', ')
}

function ExternalModels({ providers }: { providers: ExternalAIStatus[] }) {
  return (
    <ul className="flex flex-col gap-2 text-xs" aria-label="External AI models">
      {providers.map((p) => (
        <li key={p.provider} data-testid={`ai-external-${p.provider}`}>
          <div>
            <span className="font-medium">{p.label}: </span>
            {EXTERNAL_STATE[p.state]}
            {p.state === 'paused' && p.paused_until
              ? ` until ${new Date(p.paused_until).toLocaleTimeString()}`
              : ''}
          </div>
          {p.state !== 'not_configured' && (
            <div className="text-[var(--muted-foreground)]">
              {p.model} · {leftToday(p)} left today
            </div>
          )}
          {p.last_error && (
            <div className="text-[var(--muted-foreground)]">Last error: {p.last_error}</div>
          )}
        </li>
      ))}
    </ul>
  )
}

export function AISettingsForm({ initial }: { initial: TenantSettings }) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const statusQuery = useQuery({ queryKey: ['ai-status'], queryFn: getAIStatus, retry: false })

  const saveMutation = useMutation({
    mutationFn: (req: { ai_enabled?: boolean; ai_external_allowed?: boolean }) => updateSettings(req),
    onSuccess: (data) => {
      queryClient.setQueryData(['settings'], data)
      showToast('success', 'AI settings saved')
    },
    // No onError toast -- `serverError` below already renders this inline.
  })

  const serverError = saveMutation.error instanceof ApiError ? saveMutation.error.message : null
  const ready = statusQuery.data?.reachable && statusQuery.data?.model_installed
  const fastText = fastModelText(statusQuery.data)

  return (
    <Card>
      <CardHeader>
        <CardTitle>AI features</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-md flex-col gap-3 text-sm">
          <p className="text-xs text-[var(--muted-foreground)]">
            AI runs on a model hosted on your own server. Your data stays there unless you allow
            external AI below. It drafts test cases from requirements, reviews test cases, flags
            tests affected by a requirement change, answers questions about your data and suggests possible defect causes. Every
            generated test case is a draft that still needs human review and approval.
          </p>
          <p className="text-xs" role="status" data-testid="ai-model-status">
            <span className="font-medium">Model status: </span>
            {ready ? '✓ ' : ''}
            {statusText(statusQuery.data, statusQuery.isError)}
          </p>
          {fastText && (
            <p className="text-xs text-[var(--muted-foreground)]" data-testid="ai-fast-model-status">
              {fastText}
            </p>
          )}
          <div className="flex items-center gap-3">
            <Button
              type="button"
              size="sm"
              disabled={saveMutation.isPending}
              onClick={() => saveMutation.mutate({ ai_enabled: !initial.ai_enabled })}
            >
              {initial.ai_enabled ? 'Disable AI features' : 'Enable AI features'}
            </Button>
            <span className="text-xs text-[var(--muted-foreground)]">
              Currently {initial.ai_enabled ? 'enabled' : 'disabled'}.
            </span>
          </div>
          <div className="flex flex-col gap-2 border-t border-[var(--border)] pt-3">
            <label className="flex items-start gap-2">
              <input
                type="checkbox"
                className="mt-0.5"
                checked={initial.ai_external_allowed ?? false}
                disabled={saveMutation.isPending}
                aria-describedby="ai-external-help"
                onChange={(e) => saveMutation.mutate({ ai_external_allowed: e.target.checked })}
              />
              <span className="font-medium">Allow external AI</span>
            </label>
            <p id="ai-external-help" className="text-xs text-[var(--muted-foreground)]">
              When on, the text of requirements, test cases and defects may be sent to the providers
              below to write or review test cases and analyse defects. Do not turn this on if that
              text holds customer data. BRDs, policy documents, premiums, quotes, insurance rules
              and Copilot questions always stay on your own server.
            </p>
            {statusQuery.data?.external && <ExternalModels providers={statusQuery.data.external} />}
          </div>
          <FormError>{serverError}</FormError>
        </div>
      </CardContent>
    </Card>
  )
}
