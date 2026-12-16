import { useId, useState } from 'react'

import type { ColumnMode } from '@/lib/columnModes'
import { ColumnModeMenu } from './ColumnModeMenu'
import type { TableColumnDef, TableDensity } from './tablePrefs'

/**
 * Column picker of the lists that have no server field catalogue (Test Runs, Projects, Tasks, the
 * traceability matrix). It is the same control as the Test Cases and Defects picker (`ColumnModeMenu`):
 * Default / All fields / Custom, a checklist and the row-density toggle. The mode is worked out from
 * what is visible: Default is the columns not marked `defaultHidden`, All is every optional column,
 * anything else is Custom.
 */
export function ColumnVisibilityMenu({
  columns,
  isVisible,
  toggleVisible,
  showAll,
  reset,
  density,
  setDensity,
}: {
  columns: TableColumnDef[]
  isVisible: (key: string) => boolean
  toggleVisible: (key: string) => void
  showAll: () => void
  /** Back to the default columns (`useColumnPrefs().resetColumns`). */
  reset: () => void
  /** ADR-105: row-density toggle in the same menu (desktop tables only). */
  density?: TableDensity
  setDensity?: (density: TableDensity) => void
}) {
  const idPrefix = useId()
  // "Custom" is a state of the picker, not of the data: choosing it keeps the columns as they are.
  const [pickedCustom, setPickedCustom] = useState(false)
  const optional = columns.filter((c) => !c.alwaysVisible)

  if (optional.length === 0 && !setDensity) return null

  const shown = optional.filter((c) => isVisible(c.key)).map((c) => c.key)
  const defaults = optional.filter((c) => !c.defaultHidden).map((c) => c.key)
  const isDefault = shown.length === defaults.length && defaults.every((k) => shown.includes(k))
  const isAll = shown.length === optional.length
  const derived: ColumnMode = isDefault ? 'default' : isAll ? 'all' : 'custom'
  const mode: ColumnMode = pickedCustom ? 'custom' : derived

  return (
    <ColumnModeMenu
      columns={optional}
      keys={shown}
      mode={mode}
      onMode={(next) => {
        setPickedCustom(next === 'custom')
        if (next === 'default') reset()
        else if (next === 'all') showAll()
      }}
      onToggle={(key) => {
        setPickedCustom(false)
        toggleVisible(key)
      }}
      density={density}
      setDensity={setDensity}
      idPrefix={idPrefix}
      modeHelp={{
        default: 'The standard columns for this list.',
        all: `All ${optional.length} optional columns.`,
        custom: 'Tick the columns you want.',
      }}
    />
  )
}
