import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { AIModelStatus, ExternalAIStatus } from '@/api/ai'
import type { TenantSettings } from '@/api/settings'
import { ToastProvider } from '@/lib/toast'

import { AISettingsForm } from './AISettings'

const updateSettings = vi.fn()
const getAIStatus = vi.fn()
vi.mock('@/api/settings', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/settings')>()),
  updateSettings: (...args: unknown[]) => updateSettings(...args),
}))
vi.mock('@/api/ai', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/ai')>()),
  getAIStatus: () => getAIStatus(),
}))

const base = { ai_enabled: false, ai_provider: 'local' } as TenantSettings
const ready: AIModelStatus = { provider: 'local', model: 'qwen3:4b', reachable: true, model_installed: true }

function setup(settings: TenantSettings) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <AISettingsForm initial={settings} />
      </ToastProvider>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  updateSettings.mockReset()
  getAIStatus.mockReset()
  updateSettings.mockResolvedValue({ ...base, ai_enabled: true })
})

describe('AISettingsForm (ADR-228: local model, no API key)', () => {
  it('has no API key field and enables AI with the switch alone', async () => {
    getAIStatus.mockResolvedValue(ready)
    setup(base)
    expect(screen.queryByLabelText(/api key/i)).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Enable AI features' }))
    expect(updateSettings).toHaveBeenCalledWith({ ai_enabled: true })
  })

  it('shows the model as ready when the server answers and the model is installed', async () => {
    getAIStatus.mockResolvedValue(ready)
    setup(base)
    expect(await screen.findByText(/Ready: model qwen3:4b/)).toBeInTheDocument()
  })

  it('says when the model server is down or the model is missing', async () => {
    getAIStatus.mockResolvedValue({ ...ready, reachable: false, model_installed: false })
    const { unmount } = setup(base)
    expect(await screen.findByText(/not reachable/)).toBeInTheDocument()
    unmount()

    getAIStatus.mockResolvedValue({ ...ready, model_installed: false })
    setup(base)
    expect(await screen.findByText(/is not installed/)).toBeInTheDocument()
  })

  it('shows the fast model line (ADR-235)', async () => {
    getAIStatus.mockResolvedValue({ ...ready, fast_model: 'qwen3:1.7b', fast_model_installed: false })
    const { unmount } = setup(base)
    expect(
      await screen.findByText('Fast model qwen3:1.7b: not installed (simple tasks use the standard model)'),
    ).toBeInTheDocument()
    unmount()

    getAIStatus.mockResolvedValue({ ...ready, fast_model: 'qwen3:1.7b', fast_model_installed: true })
    setup(base)
    expect(await screen.findByText('Fast model qwen3:1.7b: installed')).toBeInTheDocument()
  })

  it('hides the fast model line without a fast model', async () => {
    getAIStatus.mockResolvedValue({ ...ready, fast_model: null, fast_model_installed: null })
    setup(base)
    await screen.findByText(/Ready: model qwen3:4b/)
    expect(screen.queryByText(/Fast model/)).not.toBeInTheDocument()
  })

  it('allows external AI only when an admin ticks it, and says what is sent (ADR-236)', async () => {
    getAIStatus.mockResolvedValue(ready)
    setup({ ...base, ai_enabled: true })
    const box = screen.getByRole('checkbox', { name: 'Allow external AI' })
    expect(box).not.toBeChecked()
    expect(box).toHaveAccessibleDescription(/always stay on your own server/)
    await userEvent.click(box)
    expect(updateSettings).toHaveBeenCalledWith({ ai_external_allowed: true })
  })

  it('shows each external model with its allowance and last error (ADR-236)', async () => {
    const groq: ExternalAIStatus = {
      provider: 'groq',
      label: 'Groq',
      model: 'openai/gpt-oss-120b',
      state: 'ready',
      approved_tasks: ['review_test_case'],
      requests_left: 97,
      requests_limit: 100,
      units_left: 150000,
      units_limit: 200000,
      unit: 'tokens',
      paused_until: null,
      last_error: null,
      last_error_at: null,
      last_success_at: null,
    }
    const external: ExternalAIStatus[] = [
      groq,
      { ...groq, provider: 'cloudflare', label: 'Cloudflare', state: 'paused', last_error: 'Cloudflare rate limit reached' },
      { ...groq, provider: 'openrouter', label: 'OpenRouter', state: 'not_configured' },
    ]
    getAIStatus.mockResolvedValue({ ...ready, external })
    setup({ ...base, ai_external_allowed: true })
    const first = await screen.findByTestId('ai-external-groq')
    expect(first).toHaveTextContent('Groq: Ready')
    expect(first).toHaveTextContent('97 of 100 requests')
    expect(screen.getByTestId('ai-external-cloudflare')).toHaveTextContent('Last error: Cloudflare rate limit reached')
    expect(screen.getByTestId('ai-external-openrouter')).toHaveTextContent('Not set up on this server')
    expect(screen.getByRole('checkbox', { name: 'Allow external AI' })).toBeChecked()
  })

  it('offers to disable when AI is on', () => {
    getAIStatus.mockResolvedValue(ready)
    setup({ ...base, ai_enabled: true })
    expect(screen.getByRole('button', { name: 'Disable AI features' })).toBeInTheDocument()
  })
})
