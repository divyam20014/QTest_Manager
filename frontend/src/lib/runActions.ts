/**
 * Which actions the Test Run header shows (Wave 3.1). The header used to show up to seven
 * same-looking buttons. Now it shows one primary button chosen by the run's state, and the
 * rest sit in a "More run actions" menu with Delete last and in red.
 *
 * What a person may do is decided by the caller (the same permission checks as before);
 * this only decides how the allowed actions are laid out.
 */

export type RunActionId = 'finish' | 'resume' | 'rerun' | 'reopen' | 'edit' | 'addCases' | 'pause' | 'delete'

export interface RunActionFlags {
  finished: boolean
  paused: boolean
  canManage: boolean
  canFinish: boolean
  canEdit: boolean
  canRerun: boolean
  canDelete: boolean
}

/** The order the menu lists actions in (Delete is appended after a separator by the caller). */
const MENU_ORDER: RunActionId[] = ['edit', 'addCases', 'pause', 'resume', 'rerun', 'reopen', 'finish']

export function planRunActions(f: RunActionFlags): { primary: RunActionId | null; more: RunActionId[] } {
  const live = !f.finished
  const available = new Set<RunActionId>()
  if (f.canEdit) available.add('edit')
  if (f.canManage && live) available.add('addCases')
  if (f.canManage && live && !f.paused) available.add('pause')
  if (f.canManage && live && f.paused) available.add('resume')
  if (f.canRerun) available.add('rerun')
  if (f.canManage && f.finished) available.add('reopen')
  if (f.canFinish) available.add('finish')

  // What most likely comes next for a run in this state.
  const preference: RunActionId[] = f.finished
    ? ['rerun', 'reopen']
    : f.paused
      ? ['resume', 'finish', 'rerun']
      : ['finish', 'rerun']
  const primary = preference.find((id) => available.has(id)) ?? null

  const more = MENU_ORDER.filter((id) => available.has(id) && id !== primary)
  if (f.canDelete) more.push('delete')
  return { primary, more }
}
