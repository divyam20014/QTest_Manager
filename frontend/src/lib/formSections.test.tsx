import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'

import { initialSections, sectionsWithData, useFormSections } from './formSections'

const DEFAULTS = { 1: true, 2: true, 5: false, 6: false }
const OPTIONAL = [5, 6]

describe('initialSections', () => {
  it('uses the defaults when nothing is remembered', () => {
    expect(initialSections(DEFAULTS, {}, OPTIONAL, [])).toEqual(DEFAULTS)
  })

  it('applies a remembered choice to optional sections only', () => {
    expect(initialSections(DEFAULTS, { 6: true, 1: false }, OPTIONAL, [])).toEqual({ 1: true, 2: true, 5: false, 6: true })
  })

  it('opens a section that already has data, even if it was remembered closed', () => {
    expect(initialSections(DEFAULTS, { 5: false }, OPTIONAL, [5])[5]).toBe(true)
  })
})

describe('sectionsWithData', () => {
  it('lists the sections holding a value; blanks, empty lists and false do not count', () => {
    const sectionOf = { title: 1, root_cause: 5, labels: 6, notes: 6, flag: 5 }
    expect(sectionsWithData({ title: 'x', root_cause: '  ', labels: [], notes: '', flag: false }, sectionOf)).toEqual([1])
    expect(sectionsWithData({ title: '', root_cause: 'Code', labels: ['a'], notes: '', flag: false }, sectionOf)).toEqual([5, 6])
  })
})

describe('useFormSections', () => {
  beforeEach(() => localStorage.clear())

  it('remembers what the user opens, per form', () => {
    const first = renderHook(() => useFormSections('defect', DEFAULTS, OPTIONAL, []))
    expect(first.result.current.open[6]).toBe(false)
    act(() => first.result.current.toggle(6))
    expect(first.result.current.open[6]).toBe(true)

    const second = renderHook(() => useFormSections('defect', DEFAULTS, OPTIONAL, []))
    expect(second.result.current.open[6]).toBe(true)
    const other = renderHook(() => useFormSections('test-case', DEFAULTS, OPTIONAL, []))
    expect(other.result.current.open[6]).toBe(false)
  })

  it('does not remember a required section, nor a direct setOpen (Expand all, errors)', () => {
    const first = renderHook(() => useFormSections('defect', DEFAULTS, OPTIONAL, []))
    act(() => first.result.current.toggle(1))
    act(() => first.result.current.setOpen({ 5: true, 6: true }))
    const second = renderHook(() => useFormSections('defect', DEFAULTS, OPTIONAL, []))
    expect(second.result.current.open).toEqual(DEFAULTS)
  })
})
