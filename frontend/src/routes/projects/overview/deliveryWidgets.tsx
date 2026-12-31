import { Link } from 'react-router-dom'

import { getWorkload } from '@/api/resources'
import { fetchFixLoop, fetchReleaseFocus, fetchSprintVelocity } from '@/api/deliveryReports'
import { defectPath } from '@/lib/entityRoutes'
import { formatHours, localToday } from '@/lib/planning'
import { loadStatus } from '@/lib/workload'
import { velocityBars } from '@/lib/deliveryReports'
import { formatDay } from '@/lib/formatWhen'

import { Async, BarRows, Note, Tile, WidgetFrame, useOverviewQuery } from './shared'

type WidgetProps = { projectId: string }

// --- Sprint progress (ADR-159) ---------------------------------------------------------------

export function SprintProgressWidget({ projectId }: WidgetProps) {
  const q = useOverviewQuery(projectId, ['sprints-report'], () => fetchSprintVelocity(projectId, 6))
  const title = 'Sprint progress'
  const to = `/projects/${projectId}/tasks?view=sprints`
  return (
    <WidgetFrame testId="widget-sprint_progress" title={title} view={{ to }}>
      <Async q={q} title={title}>
        {(r) =>
          !r.active && r.closed.length === 0 ? (
            <Note>No sprints yet.</Note>
          ) : (
            <div className="flex flex-col gap-3">
              {r.active ? (
                <div className="flex flex-col gap-2">
                  <p className="text-sm font-medium">
                    {r.active.name} <span className="font-normal text-[var(--muted-foreground)]">ends {formatDay(r.active.end_date)}</span>
                  </p>
                  <div className="grid grid-cols-2 gap-2">
                    <Tile label="Done" value={`${r.active.done.count} · ${formatHours(r.active.done.hours)}`} />
                    <Tile label="Not done" value={`${r.active.not_done.count} · ${formatHours(r.active.not_done.hours)}`} />
                    <Tile label="Added since start" value={String(r.active.added.count)} />
                    <Tile label="Removed since start" value={String(r.active.removed.count)} />
                  </div>
                </div>
              ) : (
                <Note>No sprint is active.</Note>
              )}
              {r.closed.length > 0 && (
                <BarRows
                  unit="Velocity: hours done in each closed sprint"
                  max={Math.max(1, ...velocityBars(r.closed).map((b) => b.value))}
                  rows={velocityBars(r.closed).map((b) => ({ label: b.label, value: b.value, display: b.display, color: 'var(--status-info)' }))}
                />
              )}
              {r.average_done_hours && <p className="text-xs text-[var(--muted-foreground)]">Average: {formatHours(r.average_done_hours)} per sprint</p>}
            </div>
          )
        }
      </Async>
    </WidgetFrame>
  )
}

// --- Release scope (ADR-157, ADR-159) -------------------------------------------------------

export function ReleaseScopeWidget({ projectId }: WidgetProps) {
  const q = useOverviewQuery(projectId, ['release-focus'], () => fetchReleaseFocus(projectId))
  const title = 'Next release'
  return (
    <WidgetFrame testId="widget-release_scope" title={title} view={{ to: `/projects/${projectId}/test-plans?section=releases` }}>
      <Async q={q} title={title}>
        {(r) => {
          if (!r.release) return <Note>No release is being prepared.</Note>
          const f = r.release.readiness.figures
          const cases = f.cases
          const total = cases.passed + cases.failed + cases.blocked + cases.not_run + cases.not_applicable
          return (
            <div className="flex flex-col gap-2">
              <p className="text-sm font-medium">
                <Link to={`/projects/${projectId}/releases/${r.release.id}`} className="underline-offset-2 hover:underline">
                  {r.release.name}
                </Link>
                {r.release.release_date && <span className="ml-2 font-normal text-[var(--muted-foreground)]">{formatDay(r.release.release_date)}</span>}
              </p>
              <div className="grid grid-cols-2 gap-2">
                <Tile label="Tasks done" value={`${f.tasks_done} of ${f.scope.tasks}`} />
                <Tile label="Test cases passed" value={`${cases.passed} of ${total}`} />
                <Tile label="Open defects" value={String(f.defects.open_total)} hint={f.defects.open_critical ? `${f.defects.open_critical} critical` : undefined} />
                <Tile label="Checklist" value={`${r.release.readiness.checklist.length - r.release.readiness.checklist_open} of ${r.release.readiness.checklist.length}`} />
              </div>
              {r.release.readiness.last_sign_off && (
                <p className="text-xs text-[var(--muted-foreground)]">
                  Signed off {formatDay(r.release.readiness.last_sign_off.signed_at)}
                  {r.release.readiness.last_sign_off.scope_changed_since ? ', changed since' : ''}
                </p>
              )}
            </div>
          )
        }}
      </Async>
    </WidgetFrame>
  )
}

// --- Workload this week (ADR-158, ADR-159) ---------------------------------------------------

export function WorkloadWeekWidget({ projectId }: WidgetProps) {
  const q = useOverviewQuery(projectId, ['workload-week'], () => getWorkload(projectId, localToday(), 1))
  const title = 'Workload this week'
  return (
    <WidgetFrame testId="widget-workload_week" title={title} view={{ to: `/projects/${projectId}/test-plans?section=resourcing` }}>
      <Async q={q} title={title}>
        {(w) =>
          w.rows.length === 0 ? (
            <Note>Nothing planned or logged this week.</Note>
          ) : (
            <>
              <BarRows
                unit="Logged hours against planned hours this week"
                max={Math.max(1, ...w.rows.map((r) => Math.max(Number(r.weeks[0].allocated_hours), Number(r.weeks[0].logged_hours))))}
                rows={w.rows.map((r) => {
                  const c = r.weeks[0]
                  const flag = loadStatus(Number(c.allocated_hours), Number(c.logged_hours), Number(r.capacity_hours))
                  return {
                    label: r.user_name ?? 'Someone',
                    value: Number(c.logged_hours),
                    color: 'var(--status-info)',
                    display: `${formatHours(c.logged_hours)} of ${formatHours(c.allocated_hours)}${flag ? ` · ${flag}` : ''}`,
                  }
                })}
              />
              {w.own_only && <p className="mt-2 text-xs text-[var(--muted-foreground)]">You see only your own row.</p>}
            </>
          )
        }
      </Async>
    </WidgetFrame>
  )
}

// --- Fix and retest (ADR-156, ADR-159) -------------------------------------------------------

export function FixLoopWidget({ projectId }: WidgetProps) {
  const q = useOverviewQuery(projectId, ['fix-loop'], () => fetchFixLoop(projectId))
  const title = 'Fix and retest'
  return (
    <WidgetFrame testId="widget-fix_loop" title={title} view={{ to: `/defects?projectId=${projectId}` }}>
      <Async q={q} title={title}>
        {(r) => (
          <div className="flex flex-col gap-3">
            <div className="grid grid-cols-2 gap-2">
              <Tile label="Time to verify a fix" value={r.average_days === null ? '—' : `${r.average_days} days`} hint={r.verified_fixes ? `${r.verified_fixes} verified fix${r.verified_fixes === 1 ? '' : 'es'}` : 'None verified yet'} />
              <Tile label="Reopen rate" value={r.reopen_rate === null ? '—' : `${r.reopen_rate}%`} hint={`${r.reopened_defects} of ${r.fixed_defects} fixed`} />
            </div>
            {r.queue.length === 0 ? (
              <Note>Nothing is waiting to be retested.</Note>
            ) : (
              <ul aria-label="Waiting to be retested" className="flex flex-col gap-1 text-sm">
                {r.queue.slice(0, 5).map((d) => (
                  <li key={d.id} className="flex items-center gap-2">
                    <span className="font-mono text-xs">{d.display_id}</span>
                    <Link to={defectPath(projectId, d.id)} className="min-w-0 flex-1 truncate leading-6 underline-offset-2 hover:underline">
                      {d.title}
                    </Link>
                    <span className="text-xs text-[var(--muted-foreground)]">{d.days_waiting} d</span>
                  </li>
                ))}
              </ul>
            )}
            {r.queue_total > 5 && <p className="text-xs text-[var(--muted-foreground)]">{r.queue_total - 5} more waiting.</p>}
          </div>
        )}
      </Async>
    </WidgetFrame>
  )
}
