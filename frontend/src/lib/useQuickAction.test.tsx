import { render, screen } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { useQuickAction } from './useQuickAction'

function Probe({ ready, run }: { ready: boolean; run: () => void }) {
  useQuickAction('new-suite', ready, run)
  return <p data-testid="search">{useLocation().search}</p>
}

function setup(url: string, ready = true) {
  const run = vi.fn()
  render(
    <MemoryRouter initialEntries={[url]}>
      <Probe ready={ready} run={run} />
    </MemoryRouter>,
  )
  return run
}

describe('useQuickAction', () => {
  it('runs once for its action and takes the action out of the URL', () => {
    const run = setup('/p?section=suites&action=new-suite')
    expect(run).toHaveBeenCalledTimes(1)
    expect(screen.getByTestId('search')).toHaveTextContent('?section=suites')
  })

  it('ignores other actions and leaves the URL alone', () => {
    const run = setup('/p?action=create')
    expect(run).not.toHaveBeenCalled()
    expect(screen.getByTestId('search')).toHaveTextContent('?action=create')
  })

  it('waits until the page is ready, keeping the action in the URL', () => {
    const run = setup('/p?action=new-suite', false)
    expect(run).not.toHaveBeenCalled()
    expect(screen.getByTestId('search')).toHaveTextContent('?action=new-suite')
  })
})
