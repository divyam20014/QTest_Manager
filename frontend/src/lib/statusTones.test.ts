import { describe, expect, it } from 'vitest'

import { RUN_STATUS_ICON, RUN_STATUS_TONE } from '@/routes/execution/runStatus'
import { categoricalColor, valueColor } from '@/routes/reporting/palette'

import { levelColor, levelDot } from './statusTones'

describe('priority and severity colours', () => {
  it('gives each level its own colour, the same in lists and charts', () => {
    const levels = ['Critical', 'High', 'Medium', 'Low']
    expect(new Set(levels.map(levelDot)).size).toBe(4)
    expect(new Set(levels.map(levelColor)).size).toBe(4)
    expect(levelColor('Critical')).toBe('var(--status-serious)')
    expect(levelColor('A custom level')).toBe('var(--status-neutral)')
  })

  it('colours a report of levels by level and any other report by slot', () => {
    expect(valueColor(['Low', 'Critical'], 1, false)).toBe(levelColor('Critical'))
    expect(valueColor(['Open', 'Closed'], 1, false)).toBe(categoricalColor(1, false))
  })
})

describe('run status', () => {
  it('does not show a run in progress as done', () => {
    expect(RUN_STATUS_TONE.in_progress).not.toBe('positive')
    expect(RUN_STATUS_ICON.in_progress).not.toBe(RUN_STATUS_ICON.finished)
  })
})
