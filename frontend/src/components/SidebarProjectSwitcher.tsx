import { useQuery } from '@tanstack/react-query'
import { Check, ChevronsUpDown, FolderKanban, Search } from 'lucide-react'
import { type KeyboardEvent, useEffect, useId, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'

import { getProject, type Project } from '@/api/projects'
import { LoadingBlock } from '@/components/ui/skeleton'
import { retargetPath, switchProjectPath, useActiveProject } from '@/lib/activeProject'
import { useAuth } from '@/lib/auth'
import { useProjectOptions } from '@/lib/useProjectOptions'
import { cn } from '@/lib/utils'
import { useWorkspaceConfig } from '@/lib/workspaceConfig'

/**
 * 2.3 (N2): the project you are working in, at the top of the sidebar. "All projects" is the default;
 * choosing a project makes the sidebar's Test Cases, Test Runs, Defects and Reports open that project's
 * view, and re-scopes the page you are on. It only steers navigation; access is still the server's call.
 * The collapsed rail shows it as an icon button; the phone More sheet shows it in the flow of the sheet.
 */
export function SidebarProjectSwitcher({
  collapsed = false,
  sheet = false,
  onPicked,
}: {
  collapsed?: boolean
  /** In the phone More sheet: touch-sized, and the list pushes the sheet's content down. */
  sheet?: boolean
  /** After a choice, also when it leaves you on the same page. */
  onPicked?: () => void
}) {
  const { user } = useAuth()
  const { config: workspace } = useWorkspaceConfig()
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
  const rows: ({ kind: 'all' } | { kind: 'project'; id: string; name: string; project: Project; hint: string })[] = [
    ...(!query.trim() ? [{ kind: 'all' as const }] : []),
    ...options.map((o) => ({
      kind: 'project' as const,
      id: o.project.id,
      name: o.project.name,
      project: o.project,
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
    if (next !== projectId) {
      if (next === null) clear()
      else choose(next)
      const target =
        row.kind === 'all'
          ? retargetPath(pathname, search, null)
          : switchProjectPath(pathname, search, row.project, user, workspace.project_tabs)
      if (target && target !== pathname + search) navigate(target)
    }
    onPicked?.()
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
    <div ref={rootRef} className={cn('relative', !sheet && 'px-3 pb-2')}>
      <button
        ref={triggerRef}
        type="button"
        aria-label={`${label} (Switch project)`}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        data-testid={sheet ? 'sheet-project-switcher' : 'sidebar-project-switcher'}
        title={collapsed ? `Project: ${label}` : undefined}
        onClick={() => (open ? close(true) : setOpen(true))}
        className={cn(
          'flex min-h-9 w-full items-center justify-between gap-2 rounded-[var(--radius-control)] border border-[var(--sidebar-border)] px-2.5 text-left text-sm hover:bg-[var(--muted)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--ring)]',
          collapsed && 'justify-center px-0',
          // The rail has no room for the name, so a chosen project shows as the brand colour.
          collapsed && projectId && 'border-[var(--sidebar-accent)] text-[var(--sidebar-accent)]',
          sheet && 'min-h-11 border-[var(--border)] px-3',
        )}
      >
        {collapsed ? (
          <FolderKanban aria-hidden="true" className="size-[18px] shrink-0" />
        ) : (
          <>
            <span className="min-w-0 truncate">{label}</span>
            <ChevronsUpDown aria-hidden="true" className="size-4 shrink-0 text-[var(--muted-foreground)]" />
          </>
        )}
      </button>
      {open && (
        <div
          data-overlay-popup=""
          className={cn(
            'rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--surface-raised)] p-2 text-[var(--foreground)]',
            sheet ? 'mt-2' : 'absolute z-50 shadow-lg',
            !sheet && (collapsed ? 'left-full top-0 w-72' : 'inset-x-3 top-full mt-1'),
          )}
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
              className="h-9 w-full rounded-[var(--radius-control)] border border-[var(--border)] bg-[var(--background)] pl-8 pr-2 text-sm placeholder:text-[var(--muted-foreground)] focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--ring)] max-md:h-11"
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
                    'flex min-h-9 cursor-pointer items-center justify-between gap-2 rounded-[var(--radius-control)] px-2 py-1.5 text-sm max-md:min-h-11',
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
