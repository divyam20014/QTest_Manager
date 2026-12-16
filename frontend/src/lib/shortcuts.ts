// ADR-186: keyboard shortcuts. "?" opens the help; "g" then a letter jumps to a main page.
// Shortcuts never fire while the person is typing or while a dialog/menu has focus handling of its own.

export interface GoShortcut {
  key: string
  label: string
  path: string
}

export const GO_SHORTCUTS: GoShortcut[] = [
  { key: 'd', label: 'Dashboard', path: '/' },
  { key: 'm', label: 'My work', path: '/my-work' },
  { key: 'p', label: 'Projects', path: '/projects' },
  { key: 'r', label: 'Test repository', path: '/repository' },
  { key: 't', label: 'Test runs', path: '/test-runs' },
  { key: 'x', label: 'Active executions', path: '/test-runs?tab=executions' },
]

/** How long after "g" the second key is still accepted. */
export const GO_WINDOW_MS = 1500

export function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  if (target.isContentEditable) return true
  const tag = target.tagName
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.getAttribute('role') === 'combobox'
}

export type ShortcutAction = { type: 'help' } | { type: 'go'; path: string } | { type: 'arm' } | null

/** Decides what a key press means. `armed` says whether "g" was pressed a moment ago. */
export function resolveShortcut(event: Pick<KeyboardEvent, 'key' | 'ctrlKey' | 'metaKey' | 'altKey' | 'target'>, armed: boolean): ShortcutAction {
  if (event.ctrlKey || event.metaKey || event.altKey) return null
  if (isTypingTarget(event.target)) return null
  if (event.key === '?') return { type: 'help' }
  if (armed) {
    const hit = GO_SHORTCUTS.find((s) => s.key === event.key.toLowerCase())
    return hit ? { type: 'go', path: hit.path } : null
  }
  if (event.key === 'g') return { type: 'arm' }
  return null
}
