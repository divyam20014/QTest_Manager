import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'

import { ApiError } from '@/api/client'
import { hasPermission } from '@/api/auth'
import {
  APPROVAL_STATUS_LABEL,
  type DefectAnalysisRun,
  SUGGESTIBLE_LABEL,
  type SuggestibleField,
  type SuggestedChange,
  analyzeDefect,
  listApprovals,
  proposeApproval,
} from '@/api/aiCopilot'
import { type Defect } from '@/api/defects'
import { AIFeedback } from '@/components/ai/AIFeedback'
import { AIProgressNote, AIWarnings } from '@/components/ai/AIProgressNote'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { useAuth } from '@/lib/auth'
import { defectPath, requirementPath, testCasePath } from '@/lib/entityRoutes'
import { useToast } from '@/lib/toast'
import { ROOT_CAUSE_LABEL } from '../statusDisplay'

function valueLabel(field: SuggestibleField, value: string | null): string {
  if (value === null) return 'Not set'
  if (field === 'root_cause') return ROOT_CAUSE_LABEL[value as keyof typeof ROOT_CAUSE_LABEL] ?? value
  return value
}

function errorText(error: unknown, fallback: string): string {
  return error instanceof ApiError ? error.message : fallback
}

/** ADR-233: AI Defect Intelligence on the defect page. Findings are computed by code; the
 * suggested values come from the organization's lists, and applying one goes through an
 * approval bound to this version of the defect. */
export function DefectAnalysisCard({ defect, canEdit }: { defect: Defect; canEdit: boolean }) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const canRun = hasPermission(user, 'ai.agent.run') && hasPermission(user, 'record.contribute')
  const [run, setRun] = useState<DefectAnalysisRun | null>(null)
  const [progress, setProgress] = useState<string | null>(null)
  const [selected, setSelected] = useState<SuggestibleField[]>([])

  const approvalsQuery = useQuery({
    queryKey: ['ai-approvals', 'defect', defect.id],
    queryFn: () => listApprovals({ status: 'pending', target_id: defect.id }),
    enabled: canRun,
  })

  const analyse = useMutation({
    mutationFn: () => analyzeDefect(defect.id, { onProgress: (e) => setProgress(e.progress) }),
    onSuccess: (data) => {
      setRun(data)
      setSelected(data.result.suggested_changes.map((c) => c.field))
    },
  })

  const propose = useMutation({
    mutationFn: (applyNow: boolean) =>
      proposeApproval({ execution_id: run!.executionId, fields: selected, apply_now: applyNow }),
    onSuccess: (approval) => {
      void queryClient.invalidateQueries({ queryKey: ['ai-approvals'] })
      if (approval.status === 'applied') {
        void queryClient.invalidateQueries({ queryKey: ['defects'] })
        showToast('success', 'Applied the selected changes')
        setRun(null)
      } else {
        showToast('success', 'Sent for approval by someone who can edit this defect')
      }
      setSelected([])
    },
    onError: (err) => showToast('error', errorText(err, 'Could not apply the changes')),
  })

  const result = run?.result
  const changes = result?.suggested_changes ?? []
  const pending = approvalsQuery.data ?? []
  const pendingFields = new Set(pending.flatMap((a) => a.changes.map((c) => c.field)))
  const outdated = !!result && defect.row_version !== undefined && result.defect_version !== defect.row_version

  function toggle(field: SuggestibleField) {
    setSelected((s) => (s.includes(field) ? s.filter((f) => f !== field) : [...s, field]))
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>AI analysis</CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex flex-col gap-3 text-sm">
          <p className="text-xs text-[var(--muted-foreground)]">
            Checks what this defect is missing, finds possible duplicates and what to rerun, and suggests a severity,
            priority and possible cause. Nothing changes until someone who can edit the defect applies a suggestion.
          </p>
          {canRun && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="self-start"
              disabled={analyse.isPending}
              onClick={() => analyse.mutate()}
            >
              {analyse.isPending ? 'Analysing…' : result ? 'Analyse again' : 'Analyse with AI'}
            </Button>
          )}
          <AIProgressNote pending={analyse.isPending} progress={progress} />
          {analyse.isError && (
            <p className="text-xs text-[var(--destructive)]">{errorText(analyse.error, 'The analysis did not finish.')}</p>
          )}
          {pending.length > 0 && (
            <ul className="flex flex-col gap-1 text-xs" aria-label="Changes waiting for approval">
              {pending.map((a) => (
                <li key={a.id} className="flex flex-wrap items-center gap-2">
                  <Badge tone="warning">{APPROVAL_STATUS_LABEL[a.status]}</Badge>
                  {a.changes.map((c) => `${SUGGESTIBLE_LABEL[c.field]}: ${valueLabel(c.field, c.new)}`).join(', ')}
                  <span className="text-[var(--muted-foreground)]">proposed by {a.requested_by_name}</span>
                  <Link to="/ai?tab=reviews" className="text-[var(--link)] hover:underline">
                    Review
                  </Link>
                </li>
              ))}
            </ul>
          )}
          {result && (
            <div className="flex flex-col gap-3">
              <AIWarnings warnings={result.warnings} />
              {run && <AIFeedback executionId={run.executionId} />}
              <section aria-labelledby="ai-completeness">
                <h4 id="ai-completeness" className="text-xs font-semibold">
                  {result.complete ? 'Has the details a developer needs' : 'Missing details'}
                </h4>
                {result.completeness.length === 0 ? (
                  <p className="text-xs text-[var(--muted-foreground)]">Nothing missing.</p>
                ) : (
                  <ul className="mt-1 flex flex-col gap-1 text-xs">
                    {result.completeness.map((f) => (
                      <li key={f.field} className="flex items-start gap-2">
                        <Badge tone={f.level === 'required' ? 'critical' : 'neutral'}>
                          {f.level === 'required' ? 'Required' : 'Recommended'}
                        </Badge>
                        <span>{f.message}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section aria-labelledby="ai-duplicates">
                <h4 id="ai-duplicates" className="text-xs font-semibold">
                  Possible duplicates
                </h4>
                {result.duplicates.length === 0 ? (
                  <p className="text-xs text-[var(--muted-foreground)]">None found.</p>
                ) : (
                  <ul className="mt-1 flex flex-col gap-1 text-xs">
                    {result.duplicates.map((d) => (
                      <li key={d.id} className="flex flex-wrap items-center gap-2">
                        <Link to={defectPath(defect.project_id, d.id)} className="text-[var(--link)] hover:underline">
                          {d.display_id ? `${d.display_id} · ` : ''}
                          {d.title}
                        </Link>
                        <span className="text-[var(--muted-foreground)]">{Math.round(d.similarity)}% similar</span>
                        {d.closed && <Badge tone="warning">Closed: possible regression</Badge>}
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section aria-labelledby="ai-regression">
                <h4 id="ai-regression" className="text-xs font-semibold">
                  Rerun after the fix
                </h4>
                {result.regression_set.length === 0 ? (
                  <p className="text-xs text-[var(--muted-foreground)]">
                    No linked test cases yet. Link the test case that found it to get a regression set.
                  </p>
                ) : (
                  <ul className="mt-1 flex flex-col gap-1 text-xs">
                    {result.regression_set.map((c) => (
                      <li key={c.id}>
                        <Link to={testCasePath(defect.project_id, c.id)} className="text-[var(--link)] hover:underline">
                          {c.display_id ? `${c.display_id} · ` : ''}
                          {c.title}
                        </Link>{' '}
                        <span className="text-[var(--muted-foreground)]">({c.reason})</span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              {(result.related.test_cases.length > 0 || result.related.requirements.length > 0) && (
                <section aria-labelledby="ai-related">
                  <h4 id="ai-related" className="text-xs font-semibold">
                    Related, not linked
                  </h4>
                  <ul className="mt-1 flex flex-col gap-1 text-xs">
                    {result.related.requirements.map((r) => (
                      <li key={r.id}>
                        Requirement{' '}
                        <Link to={requirementPath(defect.project_id, r.id)} className="text-[var(--link)] hover:underline">
                          {r.display_id ? `${r.display_id} · ` : ''}
                          {r.title}
                        </Link>
                      </li>
                    ))}
                    {result.related.test_cases.map((c) => (
                      <li key={c.id}>
                        Test case{' '}
                        <Link to={testCasePath(defect.project_id, c.id)} className="text-[var(--link)] hover:underline">
                          {c.display_id ? `${c.display_id} · ` : ''}
                          {c.title}
                        </Link>
                      </li>
                    ))}
                  </ul>
                </section>
              )}

              <section aria-labelledby="ai-suggestion" className="flex flex-col gap-2 rounded-[var(--radius-card)] border border-[var(--border)] p-3">
                <h4 id="ai-suggestion" className="text-xs font-semibold">
                  Suggested values (possible, unconfirmed)
                </h4>
                {(['severity', 'priority', 'root_cause'] as const).map((field) => {
                  const item = result.suggestion[field]
                  if (!item) return null
                  return (
                    <div key={field} className="text-xs">
                      <span className="font-medium">{SUGGESTIBLE_LABEL[field]}:</span> {valueLabel(field, item.value)}
                      <span className="text-[var(--muted-foreground)]"> — {item.reason}</span>
                      {item.quote && (
                        <blockquote className="mt-0.5 border-l-2 border-[var(--border)] pl-2 italic text-[var(--muted-foreground)]">
                          “{item.quote}”
                        </blockquote>
                      )}
                    </div>
                  )
                })}
                {result.suggestion.next_steps && (
                  <p className="text-xs">
                    <span className="font-medium">To confirm the cause:</span> {result.suggestion.next_steps}
                  </p>
                )}
                {changes.length === 0 ? (
                  <p className="text-xs text-[var(--muted-foreground)]">The suggestion matches the defect as it is.</p>
                ) : outdated ? (
                  <p className="text-xs text-[var(--status-warning)]">
                    The defect changed after this analysis. Analyse again to apply suggestions.
                  </p>
                ) : (
                  <fieldset className="flex flex-col gap-1">
                    <legend className="text-xs font-medium">Changes to apply</legend>
                    {changes.map((c: SuggestedChange) => (
                      <label key={c.field} className="flex items-center gap-2 text-xs">
                        <input
                          type="checkbox"
                          checked={selected.includes(c.field)}
                          disabled={pendingFields.has(c.field)}
                          onChange={() => toggle(c.field)}
                        />
                        {SUGGESTIBLE_LABEL[c.field]}: {valueLabel(c.field, c.old)} → {valueLabel(c.field, c.new)}
                        {pendingFields.has(c.field) && (
                          <span className="text-[var(--muted-foreground)]">(already waiting for approval)</span>
                        )}
                      </label>
                    ))}
                    <div className="mt-1 flex flex-wrap gap-2">
                      {canEdit ? (
                        <Button
                          type="button"
                          size="sm"
                          disabled={selected.length === 0 || propose.isPending}
                          onClick={() => propose.mutate(true)}
                        >
                          Apply selected
                        </Button>
                      ) : (
                        <Button
                          type="button"
                          size="sm"
                          disabled={selected.length === 0 || propose.isPending}
                          onClick={() => propose.mutate(false)}
                        >
                          Send for approval
                        </Button>
                      )}
                    </div>
                  </fieldset>
                )}
              </section>
            </div>
          )}
        </div>
      </CardContent>
    </Card>
  )
}
