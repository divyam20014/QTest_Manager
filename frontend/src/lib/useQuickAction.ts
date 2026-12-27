import { useEffect, useRef } from 'react'
import { useSearchParams } from 'react-router-dom'

/**
 * The top bar's "+ New" menu and the command palette (lib/quickCreate.ts) link to a page with
 * `?action=<name>`. A page that owns the create form calls this: once it is `ready` (the data
 * and permissions it needs have loaded) the action runs one time and is removed from the URL,
 * so a refresh or the back button does not run it again.
 */
export function useQuickAction(name: string, ready: boolean, run: () => void): void {
  const [params, setParams] = useSearchParams()
  const runRef = useRef(run)
  runRef.current = run
  const asked = params.get('action') === name
  useEffect(() => {
    if (!ready || !asked) return
    runRef.current()
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        next.delete('action')
        return next
      },
      { replace: true },
    )
  }, [ready, asked, setParams])
}
