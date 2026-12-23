import { describe, expect, it } from 'vitest'

import { type RunActionFlags, planRunActions } from './runActions'

const MANAGER: RunActionFlags = {
  finished: false,
  paused: false,
  canManage: true,
  canFinish: true,
  canEdit: true,
  canRerun: false,
  canDelete: true,
}
const plan = (over: Partial<RunActionFlags> = {}) => planRunActions({ ...MANAGER, ...over })

describe('planRunActions (3.1): one primary action for the run state', () => {
  it('an active run leads with Finish and keeps the rest in More, Delete last', () => {
    expect(plan()).toEqual({ primary: 'finish', more: ['edit', 'addCases', 'pause', 'delete'] })
  })

  it('a paused run leads with Resume; Finish moves to More', () => {
    expect(plan({ paused: true, canEdit: false })).toEqual({
      primary: 'resume',
      more: ['addCases', 'finish', 'delete'],
    })
  })

  it('a finished run with failed cases leads with Rerun failed; Reopen moves to More', () => {
    expect(plan({ finished: true, canFinish: false, canEdit: false, canRerun: true })).toEqual({
      primary: 'rerun',
      more: ['reopen', 'delete'],
    })
  })

  it('a finished run with nothing to rerun leads with Reopen', () => {
    expect(plan({ finished: true, canFinish: false, canEdit: false })).toEqual({
      primary: 'reopen',
      more: ['delete'],
    })
  })

  it('a tester with no run rights gets no buttons at all', () => {
    expect(plan({ canManage: false, canFinish: false, canEdit: false, canDelete: false })).toEqual({
      primary: null,
      more: [],
    })
  })

  it('someone who can create runs but not manage this one can still rerun failed cases', () => {
    expect(plan({ canManage: false, canFinish: false, canEdit: false, canDelete: false, canRerun: true })).toEqual({
      primary: 'rerun',
      more: [],
    })
  })

  it('never lists the primary action twice, and Delete is only ever offered to those who may', () => {
    for (const finished of [false, true])
      for (const paused of [false, true])
        for (const canRerun of [false, true]) {
          const p = plan({ finished, paused: !finished && paused, canRerun })
          if (p.primary) expect(p.more).not.toContain(p.primary)
          expect(new Set(p.more).size).toBe(p.more.length)
        }
    expect(plan({ canDelete: false }).more).not.toContain('delete')
  })
})
