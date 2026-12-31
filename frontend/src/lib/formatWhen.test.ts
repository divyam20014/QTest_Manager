import { describe, expect, it } from 'vitest'

import { formatDay, formatWhen } from './formatWhen'

describe('formatDay / formatWhen', () => {
  it('writes the month as a word, so day and month cannot be swapped', () => {
    expect(formatDay('2026-03-04')).toMatch(/Mar/)
    expect(formatDay('2026-03-04T12:00:00Z')).toMatch(/Mar/)
    expect(formatWhen('2026-03-04T12:00:00Z')).toMatch(/Mar.*\d:\d\d/)
  })

  it('keeps a plain calendar date on its own day, whatever the time zone', () => {
    const zone = process.env.TZ
    try {
      for (const tz of ['America/Los_Angeles', 'Asia/Kolkata', 'UTC']) {
        process.env.TZ = tz
        expect(formatDay('2026-03-04'), tz).toMatch(/\b4\b/)
      }
    } finally {
      if (zone === undefined) delete process.env.TZ
      else process.env.TZ = zone
    }
  })

  it('shows seconds only when asked (audit records)', () => {
    expect(formatWhen('2026-03-04T12:00:07Z')).not.toMatch(/:07/)
    expect(formatWhen('2026-03-04T12:00:07Z', { seconds: true })).toMatch(/:07/)
  })

  it('shows a dash for no value and never prints "Invalid Date"', () => {
    expect(formatDay(null)).toBe('—')
    expect(formatWhen('')).toBe('—')
    expect(formatDay('soon')).toBe('soon')
  })
})
