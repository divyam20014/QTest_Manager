import { describe, expect, it } from 'vitest'

import { permissionAreaLabel } from './permissionAreas'

describe('permissionAreaLabel', () => {
  it('names the known areas in plain language', () => {
    expect(permissionAreaLabel('repository')).toBe('Test Library')
    expect(permissionAreaLabel('testcase')).toBe('Test cases')
    expect(permissionAreaLabel('tenant')).toBe('Organization settings')
  })
  it('shows an unknown prefix capitalised instead of hiding it', () => {
    expect(permissionAreaLabel('new_thing')).toBe('New thing')
  })
})
