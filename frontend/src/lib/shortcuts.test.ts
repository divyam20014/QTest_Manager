import { describe, expect, it } from 'vitest'

import { resolveShortcut } from './shortcuts'

const press = (key: string, extra: Partial<KeyboardEvent> = {}) => ({
  key,
  ctrlKey: false,
  metaKey: false,
  altKey: false,
  target: document.body as EventTarget,
  ...extra,
})

describe('resolveShortcut', () => {
  it('opens help on ? and arms on g', () => {
    expect(resolveShortcut(press('?'), false)).toEqual({ type: 'help' })
    expect(resolveShortcut(press('g'), false)).toEqual({ type: 'arm' })
  })

  it('goes to a page on g then a letter, and ignores unknown letters', () => {
    expect(resolveShortcut(press('r'), true)).toEqual({ type: 'go', path: '/repository' })
    expect(resolveShortcut(press('z'), true)).toBeNull()
    expect(resolveShortcut(press('r'), false)).toBeNull()
  })

  it('stays quiet while typing and with modifier keys', () => {
    const input = document.createElement('input')
    expect(resolveShortcut(press('?', { target: input }), false)).toBeNull()
    expect(resolveShortcut(press('g', { ctrlKey: true }), false)).toBeNull()
  })
})
