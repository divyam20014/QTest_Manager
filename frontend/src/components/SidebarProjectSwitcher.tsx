import { useQuery } from '@tanstack/react-query'
import { Check, ChevronsUpDown, Search } from 'lucide-react'
import { type KeyboardEvent, useEffect, useId, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'

import { getProject } from '@/api/projects'
import { LoadingBlock } from '@/components/ui/skeleton'
import { retargetPath, useActiveProject } from '@/lib/activeProject'
import { useProjectOptions } from '@/lib/useProjectOptions'
import { cn } from '@/lib/utils'

/**
 * 2.3 (N2): the project you are working in, at the top of the sidebar. "All projects" is the default;
 * choosing a project makes the sidebar's Test Cases, Test Runs, Defects and Reports open that project's
 * view, and re-scopes the list you are on. It only steers navigation; access is still the server's call.
 */
export function SidebarProjectSwitcher({ collapsed }: { collapsed: boolean }) {
  const { projectId, choose, clear } = useActiveProject()
  const navigate = useNavigate()
  const { pathname, search } = useLocation()
  const uid = useId()
  const listId = `${uid}-list`
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const rootRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  // The name of the chosen project; a project that is gone or no longer yours is forgotten.
  const current = useQuery({
    queryKey: ['projects', projectId],
    queryFn: () => getProject(projectId!),
    enabled: !!projectId,
    staleTime: 60_000,
    retry: false,
  })
  useEffect(() => {
    if (projectId && current.isError) clear()
  }, [projectId, current.isError, clear])

  const { options, query: projectsQuery } = useProjectOptions(open, query)
  // Row 0 is always "All projects"; the matching projects follow.
  const rows: ({ kind: 'all' } | { kind: 'project'; id: string; name: string; hint: string })[] = [
    ...(!query.trim() ? [{ kind: 'all' as const }] : []),
    ...options.map((o) => ({
      kind: 'project' as const,
      id: o.project.id,
      name: o.project.name,
      hint: o.project.id === projectId ? 'Current' : o.recent ? 'Recent' : o.project.status,
    })),
  ]

  useEffect(() => {
    if (!open) return
    inputRef.current?.focus()
    function onPointerDown(event: MouseEvent) {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', onPointerDown)
    return () => document.removeEventListener('mousedown', onPointerDown)
  }, [open])

  if (collapsed) return null

  function close(returnFocus: boolean) {
    setOpen(false)
    setQuery('')
    setActive(0)
    if (returnFocus) triggerRef.current?.focus()
  }

  function pick(index: number) {
    const row = rows[index]
    if (!row) return
    close(false)
    const next = row.kind === 'all' ? null : row.id
    if (next === projectId) return
    if (next === null) clear()
    else choose(next)
    const target = retargetPath(pathname, search, next)
    if (target) navigate(target)
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      setActive((i) => Math.min(rows.length - 1, i + 1))
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      setActive((i) => Math.max(0, i - 1))
    } else if (event.key === 'Enter') {
      event.preventDefault()
      pick(active)
    } else if (event.key === 'Escape') {
      event.preventDefault()
      close(true)
    } else if (event.key === 'Tab') {
      close(false)
    }
  }

  const label = projectId ? (current.data?.name ?? 'Project…') : 'All projects'
  const rowId = (i: number) => `${uid}-opt-${i}`

  return (
    <div ref={rootRef} className="relative px-3 pb-2">
      <button
        ref={triggerRef}
        type="button"
        aria-label={`Switch project (now ${label})`}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        data-testid="sidebar-project-switcher"
        onClick={() => (open ? close(true) : setOpen(true))}
        className="flex min-h-9 w-full items-center justify-between gap-2 rounded-[var(--radius-control)] border border-[var(--sidebar-border)] px-2.5 text-left text-sm hover:bg-[var(--muted)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ring)]"
      >
        <span className="min-w-0 truncate">{label}</span>
        <ChevronsUpDown aria-hidden="true" className="size-4 shrink-0 text-[var(--muted-foreground)]" />
      </button>
      {open && (
        <div
          data-overlay-popup=""
          className="absolute inset-x-3 top-full z-50 mt-1 rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-raised)] p-2 shadow-lg"
        >
          <div className="relative">
            <Search
              aria-hidden="true"
              className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-[var(--muted-foreground)]"
            />
            <input
              ref={inputRef}
              role="combobox"
              aria-label="Search projects"
              aria-expanded="true"
              aria-controls={listId}
              aria-activedescendant={rows[active] ? rowId(active) : undefined}
              aria-autocomplete="list"
              autoComplete="off"
              placeholder="Search projects"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value)
                setActive(0)
              }}
              onKeyDown={onKeyDown}
              className="h-9 w-full rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--background)] pl-8 pr-2 text-sm placeholder:text-[var(--muted-foreground)] focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--ring)]"
            />
          </div>
          <ul id={listId} role="listbox" aria-label="Projects" className="mt-2 max-h-72 overflow-y-auto">
            {projectsQuery.isLoading && (
              <li role="presentation" className="px-2 py-2">
                <LoadingBlock label="Loading projects..." rows={2} />
              </li>
            )}
            {projectsQuery.isError && <li className="px-2 py-2 text-sm text-[var(--muted-foreground)]">Could not load projects.</li>}
            {projectsQuery.isSuccess && options.length === 0 && query.trim() && (
              <li className="px-2 py-2 text-sm text-[var(--muted-foreground)]">No project matches.</li>
            )}
            {rows.map((row, i) => {
              const selected = row.kind === 'all' ? projectId === null : row.id === projectId
              return (
                <li
                  key={row.kind === 'all' ? 'all' : row.id}
                  id={rowId(i)}
                  role="option"
                  aria-selected={selected}
                  onMouseEnter={() => setActive(i)}
                  onClick={() => pick(i)}
                  className={cn(
                    'flex min-h-9 cursor-pointer items-center justify-between gap-2 rounded-[var(--radius-control)] px-2 py-1.5 text-sm',
                    i === active && 'bg-[var(--muted)]',
                    selected && 'font-semibold',
                  )}
                >
                  <span className="min-w-0 truncate">{row.kind === 'all' ? 'All projects' : row.name}</span>
                  {row.kind === 'all' ? (
                    selected && <Check aria-hidden="true" className="size-4 shrink-0" />
                  ) : (
                    <span className="shrink-0 text-xs text-[var(--muted-foreground)]">{row.hint}</span>
                  )}
                </li>
              )
            })}
          </ul>
        </div>
      )}
    </div>
  )
}
