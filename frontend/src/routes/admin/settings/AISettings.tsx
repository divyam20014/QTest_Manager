import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { getAIStatus, type AIModelStatus } from '@/api/ai'
import { ApiError } from '@/api/client'
import { getSettings, updateSettings, type TenantSettings } from '@/api/settings'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { FormError } from '@/components/ui/form-field'
import { useToast } from '@/lib/toast'

// ADR-228: AI runs on the organization's own model server (local model), so there is
// no API key to manage -- only the on/off switch and the model server's status.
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

export function AISettingsForm({ initial }: { initial: TenantSettings }) {
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const statusQuery = useQuery({ queryKey: ['ai-status'], queryFn: getAIStatus, retry: false })

  const saveMutation = useMutation({
    mutationFn: (req: { ai_enabled: boolean }) => updateSettings(req),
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
            AI runs on a model hosted on your own server, so your data never leaves it. It drafts
            test cases from requirements, reviews test cases, flags tests affected by a requirement
            change, answers questions about your data and suggests possible defect causes. Every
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
          <FormError>{serverError}</FormError>
        </div>
      </CardContent>
    </Card>
  )
}
