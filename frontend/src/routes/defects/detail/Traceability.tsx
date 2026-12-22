import { Bug, Building2, ChevronRight, FileStack, ListChecks, PlayCircle } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'

import { type RootCauseSuggestion } from '@/api/ai'
import { type Defect, listDefectRequirements } from '@/api/defects'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { cn } from '@/lib/utils'
import { ROOT_CAUSE_LABEL } from '../statusDisplay'
import { requirementPath, testCasePath, testRunPath } from '@/lib/entityRoutes'

export function TraceabilityCard({ defect, executionConsoleUrl }: { defect: Defect; executionConsoleUrl: string | null }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Traceability</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex flex-col items-stretch gap-2 md:flex-row md:flex-wrap md:items-center">
          <TraceNode icon={Building2} label="Project" value={defect.project_name} to={`/projects/${defect.project_id}`} />
          <TraceArrow />
          <TraceNode
            icon={FileStack}
            label="Test Case"
            value={defect.test_case_title}
            sub={defect.test_case_version_number !== null ? `v${defect.test_case_version_number}` : undefined}
            to={defect.test_case_id ? testCasePath(defect.project_id, defect.test_case_id) : null}
          />
          <TraceArrow />
          <TraceNode icon={PlayCircle} label="Test Run" value={defect.test_run_name} to={defect.test_run_id ? testRunPath(defect.project_id, defect.test_run_id) : null} />
          <TraceArrow />
          <TraceNode
            icon={ListChecks}
            label="Failed Step"
            value={defect.step_number !== null ? `Step ${defect.step_number}` : null}
            to={executionConsoleUrl}
          />
          <TraceArrow />
          <TraceNode icon={Bug} label="Defect" value={defect.title} current />
        </div>
        <RelatedRequirements defect={defect} />
      </CardContent>
    </Card>
  )
}

/** The requirements this defect puts at risk: those covered by its test case(s). */
function RelatedRequirements({ defect }: { defect: Defect }) {
  const query = useQuery({
    queryKey: ['defects', 'requirements', defect.id],
    queryFn: () => listDefectRequirements(defect.id),
  })
  const items = query.data ?? []
  if (items.length === 0) return null
  return (
    <div className="mt-4 border-t border-[var(--border)] pt-3 text-sm">
      <p className="mb-1 font-medium">Requirements at risk</p>
      <ul aria-label="Requirements at risk" className="space-y-1">
        {items.map((r) => (
          <li key={r.id}>
            <Link className="text-[var(--primary)] hover:underline" to={requirementPath(r.project_id, r.id)}>
              {r.display_id ? `${r.display_id} · ` : ''}
              {r.title}
            </Link>{' '}
            <span className="text-[var(--muted-foreground)]">({r.status})</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function EvidenceCard({ defect }: { defect: Defect }) {
  const e = defect.execution_evidence
  if (!e) return null
  return (
    <Card>
      <CardHeader>
        <CardTitle>Execution Evidence</CardTitle>
      </CardHeader>
      <CardContent>
        <dl className="grid grid-cols-2 gap-y-2 text-sm">
          <dt className="text-[var(--muted-foreground)]">Verdict</dt>
          <dd>{e.verdict ?? '—'}</dd>
          <dt className="text-[var(--muted-foreground)]">Opened</dt>
          <dd>{e.opened_at ? new Date(e.opened_at).toLocaleString() : '—'}</dd>
          <dt className="text-[var(--muted-foreground)]">Closed</dt>
          <dd>{e.closed_at ? new Date(e.closed_at).toLocaleString() : '—'}</dd>
          <dt className="text-[var(--muted-foreground)]">Duration</dt>
          <dd>{e.duration_ms !== null ? `${e.duration_ms}ms` : '—'}</dd>
          <dt className="text-[var(--muted-foreground)]">Executed By</dt>
          <dd>{e.executed_by_name ?? '—'}</dd>
        </dl>
      </CardContent>
    </Card>
  )
}

export function RootCauseCard({
  defect,
  suggestion,
  pending,
  error,
  onSuggest,
  applying,
  onApply,
  canEdit,
}: {
  defect: Defect
  suggestion: RootCauseSuggestion | null
  pending: boolean
  error: string | null
  onSuggest: () => void
  applying: boolean
  onApply: (category: string) => void
  canEdit: boolean
}) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>AI Suggestion</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex flex-col gap-3 text-sm">
          <p className="text-xs text-[var(--muted-foreground)]">
            Suggestion only — never applied automatically. AI-generated, verify independently. Current root cause:{' '}
            {defect.root_cause ? ROOT_CAUSE_LABEL[defect.root_cause] : 'Uncategorized'}.
          </p>
          <Button type="button" variant="outline" size="sm" className="self-start" disabled={pending} onClick={onSuggest}>
            {pending ? 'Thinking…' : 'Suggest Root Cause'}
          </Button>
          {error && <p className="text-xs text-[var(--destructive)]">{error}</p>}
          {suggestion && (
            <div className="flex flex-col gap-2 rounded-[var(--radius-card)] border border-[var(--border)] p-3">
              <p className="text-xs">
                <span className="font-medium">Suggested category:</span>{' '}
                {ROOT_CAUSE_LABEL[suggestion.category as keyof typeof ROOT_CAUSE_LABEL] ?? suggestion.category}
              </p>
              <p className="text-xs text-[var(--muted-foreground)]">{suggestion.reasoning}</p>
              <p className="text-xs">
                <span className="font-medium">Next steps:</span> {suggestion.next_steps}
              </p>
              {canEdit && (
                <Button type="button" size="sm" className="self-start" disabled={applying} onClick={() => onApply(suggestion.category)}>
                  Apply this category
                </Button>
              )}
            </div>
          )}
        </div>
      </CardContent>
    </Card>
  )
}

export function TraceArrow() {
  return <ChevronRight className="hidden size-4 shrink-0 self-center text-[var(--muted-foreground)] md:block" aria-hidden="true" />
}

export function TraceNode({
  icon: Icon,
  label,
  value,
  sub,
  to,
  current,
}: {
  icon: typeof Bug
  label: string
  value: string | null | undefined
  sub?: string
  to?: string | null
  current?: boolean
}) {
  const content = (
    <div
      className={cn(
        'flex min-w-0 flex-1 items-center gap-2.5 rounded-[var(--radius-control)] border px-3 py-2 md:flex-none md:basis-44',
        current ? 'border-[var(--brand)] bg-[var(--brand-muted)]' : 'border-[var(--border)]',
        to && 'hover:bg-[var(--muted)]',
      )}
    >
      <Icon className="size-4 shrink-0 text-[var(--muted-foreground)]" aria-hidden="true" />
      <div className="min-w-0">
        <p className="text-xs uppercase tracking-wide text-[var(--muted-foreground)]">{label}</p>
        <p className="truncate text-sm font-medium">{value ?? '—'}</p>
        {sub && <p className="text-xs text-[var(--muted-foreground)]">{sub}</p>}
      </div>
    </div>
  )
  if (to && value) {
    return (
      <Link to={to} className="block min-w-0 md:flex-none">
        {content}
      </Link>
    )
  }
  return content
}
