import { CheckCircle2, CirclePlay, type LucideIcon, PauseCircle } from 'lucide-react'

import type { TestRunSummary } from '@/api/execution'

export type RunStatus = 'in_progress' | 'paused' | 'finished'

export const RUN_STATUSES: RunStatus[] = ['in_progress', 'paused', 'finished']

export const RUN_STATUS_LABEL: Record<RunStatus, string> = {
  in_progress: 'In progress',
  paused: 'Paused',
  finished: 'Finished',
}

export const RUN_STATUS_TONE: Record<RunStatus, 'info' | 'warning' | 'neutral'> = {
  in_progress: 'info',
  paused: 'warning',
  finished: 'neutral',
}

/** A tick means done, so only a finished run has one. */
export const RUN_STATUS_ICON: Record<RunStatus, LucideIcon> = {
  in_progress: CirclePlay,
  paused: PauseCircle,
  finished: CheckCircle2,
}

export function runStatusOf(run: Pick<TestRunSummary, 'finished_at' | 'paused_at'>): RunStatus {
  return run.finished_at ? 'finished' : run.paused_at ? 'paused' : 'in_progress'
}
