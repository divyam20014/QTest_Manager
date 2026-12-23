import { describe, expect, it, vi } from 'vitest'

import type { User } from '@/api/users'

import { bulkSummary, planBulk, runBulk } from './bulkUsers'

function user(id: string, over: Partial<User> = {}): User {
  return {
    id,
    email: `${id}@x.co`,
    name: id.toUpperCase(),
    role: 'tester',
    role_id: 'r-tester',
    is_active: true,
    created_at: '',
    last_login_at: null,
    ...over,
  }
}

const ME = 'me'

describe('planBulk (3.3)', () => {
  const users = [
    user('a'),
    user('b', { is_active: false, role_id: 'r-lead' }),
    user('me', { role_id: 'r-admin' }),
    user('gone', { erased_at: '2026-01-01', is_active: false }),
  ]

  it('deactivate: skips yourself, anyone already deactivated and erased accounts', () => {
    const plan = planBulk('deactivate', users, ME)
    expect(plan.eligible.map((u) => u.id)).toEqual(['a'])
    expect(plan.skipped.map((s) => [s.user.id, s.reason])).toEqual([
      ['b', 'already deactivated'],
      ['me', 'you cannot deactivate yourself'],
      ['gone', 'personal data erased'],
    ])
  })

  it('activate: only deactivated, non-erased accounts', () => {
    const plan = planBulk('activate', users, ME)
    expect(plan.eligible.map((u) => u.id)).toEqual(['b'])
    expect(plan.skipped.map((s) => s.user.id)).toEqual(['a', 'me', 'gone'])
  })

  it('role: skips yourself, erased accounts and people who already have that role', () => {
    const plan = planBulk('role', users, ME, 'r-tester')
    expect(plan.eligible.map((u) => u.id)).toEqual(['b'])
    expect(plan.skipped.map((s) => [s.user.id, s.reason])).toEqual([
      ['a', 'already has this role'],
      ['me', 'you cannot change your own role'],
      ['gone', 'personal data erased'],
    ])
  })
})

describe('runBulk', () => {
  it('runs one at a time, in order, and keeps going after a failure', async () => {
    const seen: string[] = []
    const fn = vi.fn(async (u: User) => {
      seen.push(u.id)
      if (u.id === 'b') throw new Error('Cannot deactivate the last admin')
    })
    const result = await runBulk([user('a'), user('b'), user('c')], fn)
    expect(seen).toEqual(['a', 'b', 'c'])
    expect(result.done).toBe(2)
    expect(result.failed.map((f) => [f.user.id, f.message])).toEqual([['b', 'Cannot deactivate the last admin']])
  })
})

describe('bulkSummary', () => {
  it('says how many were done and names what was skipped or failed', () => {
    const text = bulkSummary(
      'deactivated',
      { done: 2, failed: [{ user: user('b'), message: 'Cannot deactivate the last admin' }] },
      [{ user: user('me'), reason: 'you cannot deactivate yourself' }],
    )
    expect(text).toBe(
      '2 users deactivated. 1 skipped (ME: you cannot deactivate yourself). 1 failed (B: Cannot deactivate the last admin).',
    )
  })

  it('is short when everything worked', () => {
    expect(bulkSummary('activated', { done: 1, failed: [] }, [])).toBe('1 user activated.')
  })
})
