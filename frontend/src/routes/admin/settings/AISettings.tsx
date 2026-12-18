import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { ApiError } from '@/api/client'
import { getSettings, updateSettings, type TenantSettings } from '@/api/settings'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useToast } from '@/lib/toast'
import { FormError } from '@/components/ui/form-field'

// Phase 3 (AI/SaaS vision roadmap): tenant-level AI enable/disable + the
// Gemini API key, reusing this same settings mechanism rather than a
// second one. The key is write-only -- the server never returns it, only
// whether one is configured.
export function AISettingsCard() {
  const settingsQuery = useQuery({ queryKey: ['settings'], queryFn: getSettings })
  const forbidden = settingsQuery.error instanceof ApiError && settingsQuery.error.code === 'forbidden'

  if (forbidden || settingsQuery.isLoading || !settingsQuery.data) {
    return null
  }

  return <AISettingsForm initial={settingsQuery.data} />
}

export function AISettingsForm({ initial }: { initial: TenantSettings }) {
  const queryClient = useQueryClient()
  const [apiKeyInput, setApiKeyInput] = useState('')
  const { show: showToast } = useToast()

  const saveMutation = useMutation({
    mutationFn: (req: { ai_enabled?: boolean; ai_api_key?: string }) => updateSettings(req),
    onSuccess: (data) => {
      queryClient.setQueryData(['settings'], data)
      setApiKeyInput('')
      showToast('success', 'AI settings saved')
    },
    // No onError toast -- `serverError` below already renders this inline.
  })

  const serverError = saveMutation.error instanceof ApiError ? saveMutation.error.message : null

  return (
    <Card>
      <CardHeader>
        <CardTitle>AI Test Case Generator</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex max-w-sm flex-col gap-3 text-sm">
          <p className="text-xs text-[var(--muted-foreground)]">
            Provider: <span className="font-medium">{initial.ai_provider}</span>. Lets a project
            member generate draft test cases from a requirement — every generated case is created
            as a normal draft that still needs human review and approval before it counts for
            anything.
          </p>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="ai-api-key">Gemini API Key</Label>
            <Input
              id="ai-api-key"
              type="password"
              placeholder={initial.ai_api_key_configured ? 'Configured — enter a new key to replace' : 'Not configured'}
              value={apiKeyInput}
              onChange={(e) => setApiKeyInput(e.target.value)}
            />
            <div className="flex items-center gap-2">
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={!apiKeyInput || saveMutation.isPending}
                onClick={() => saveMutation.mutate({ ai_api_key: apiKeyInput })}
              >
                Save Key
              </Button>
              {initial.ai_api_key_configured && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={saveMutation.isPending}
                  onClick={() => saveMutation.mutate({ ai_api_key: '' })}
                >
                  Clear Key
                </Button>
              )}
            </div>
          </div>
          <div className="flex items-center gap-3">
            <Button
              type="button"
              size="sm"
              disabled={saveMutation.isPending}
              onClick={() => saveMutation.mutate({ ai_enabled: !initial.ai_enabled })}
            >
              {initial.ai_enabled ? 'Disable AI Generation' : 'Enable AI Generation'}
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
