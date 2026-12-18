import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { hasPermission } from '@/api/auth'
import { ApiError } from '@/api/client'
import { addWorkLog, deleteWorkLog, getTaskTime } from '@/api/resources'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { FormError, FormField } from '@/components/ui/form-field'
import { Input } from '@/components/ui/input'
import { DatePicker } from '@/components/ui/date-picker'
import { useAuth } from '@/lib/auth'
import { localToday } from '@/lib/planning'
import { formatHours } from '@/lib/planning'
import { useToast } from '@/lib/toast'

/**
 * ADR-158: hours logged on a task. Everyone who can see the task sees the total; the entries are
 * private to their author, the Managers of the project and Admins.
 */
export function TaskTimeCard({ taskId, archived }: { taskId: string; archived: boolean }) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const { show: showToast } = useToast()
  const canLog = hasPermission(user, 'worklog.record') && !archived
  const [day, setDay] = useState(localToday())
  const [hours, setHours] = useState('')
  const [note, setNote] = useState('')
  const query = useQuery({ queryKey: ['tasks', 'time', taskId], queryFn: () => getTaskTime(taskId) })
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['tasks', 'time', taskId] })

  const add = useMutation({
    mutationFn: () => addWorkLog(taskId, { work_date: day, hours: Number(hours), note: note.trim() || null }),
    onSuccess: () => {
      setHours('')
      setNote('')
      void refresh()
      showToast('success', 'Time logged')
    },
  })
  const remove = useMutation({
    mutationFn: (id: string) => deleteWorkLog(id),
    onSuccess: refresh,
    onError: (err) => showToast('error', err instanceof ApiError ? err.message : 'Could not remove that entry'),
  })
  const error = add.error instanceof ApiError ? add.error : null
  const data = query.data
  const valid = Number(hours) >= 0.25 && Number(hours) <= 24

  if (!data && !canLog) return null
  return (
    <Card>
      <CardHeader>
        <CardTitle>Time</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">
        {data && (
          <p>
            <strong>{formatHours(data.total_hours)}</strong> logged
            {data.estimate_hours ? ` of ${formatHours(data.estimate_hours)} estimated` : ''}.
          </p>
        )}
        {data && data.entries.length > 0 && (
          <>
            <ul aria-label="Time entries" className="flex flex-col gap-1">
              {data.entries.map((e) => (
                <li key={e.id} className="flex flex-wrap items-center gap-2">
                  <span className="tabular-nums">{e.work_date}</span>
                  <span className="font-medium tabular-nums">{formatHours(e.hours)}</span>
                  <span className="text-[var(--muted-foreground)]">{e.user_name}</span>
                  {e.note && <span className="min-w-0 flex-1 truncate">{e.note}</span>}
                  {e.user_id === user?.user_id && canLog && (
                    <Button variant="ghost" size="sm" aria-label={`Remove ${e.hours} hours on ${e.work_date}`} onClick={() => remove.mutate(e.id)}>
                      Remove
                    </Button>
                  )}
                </li>
              ))}
            </ul>
            {data.entries_hidden && <p className="text-xs text-[var(--muted-foreground)]">You see your own entries. The total includes everyone’s.</p>}
          </>
        )}
        {canLog && (
          <form
            className="flex flex-wrap items-end gap-2 border-t border-[var(--border)] pt-3"
            onSubmit={(e) => {
              e.preventDefault()
              if (valid) add.mutate()
            }}
          >
            <FormField id="time-day" label="Day" error={error?.fields?.work_date}>
              {(f) => <DatePicker {...f} value={day} onChange={(e) => setDay(e.target.value)} />}
            </FormField>
            <FormField id="time-hours" label="Hours" error={error?.fields?.hours}>
              {(f) => <Input {...f} type="number" min={0.25} max={24} step={0.25} className="w-24" value={hours} onChange={(e) => setHours(e.target.value)} />}
            </FormField>
            <div className="min-w-40 flex-1">
              <FormField id="time-note" label="Note (optional)">
                {(f) => <Input {...f} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />}
              </FormField>
            </div>
            <Button type="submit" size="sm" loading={add.isPending} disabled={!valid || !day}>
              Log time
            </Button>
          </form>
        )}
        <FormError>{error && !error.fields ? error.message : null}</FormError>
      </CardContent>
    </Card>
  )
}
