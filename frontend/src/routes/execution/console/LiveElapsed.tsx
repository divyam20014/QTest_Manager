import { useEffect, useState } from 'react'

import { describeClock, formatClock } from '@/lib/duration'
import { cn } from '@/lib/utils'

export function computeElapsedSeconds(openedAt: string): number {
  return Math.max(0, Math.floor((Date.now() - new Date(openedAt).getTime()) / 1000))
}

export function LiveElapsed({ openedAt, cockpit = false }: { openedAt: string; cockpit?: boolean }) {
  const [seconds, setSeconds] = useState(() => computeElapsedSeconds(openedAt))

  useEffect(() => {
    const interval = setInterval(() => setSeconds(computeElapsedSeconds(openedAt)), 1000)
    return () => clearInterval(interval)
  }, [openedAt])

  // `role="timer"` is not announced on every tick (implicit aria-live="off");
  // a screen-reader user reads the current value on demand, in words.
  return (
    <span
      role="timer"
      aria-label={`Time on this step: ${describeClock(seconds)}`}
      className={cn('inline-flex items-center gap-1 tabular-nums', cockpit ? 'text-[var(--foreground)]' : 'mt-1 text-xs text-[var(--muted-foreground)] max-md:text-sm')}
    >
      <span aria-hidden="true">{formatClock(seconds)} elapsed</span>
    </span>
  )
}
