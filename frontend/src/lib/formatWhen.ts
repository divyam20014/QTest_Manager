const PLAIN_DATE = /^\d{4}-\d{2}-\d{2}$/

/** Date + time, in the viewer's locale and time zone. `seconds` is for audit records, where the order within a minute matters. */
export function formatWhen(value: string | number | null | undefined, { seconds = false }: { seconds?: boolean } = {}): string {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return String(value)
  return d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: seconds ? 'medium' : 'short' })
}

/**
 * Date only, in the viewer's locale (list columns; the detail page shows the time too).
 * A plain calendar date (YYYY-MM-DD: due dates, sprint and release dates) has no time zone, so it
 * never moves to the day before for people west of UTC.
 */
export function formatDay(value: string | number | null | undefined): string {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return String(value)
  const plain = typeof value === 'string' && PLAIN_DATE.test(value)
  return d.toLocaleDateString(undefined, { dateStyle: 'medium', ...(plain ? { timeZone: 'UTC' } : {}) })
}
