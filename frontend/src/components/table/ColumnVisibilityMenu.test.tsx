import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ColumnVisibilityMenu } from './ColumnVisibilityMenu'
import type { TableColumnDef } from './tablePrefs'

const COLUMNS: TableColumnDef[] = [
  { key: 'title', label: 'Title', alwaysVisible: true },
  { key: 'owner', label: 'Owner' },
  { key: 'region', label: 'Region', defaultHidden: true },
]

function setup(visible: string[]) {
  const toggleVisible = vi.fn()
  const showAll = vi.fn()
  const reset = vi.fn()
  const setDensity = vi.fn()
  render(
    <ColumnVisibilityMenu
      columns={COLUMNS}
      isVisible={(key) => key === 'title' || visible.includes(key)}
      toggleVisible={toggleVisible}
      showAll={showAll}
      reset={reset}
      density="comfortable"
      setDensity={setDensity}
    />,
  )
  fireEvent.click(screen.getByRole('button', { name: /Columns/ }))
  return { toggleVisible, showAll, reset, setDensity }
}

const modeRadio = (name: string) => screen.getByRole('radio', { name })

describe('ColumnVisibilityMenu', () => {
  it('is the shared Default / All fields / Custom picker', () => {
    setup(['owner'])
    expect(screen.getByRole('dialog', { name: 'Choose columns' })).toBeInTheDocument()
    for (const name of ['Default', 'All fields', 'Custom']) expect(modeRadio(name)).toBeInTheDocument()
    // Always-visible columns are not offered; optional ones are listed with a checkbox.
    expect(screen.queryByRole('checkbox', { name: 'Title' })).toBeNull()
    expect(screen.getByRole('checkbox', { name: 'Owner' })).toBeChecked()
    expect(screen.getByRole('checkbox', { name: 'Region' })).not.toBeChecked()
  })

  it('reads the mode from what is visible', () => {
    setup(['owner']) // the default set: everything except defaultHidden
    expect(modeRadio('Default')).toBeChecked()
  })

  it('calls reset when Default is chosen from All fields', () => {
    const { reset, showAll } = setup(['owner', 'region'])
    expect(modeRadio('All fields')).toBeChecked()
    fireEvent.click(modeRadio('Default'))
    expect(reset).toHaveBeenCalledTimes(1)
    expect(showAll).not.toHaveBeenCalled()
  })

  it('calls showAll when All fields is chosen from Default', () => {
    const { reset, showAll } = setup(['owner'])
    fireEvent.click(modeRadio('All fields'))
    expect(showAll).toHaveBeenCalledTimes(1)
    expect(reset).not.toHaveBeenCalled()
  })

  it('shows Custom when the set is neither the default nor everything, and toggles one column', () => {
    const { toggleVisible } = setup([])
    expect(modeRadio('Custom')).toBeChecked()
    fireEvent.click(screen.getByRole('checkbox', { name: 'Owner' }))
    expect(toggleVisible).toHaveBeenCalledWith('owner')
  })

  it('keeps the density toggle', () => {
    const { setDensity } = setup(['owner'])
    fireEvent.click(screen.getByRole('radio', { name: 'compact' }))
    expect(setDensity).toHaveBeenCalledWith('compact')
  })

  it('renders nothing when there is nothing to choose and no density control', () => {
    const { container } = render(
      <ColumnVisibilityMenu
        columns={[{ key: 'title', label: 'Title', alwaysVisible: true }]}
        isVisible={() => true}
        toggleVisible={() => {}}
        showAll={() => {}}
        reset={() => {}}
      />,
    )
    expect(container).toBeEmptyDOMElement()
  })
})
