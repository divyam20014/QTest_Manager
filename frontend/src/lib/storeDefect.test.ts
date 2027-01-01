import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it } from 'vitest'

import type { Defect } from '@/api/defects'

import { storeDefect } from './storeDefect'

const defect = (id: string, status: string, row_version: number) => ({ id, status, row_version }) as unknown as Defect

describe('storeDefect', () => {
  it('updates the open record, the lists and the boards, and nothing else', () => {
    const client = new QueryClient()
    const other = defect('d2', 'New', 1)
    const page = { items: [defect('d1', 'Assigned', 3), other], total: 2 }
    const without = { items: [other], total: 1 }
    client.setQueryData(['defects', 'detail', 'd1'], defect('d1', 'Assigned', 3))
    client.setQueryData(['defects', 'page', {}, 'x', 1], page)
    client.setQueryData(['defects', 'board', {}, 'Assigned', 1, 20], page)
    client.setQueryData(['defects', 'board', {}, 'New', 1, 20], without)

    const saved = defect('d1', 'In Progress', 4)
    storeDefect(client, saved)

    expect(client.getQueryData(['defects', 'detail', 'd1'])).toEqual(saved)
    expect(client.getQueryData(['defects', 'page', {}, 'x', 1])).toEqual({ items: [saved, other], total: 2 })
    expect(client.getQueryData(['defects', 'board', {}, 'Assigned', 1, 20])).toEqual({ items: [saved, other], total: 2 })
    expect(client.getQueryData(['defects', 'board', {}, 'New', 1, 20])).toBe(without)
  })

  it('does not invent a record that no screen has loaded', () => {
    const client = new QueryClient()
    storeDefect(client, defect('d1', 'New', 1))
    expect(client.getQueryData(['defects', 'detail', 'd1'])).toBeUndefined()
  })
})
