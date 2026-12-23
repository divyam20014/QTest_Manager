import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ToastProvider } from '@/lib/toast'

import { useVerdictUndo } from './verdictUndo'

const undoVerdict = vi.fn()
const recordVerdict = vi.fn()
vi.mock('@/api/execution', () => ({
  undoVerdict: (...a: unknown[]) => undoVerdict(...a),
  recordVerdict: (...a: unknown[]) => recordVerdict(...a),
}))

const onChanged = vi.fn()
type Announce = ReturnType<typeof useVerdictUndo>
let announce: Announce

function Harness() {
  announce = useVerdictUndo(onChanged)
  return null
}

function setup() {
  return render(
    <ToastProvider>
      <Harness />
    </ToastProvider>,
  )
}

const NOTHING_BEFORE = { verdict: null, actual_result: null }

beforeEach(() => {
  undoVerdict.mockReset().mockResolvedValue({})
  recordVerdict.mockReset().mockResolvedValue({})
  onChanged.mockReset()
})

describe('useVerdictUndo (3.2)', () => {
  it('says what was marked, with an Undo button, for a Pass', () => {
    setup()
    act(() => announce('s1', 'pass', NOTHING_BEFORE))
    expect(screen.getByRole('status')).toHaveTextContent('Marked Pass')
    expect(screen.getByRole('button', { name: 'Undo' })).toBeInTheDocument()
  })

  it('uses the one word N/A for an ignored step', () => {
    setup()
    act(() => announce('s1', 'ignore', NOTHING_BEFORE))
    expect(screen.getByRole('status')).toHaveTextContent('Marked N/A')
    expect(screen.getByRole('status')).not.toHaveTextContent(/ignore/i)
  })

  it('Undo of a first verdict clears the step and refreshes the console', async () => {
    const user = userEvent.setup()
    setup()
    act(() => announce('s1', 'pass', NOTHING_BEFORE))
    await user.click(screen.getByRole('button', { name: 'Undo' }))
    await waitFor(() => expect(undoVerdict).toHaveBeenCalledWith('s1'))
    expect(recordVerdict).not.toHaveBeenCalled()
    await waitFor(() => expect(onChanged).toHaveBeenCalled())
  })

  it('Undo of a changed verdict puts the earlier one back, with its actual result', async () => {
    const user = userEvent.setup()
    setup()
    act(() => announce('s1', 'pass', { verdict: 'fail', actual_result: 'Saw an error' }))
    await user.click(screen.getByRole('button', { name: 'Undo' }))
    await waitFor(() => expect(recordVerdict).toHaveBeenCalledWith('s1', 'fail', 'Saw an error'))
    expect(undoVerdict).not.toHaveBeenCalled()
  })

  it('offers no Undo for a Fail (it already asked for an actual result and opens the defect form)', () => {
    setup()
    act(() => announce('s1', 'fail', NOTHING_BEFORE))
    expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull()
  })

  it('shows the server’s reason when Undo is refused', async () => {
    undoVerdict.mockRejectedValue(new Error('Cannot modify steps on a finished test run'))
    const user = userEvent.setup()
    setup()
    act(() => announce('s1', 'pass', NOTHING_BEFORE))
    await user.click(screen.getByRole('button', { name: 'Undo' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Cannot modify steps on a finished test run')
    expect(onChanged).not.toHaveBeenCalled()
  })
})
