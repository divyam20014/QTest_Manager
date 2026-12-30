import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { AIModelStatus } from '@/api/ai'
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

  it('offers to disable when AI is on', () => {
    getAIStatus.mockResolvedValue(ready)
    setup({ ...base, ai_enabled: true })
    expect(screen.getByRole('button', { name: 'Disable AI features' })).toBeInTheDocument()
  })
})
