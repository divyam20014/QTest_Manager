import type { User } from '@/api/users'

/**
 * Bulk actions on the Users page (Wave 3.3). There is no bulk endpoint: each person is changed
 * with the same single-user call as before, one at a time, so every server rule (for example
 * "the last admin cannot be deactivated") and the per-user audit entry still apply.
 */

export type BulkAction = 'deactivate' | 'activate' | 'role'

export interface Skipped {
  user: User
  reason: string
}

export interface BulkPlan {
  eligible: User[]
  skipped: Skipped[]
}

/** Who a bulk action will change, and who it will leave alone (with the reason). */
export function planBulk(action: BulkAction, users: User[], selfId: string | undefined, roleId?: string): BulkPlan {
  const eligible: User[] = []
  const skipped: Skipped[] = []
  for (const user of users) {
    const reason = skipReason(action, user, selfId, roleId)
    if (reason) skipped.push({ user, reason })
    else eligible.push(user)
  }
  return { eligible, skipped }
}

function skipReason(action: BulkAction, user: User, selfId: string | undefined, roleId?: string): string | null {
  const isSelf = user.id === selfId
  if (action === 'deactivate') {
    if (isSelf) return 'you cannot deactivate yourself'
    if (user.erased_at) return 'personal data erased'
    if (!user.is_active) return 'already deactivated'
  } else if (action === 'activate') {
    if (user.erased_at) return 'personal data erased'
    if (user.is_active) return 'already active'
  } else {
    if (isSelf) return 'you cannot change your own role'
    if (user.erased_at) return 'personal data erased'
    if (user.role_id === roleId) return 'already has this role'
  }
  return null
}

export interface BulkResult {
  done: number
  failed: { user: User; message: string }[]
}

/** One at a time, in order; a failure is recorded and the rest still run. */
export async function runBulk(users: User[], fn: (user: User) => Promise<unknown>): Promise<BulkResult> {
  const result: BulkResult = { done: 0, failed: [] }
  for (const user of users) {
    try {
      await fn(user)
      result.done += 1
    } catch (error) {
      result.failed.push({ user, message: error instanceof Error && error.message ? error.message : 'failed' })
    }
  }
  return result
}

/** e.g. "2 users deactivated. 1 skipped (Ann: you cannot deactivate yourself). 1 failed (Bo: …)." */
export function bulkSummary(verb: string, result: BulkResult, skipped: Skipped[]): string {
  const parts = [`${result.done} ${result.done === 1 ? 'user' : 'users'} ${verb}.`]
  const list = (items: { user: User; text: string }[]) => items.map((i) => `${i.user.name}: ${i.text}`).join('; ')
  if (skipped.length > 0) {
    parts.push(`${skipped.length} skipped (${list(skipped.map((s) => ({ user: s.user, text: s.reason })))}).`)
  }
  if (result.failed.length > 0) {
    parts.push(`${result.failed.length} failed (${list(result.failed.map((f) => ({ user: f.user, text: f.message })))}).`)
  }
  return parts.join(' ')
}
